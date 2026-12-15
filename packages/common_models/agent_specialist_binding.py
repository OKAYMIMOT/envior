"""LM-08 — Agent-to-Specialist Binding Data Contracts.

Defines Pydantic v2 contracts for policy-driven agent-to-specialist profile
bindings, stage-scoped specialist resolution, and execution trace records
capturing profile switches while preserving agent tools, permissions, memory
scope, and input/output schemas.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from packages.common_models.specialist_router import (
    PrivacyClassification,
    RoutingStatus,
)

__all__ = [
    "AgentBindingTraceEntry",
    "AgentSpecialistBindingContract",
    "AgentStageResolutionRequest",
    "AgentStageResolutionResult",
]

_FORBIDDEN_ENDPOINT_MARKERS = (
    "http://",
    "https://",
    "ollama://",
    "localhost:",
    "127.0.0.1:",
)


class AgentSpecialistBindingContract(BaseModel):
    """Policy contract binding a logical agent to allowed specialist profiles.

    Agents declare specialist profiles by profile_id, never hardcoded local
    model endpoints. Tools, permissions, memory scope, and I/O schemas are
    preserved across all profile selections and stage switches.
    """

    agent_id: str = Field(min_length=1)
    agent_role: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    supported_task_categories: list[str] = Field(min_length=1)
    allowed_specialist_profiles: list[str] = Field(min_length=1)
    stage_profile_map: dict[str, list[str]] = Field(default_factory=dict)
    required_tools: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    memory_scope: str = Field(default="project")
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    budget_usd: float = Field(default=0.25, ge=0.0)
    timeout_seconds: float = Field(default=60.0, gt=0.0)
    quality_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    deterministic_first: bool = False
    independent_verifier_isolated: bool = False
    enabled: bool = True
    version: str = Field(default="1.0.0")
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("allowed_specialist_profiles")
    @classmethod
    def _reject_hardcoded_endpoints(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in values:
            val = item.strip()
            lowered = val.lower()
            if any(marker in lowered for marker in _FORBIDDEN_ENDPOINT_MARKERS):
                raise ValueError(
                    f"Hardcoded model endpoint '{val}' is forbidden in agent bindings; "
                    "declare specialist profile IDs instead."
                )
            if val:
                cleaned.append(val)
        if not cleaned:
            raise ValueError("allowed_specialist_profiles must contain at least one profile_id.")
        return cleaned

    @field_validator("stage_profile_map")
    @classmethod
    def _validate_stage_profiles(cls, mapping: dict[str, list[str]]) -> dict[str, list[str]]:
        for stage, profiles in mapping.items():
            for item in profiles:
                lowered = item.strip().lower()
                if any(marker in lowered for marker in _FORBIDDEN_ENDPOINT_MARKERS):
                    raise ValueError(
                        f"Hardcoded model endpoint '{item}' is forbidden in stage_profile_map['{stage}']."
                    )
        return mapping


class AgentStageResolutionRequest(BaseModel):
    """Request to resolve (and optionally route) a specialist for an agent stage."""

    agent_id: str = Field(min_length=1)
    task_id: str = Field(default="")
    workflow_id: str = Field(default="")
    stage: str = Field(default="default")
    task_category: str = Field(min_length=1)
    prompt: str = Field(default="")
    required_capabilities: list[str] = Field(default_factory=list)
    context_tokens: int = Field(default=1024, ge=0)
    latency_target_ms: float | None = Field(default=None, gt=0.0)
    privacy_classification: PrivacyClassification = PrivacyClassification.INTERNAL
    allow_remote_escalation: bool = False
    experimental_mode: bool = False
    requested_by_verifier: bool = False


class AgentBindingTraceEntry(BaseModel):
    """Execution trace entry recording specialist selection and profile switches."""

    trace_id: str
    agent_id: str
    agent_role: str
    workflow_id: str = ""
    task_id: str = ""
    stage: str
    task_category: str
    previous_profile_id: str | None = None
    selected_profile_id: str | None = None
    selected_model_id: str | None = None
    profile_switched: bool = False
    routing_status: RoutingStatus
    routing_decision_id: str | None = None
    rationale: str = ""
    preserved_tools: list[str] = Field(default_factory=list)
    preserved_permissions: list[str] = Field(default_factory=list)
    memory_scope: str = "project"
    output_schema: dict[str, Any] = Field(default_factory=dict)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AgentStageResolutionResult(BaseModel):
    """Result of resolving a specialist profile for an agent stage."""

    agent_id: str
    agent_role: str
    stage: str
    task_category: str
    candidate_profile_ids: list[str] = Field(default_factory=list)
    selected_profile_id: str | None = None
    selected_model_id: str | None = None
    routing_status: RoutingStatus
    routing_decision_id: str | None = None
    rationale: str = ""
    profile_switched: bool = False
    previous_profile_id: str | None = None
    preserved_tools: list[str] = Field(default_factory=list)
    preserved_permissions: list[str] = Field(default_factory=list)
    memory_scope: str = "project"
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    budget_usd: float = 0.0
    timeout_seconds: float = 60.0
    quality_threshold: float = 0.75
    trace: AgentBindingTraceEntry
