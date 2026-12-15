"""UI-17 — Engineering Memory canonical Pydantic v2 contracts.

Reuses existing ENVIOR contracts from `packages.common_models.engineering_memory`
and `packages.common_models.intelligence_environment` so Engineering Memory UI
never duplicates core memory types or presents memory as unquestionable truth.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from packages.common_models.engineering_memory import (
    MemoryScope,
    OutcomeFeedback,
    ReusabilityScope,
)
from packages.common_models.intelligence_environment import (
    IntelligenceExperienceMode,
    MemoryValidationState,
)


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


UncertaintyFlag = Literal[
    "unverified",
    "low_confidence",
    "missing_evidence",
    "contradicted",
    "stale",
    "expired",
    "no_outcome_verification",
]

OutcomeImpactStatus = Literal[
    "changed_outcome_positively",
    "no_impact_or_negative",
    "not_yet_measured",
]


class MemoryContradictionRecord(BaseModel):
    """Explicit contradiction or counterexample attached to a memory entry."""

    contradiction_id: str = Field(min_length=1, max_length=128)
    counterexample: str = Field(min_length=1, max_length=1000)
    source_project_id: str = Field(default="", max_length=128)
    source_run_id: str = Field(default="", max_length=128)
    evidence_ref: str = Field(default="", max_length=256)
    recorded_at: str = Field(default_factory=_utcnow_iso)
    actor: str = Field(default="engineer", max_length=128)


class EngineeringMemoryCard(BaseModel):
    """Section 8.3 Engineering Memory card surfacing uncertainty, conflicts, and staleness."""

    memory_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=240)
    statement: str = Field(min_length=1, max_length=2000)
    category: str = Field(default="engineering", max_length=64)
    memory_type: str = Field(default="engineering", max_length=64)
    scope: MemoryScope = "shared"
    reusability: ReusabilityScope = "general"
    context_and_applicability: str = Field(default="", max_length=1000)
    applicable_conditions: list[str] = Field(default_factory=list)
    source_project_id: str = Field(default="", max_length=128)
    source_run_id: str = Field(default="", max_length=128)
    source_commit: str = Field(default="", max_length=64)
    source_actor: str = Field(default="system", max_length=128)
    supporting_evidence: list[str] = Field(default_factory=list)
    outcome_links: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    validation_state: MemoryValidationState = MemoryValidationState.PROPOSED
    contradictions: list[MemoryContradictionRecord] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)
    applied_in_projects: list[str] = Field(default_factory=list)
    changed_future_decision: bool | None = None
    outcome_impact_status: OutcomeImpactStatus = "not_yet_measured"
    rework_avoided_total: int = Field(default=0, ge=0)
    cost_saved_usd_total: float = Field(default=0.0, ge=0.0)
    version: str = Field(default="v1", max_length=32)
    recorded_at: str = Field(default_factory=_utcnow_iso)
    revalidated_at: str | None = None
    expires_at: str | None = None
    is_stale: bool = False
    staleness_reason: str | None = None
    uncertainty_flags: list[UncertaintyFlag] = Field(default_factory=list)
    caution_notice: str = Field(
        default="Engineering memory is evidence-scoped and subject to revision; verify against current project context.",
        max_length=400,
    )


class EngineeringMemoryDetail(EngineeringMemoryCard):
    """Full inspector view for a single Engineering Memory entry."""

    outcome_feedback: list[OutcomeFeedback] = Field(default_factory=list)
    history_events: list[dict[str, Any]] = Field(default_factory=list)
    typed_payload: dict[str, Any] = Field(default_factory=dict)
    source_store: Literal["control_plane_db", "lifecycle_store"] = "control_plane_db"


class EngineeringMemoryMetrics(BaseModel):
    """Truthful aggregate counts for Engineering Memory health and uncertainty."""

    total_entries: int = 0
    verified_entries: int = 0
    proposed_entries: int = 0
    contradicted_entries: int = 0
    stale_entries: int = 0
    archived_entries: int = 0
    changed_outcome_entries: int = 0
    missing_evidence_entries: int = 0
    total_rework_avoided: int = 0
    total_cost_saved_usd: float = 0.0


class EngineeringMemoryListResponse(BaseModel):
    """Filtered Engineering Memory workspace response."""

    query: str = ""
    mode: IntelligenceExperienceMode = IntelligenceExperienceMode.BUILDER
    project_id: str | None = None
    total_matching: int = 0
    metrics: EngineeringMemoryMetrics = Field(default_factory=EngineeringMemoryMetrics)
    entries: list[EngineeringMemoryCard] = Field(default_factory=list)
    reused_l3_capabilities: dict[str, dict[str, str]] = Field(default_factory=dict)


class RecordContradictionRequest(BaseModel):
    """Attach a counterexample/contradiction to an existing memory without deleting it."""

    counterexample: str = Field(min_length=3, max_length=1000)
    source_project_id: str = Field(default="", max_length=128)
    source_run_id: str = Field(default="", max_length=128)
    evidence_ref: str = Field(default="", max_length=256)
    actor: str = Field(default="engineer", max_length=128)


class RecordOutcomeImpactRequest(BaseModel):
    """Record whether applying a memory changed a future decision or outcome."""

    project_id: str = Field(min_length=1, max_length=128)
    outcome_ref: str = Field(min_length=1, max_length=256)
    changed_decision: bool
    rework_avoided: int = Field(default=0, ge=0)
    cost_saved_usd: float = Field(default=0.0, ge=0.0)
    notes: str = Field(default="", max_length=500)
    actor: str = Field(default="engineer", max_length=128)


class RevalidateMemoryRequest(BaseModel):
    """Revalidate a stale or proposed memory with fresh evidence."""

    evidence_refs: list[str] = Field(min_length=1)
    outcome_links: list[str] = Field(default_factory=list)
    extend_days: int = Field(default=90, ge=1, le=3650)
    actor: str = Field(default="verifier", max_length=128)
