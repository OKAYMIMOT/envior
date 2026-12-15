"""PR 1.12 (LM-07) — Specialist Model Router and Escalation Data Contracts.

Defines Pydantic v2 contracts for policy-driven specialist routing, candidate
filtering/exclusion rationale, fallback/retry tracking, privacy-aware remote
escalation, and routing outcome history.

Reuses ENVIOR L3-verified data-model patterns from `qwen_model_registry.py` and
`specialist_profiles.py`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.qwen_model_registry import L3_VERIFIED_CAPABILITIES

__all__ = [
    "CandidateExclusion",
    "EscalationPolicy",
    "L3_VERIFIED_CAPABILITIES",
    "PrivacyClassification",
    "RoutingOutcomeRecord",
    "RoutingStatus",
    "SpecialistRoutingDecision",
    "SpecialistRoutingRequest",
]


class PrivacyClassification(StrEnum):
    """Data sensitivity level governing whether remote escalation is permitted."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class RoutingStatus(StrEnum):
    """Outcome status of a specialist routing decision or execution."""

    SELECTED = "selected"
    DETERMINISTIC = "deterministic"
    EXECUTED = "executed"
    QUEUED = "queued"
    ESCALATED = "escalated"
    NO_ELIGIBLE_MODEL = "no_eligible_model"
    FAILED = "failed"


class EscalationPolicy(BaseModel):
    """Explicit opt-in policy governing remote escalation."""

    enabled: bool = False
    max_budget_usd: float = Field(default=0.25, ge=0.0)
    estimated_call_cost_usd: float = Field(default=0.01, ge=0.0)
    blocked_privacy_levels: list[PrivacyClassification] = Field(
        default_factory=lambda: [
            PrivacyClassification.CONFIDENTIAL,
            PrivacyClassification.RESTRICTED,
        ]
    )
    require_secret_redaction: bool = True


class SpecialistRoutingRequest(BaseModel):
    """Input contract for the Specialist Model Router."""

    task_id: str = Field(default="")
    task_category: str = Field(min_length=1)
    prompt: str = Field(default="")
    required_capabilities: list[str] = Field(default_factory=list)
    allowed_profile_ids: list[str] | None = None
    context_tokens: int = Field(default=1024, ge=0)
    quality_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    latency_target_ms: float | None = Field(default=None, gt=0.0)
    privacy_classification: PrivacyClassification = PrivacyClassification.INTERNAL
    budget_usd: float | None = Field(default=None, ge=0.0)
    priority: str = Field(default="normal")
    experimental_mode: bool = False
    allow_remote_escalation: bool = False
    max_retries: int = Field(default=1, ge=0, le=5)


class CandidateExclusion(BaseModel):
    """Structured explanation for why a candidate profile/model was excluded."""

    profile_id: str
    model_id: str
    reason: str


class SpecialistRoutingDecision(BaseModel):
    """Auditable record of a specialist routing decision and optional execution."""

    decision_id: str
    task_id: str
    task_category: str
    status: RoutingStatus
    selected_profile_id: str | None = None
    selected_model_id: str | None = None
    provider: str = "none"
    rationale: str
    score: float | None = None
    reused_session: bool = False
    experimental: bool = False
    escalated: bool = False
    escalation_reason: str | None = None
    redacted: bool = False
    retries_used: int = 0
    fallback_chain_tried: list[str] = Field(default_factory=list)
    excluded_candidates: list[CandidateExclusion] = Field(default_factory=list)
    output: Any = None
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RoutingOutcomeRecord(BaseModel):
    """Post-execution outcome linked to a routing decision for performance history."""

    decision_id: str
    profile_id: str | None = None
    model_id: str | None = None
    success: bool
    latency_ms: float | None = Field(default=None, ge=0.0)
    quality_score: float | None = Field(default=None, ge=0.0, le=1.0)
    failure_category: str | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
