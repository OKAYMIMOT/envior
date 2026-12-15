"""Canonical Pydantic models for PR IA-16 — Research-to-Engineering Handoff.

Enables structured, traceable handoffs from DscvrySrch research to ENVIOR
engineering knowledge, as well as structured ENVIOR requests for additional
research back to DscvrySrch. Reuses ``TraceContext`` from
``packages.common_models.discovery_envior_integration`` to preserve cross-product
trace correlation without duplicating primitives.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.common_models.discovery_envior_integration import TraceContext

HANDOFF_SCHEMA_VERSION = "1.0.0"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class ProductIdentifier(StrEnum):
    """Products participating in Research-to-Engineering handoffs."""

    DSCVRY_SRCH = "dscvry_srch"
    ENVIOR = "envior"


class ValidationStatus(StrEnum):
    """Verification state of a research handoff package."""

    UNVERIFIED = "unverified"
    PARTIALLY_VERIFIED = "partially_verified"
    VALIDATED = "validated"
    CONTESTED = "contested"
    REJECTED = "rejected"


class HandoffLifecycleStatus(StrEnum):
    """Execution and delivery status of a handoff record."""

    PENDING = "pending"
    VALIDATING = "validating"
    ACCEPTED = "accepted"
    PROMOTED = "promoted"
    RETRYING = "retrying"
    FAILED = "failed"
    DEAD_LETTERED = "dead_lettered"
    REJECTED = "rejected"


class ResearchRequestPriority(StrEnum):
    """Priority level for ENVIOR-initiated research requests."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ResearchRequestStatus(StrEnum):
    """Lifecycle status for ENVIOR-to-DscvrySrch research requests."""

    OPEN = "open"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    FULFILLED = "fulfilled"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ResearchSource(BaseModel):
    """Traceable primary or secondary research source."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(default_factory=lambda: _new_id("src"), min_length=3)
    uri: str = Field(min_length=4)
    title: str = Field(min_length=1)
    source_type: str = Field(default="web", min_length=1)
    reliability_score: float = Field(default=0.8, ge=0.0, le=1.0)
    retrieved_at: datetime = Field(default_factory=_utcnow)
    content_hash: str | None = None


class ResearchEvidence(BaseModel):
    """Discrete evidence item linked to a traceable ``ResearchSource``."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(default_factory=lambda: _new_id("evd"), min_length=3)
    source_id: str = Field(min_length=3)
    claim_text: str = Field(min_length=1)
    excerpt: str = Field(min_length=1)
    verified: bool = False
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    captured_at: datetime = Field(default_factory=_utcnow)


class ResearchContradiction(BaseModel):
    """Recorded contradiction between sources or claims."""

    model_config = ConfigDict(extra="forbid")

    contradiction_id: str = Field(default_factory=lambda: _new_id("cnt"), min_length=3)
    description: str = Field(min_length=1)
    conflicting_source_ids: list[str] = Field(min_length=1)
    severity: Literal["low", "medium", "high"] = "medium"
    resolved: bool = False
    resolution_note: str | None = None


class ResearchFinding(BaseModel):
    """Structured research finding grounded in one or more evidence items."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(default_factory=lambda: _new_id("fnd"), min_length=3)
    summary: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    verified: bool = False


class ResearchToEngineeringHandoff(BaseModel):
    """Structured handoff payload from DscvrySrch to ENVIOR (PR IA-16)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=HANDOFF_SCHEMA_VERSION)
    request_id: str = Field(default_factory=lambda: _new_id("req"), min_length=3)
    source_product: ProductIdentifier = ProductIdentifier.DSCVRY_SRCH
    destination_product: ProductIdentifier = ProductIdentifier.ENVIOR
    objective: str = Field(min_length=3)
    findings: list[ResearchFinding] = Field(min_length=1)
    sources: list[ResearchSource] = Field(min_length=1)
    evidence: list[ResearchEvidence] = Field(min_length=1)
    contradictions: list[ResearchContradiction] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    validation_status: ValidationStatus = ValidationStatus.UNVERIFIED
    technical_recommendations: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=_utcnow)
    trace: TraceContext = Field(default_factory=TraceContext)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_traceability(self) -> ResearchToEngineeringHandoff:
        source_ids = {s.source_id for s in self.sources}
        evidence_ids = {e.evidence_id for e in self.evidence}

        for ev in self.evidence:
            if ev.source_id not in source_ids:
                raise ValueError(
                    f"Evidence {ev.evidence_id!r} references unknown source_id {ev.source_id!r}"
                )

        for finding in self.findings:
            for eid in finding.evidence_ids:
                if eid not in evidence_ids:
                    raise ValueError(
                        f"Finding {finding.finding_id!r} references unknown evidence_id {eid!r}"
                    )

        for contradiction in self.contradictions:
            for sid in contradiction.conflicting_source_ids:
                if sid not in source_ids:
                    raise ValueError(
                        f"Contradiction {contradiction.contradiction_id!r} references unknown source_id {sid!r}"
                    )

        return self

    def compute_evidence_digest(self) -> str:
        """Return a deterministic SHA-256 digest over sources, evidence, and findings."""
        canonical = {
            "request_id": self.request_id,
            "sources": [s.model_dump(mode="json") for s in self.sources],
            "evidence": [e.model_dump(mode="json") for e in self.evidence],
            "findings": [f.model_dump(mode="json") for f in self.findings],
        }
        encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


class AdditionalResearchRequest(BaseModel):
    """Structured request from ENVIOR to DscvrySrch for additional research."""

    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(default_factory=lambda: _new_id("rreq"), min_length=3)
    source_product: ProductIdentifier = ProductIdentifier.ENVIOR
    destination_product: ProductIdentifier = ProductIdentifier.DSCVRY_SRCH
    parent_handoff_id: str | None = None
    objective: str = Field(min_length=3)
    questions: list[str] = Field(min_length=1)
    constraints: list[str] = Field(default_factory=list)
    priority: ResearchRequestPriority = ResearchRequestPriority.MEDIUM
    status: ResearchRequestStatus = ResearchRequestStatus.OPEN
    trace: TraceContext = Field(default_factory=TraceContext)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    fulfilled_handoff_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class HandoffAttemptRecord(BaseModel):
    """Audit record of a single delivery/processing attempt for a handoff."""

    model_config = ConfigDict(extra="forbid")

    attempt_number: int = Field(ge=1)
    timestamp: datetime = Field(default_factory=_utcnow)
    status: HandoffLifecycleStatus
    error_message: str | None = None
    retriable: bool = False


class HandoffRecord(BaseModel):
    """Persisted state of a Research-to-Engineering handoff."""

    model_config = ConfigDict(extra="forbid")

    handoff_id: str = Field(default_factory=lambda: _new_id("hnd"), min_length=3)
    handoff: ResearchToEngineeringHandoff
    status: HandoffLifecycleStatus = HandoffLifecycleStatus.PENDING
    promoted_to_engineering_knowledge: bool = False
    promotion_rejection_reason: str | None = None
    evidence_digest: str
    retry_count: int = Field(default=0, ge=0)
    max_retries: int = Field(default=3, ge=0)
    attempts: list[HandoffAttemptRecord] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class HandoffReceipt(BaseModel):
    """Response returned when a handoff is submitted or retried."""

    model_config = ConfigDict(extra="forbid")

    handoff_id: str
    request_id: str
    status: HandoffLifecycleStatus
    promoted_to_engineering_knowledge: bool
    promotion_rejection_reason: str | None = None
    evidence_digest: str
    retry_count: int = Field(ge=0)
    message: str
    timestamp: datetime = Field(default_factory=_utcnow)
