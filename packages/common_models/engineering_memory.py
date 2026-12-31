"""P2-07: Canonical typed schemas and write-policy models for Engineering Memory Lifecycle."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

MemoryType = Literal[
    "project",
    "engineering",
    "capability",
    "model",
    "operational",
    "user_preference",
    "evaluation",
]

MemoryScope = Literal["shared", "private_project", "private_user"]
ReusabilityScope = Literal["general", "context_specific"]
OutcomeType = Literal["success", "failure", "partial", "regression"]
PatternKind = Literal["successful_pattern", "failure_lesson", "observation"]
LifecycleStatus = Literal[
    "proposed",
    "promoted",
    "contradicted",
    "corrected",
    "consolidated",
    "expired",
    "archived",
]

HIGH_CONFIDENCE_THRESHOLD = 0.5


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


# ---------------------------------------------------------------------------
# Typed payloads by memory type (Roadmap 3.10)
# ---------------------------------------------------------------------------


class ProjectMemoryPayload(BaseModel):
    goals: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    unresolved_issues: list[str] = Field(default_factory=list)
    state: str = "active"


class EngineeringMemoryPayload(BaseModel):
    pattern_name: str = ""
    implementation_lesson: str = ""
    debugging_path: list[str] = Field(default_factory=list)
    failure_causes: list[str] = Field(default_factory=list)
    successful_fixes: list[str] = Field(default_factory=list)
    failed_approaches: list[str] = Field(default_factory=list)


class CapabilityMemoryPayload(BaseModel):
    capability_id: str = Field(min_length=1)
    outcome: Literal["worked", "failed", "adapted"]
    adaptation_notes: str = ""
    environment: dict[str, Any] = Field(default_factory=dict)


class ModelMemoryPayload(BaseModel):
    model_id: str = Field(min_length=1)
    task_type: str = Field(min_length=1)
    pass_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    latency_ms: float | None = Field(default=None, ge=0.0)
    cost_usd: float | None = Field(default=None, ge=0.0)
    constraints: list[str] = Field(default_factory=list)


class OperationalMemoryPayload(BaseModel):
    service: str = Field(min_length=1)
    latency_ms: float | None = Field(default=None, ge=0.0)
    cost_usd: float | None = Field(default=None, ge=0.0)
    failure_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    resource_usage: dict[str, Any] = Field(default_factory=dict)
    recovery_behavior: str = ""


class UserPreferenceMemoryPayload(BaseModel):
    preference_key: str = Field(min_length=1)
    preference_value: Any
    workflow_area: str = "general"
    allow_shared_training: bool = False


class EvaluationMemoryPayload(BaseModel):
    benchmark_id: str = Field(min_length=1)
    metric_scores: dict[str, float] = Field(default_factory=dict)
    regression_detected: bool = False
    confidence_delta: float = 0.0


TYPED_PAYLOAD_MODELS: dict[str, type[BaseModel]] = {
    "project": ProjectMemoryPayload,
    "engineering": EngineeringMemoryPayload,
    "capability": CapabilityMemoryPayload,
    "model": ModelMemoryPayload,
    "operational": OperationalMemoryPayload,
    "user_preference": UserPreferenceMemoryPayload,
    "evaluation": EvaluationMemoryPayload,
}


def validate_typed_payload(memory_type: MemoryType, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a memory_type-specific payload."""
    model_cls = TYPED_PAYLOAD_MODELS[memory_type]
    return model_cls.model_validate(payload).model_dump()


# ---------------------------------------------------------------------------
# Provenance, history, outcome feedback, and canonical MemoryEntry
# ---------------------------------------------------------------------------


class MemoryProvenance(BaseModel):
    source: str = Field(default="agent", min_length=1, max_length=64)
    actor: str = Field(default="system", min_length=1, max_length=128)
    project_id: str | None = None
    run_id: str | None = None
    commit_sha: str | None = None


class MemoryHistoryEvent(BaseModel):
    timestamp: str = Field(default_factory=utcnow_iso)
    event_type: Literal[
        "created",
        "promoted",
        "corrected",
        "contradicted",
        "consolidated",
        "revalidated",
        "feedback",
        "expired",
    ]
    actor: str = "system"
    reason: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class OutcomeFeedback(BaseModel):
    outcome_ref: str = Field(min_length=1)
    helped: bool
    rework_avoided: int = Field(default=0, ge=0)
    cost_saved_usd: float = Field(default=0.0, ge=0.0)
    notes: str = ""
    recorded_at: str = Field(default_factory=utcnow_iso)


class MemoryEntryCreate(BaseModel):
    memory_type: MemoryType
    subject: str = Field(min_length=2, max_length=200)
    summary: str = Field(min_length=3)
    typed_payload: dict[str, Any] = Field(default_factory=dict)
    outcome_type: OutcomeType = "success"
    pattern_kind: PatternKind = "observation"
    reusability: ReusabilityScope = "general"
    applicable_conditions: list[str] = Field(default_factory=list)
    known_failure_conditions: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    scope: MemoryScope | None = None
    provenance: MemoryProvenance = Field(default_factory=MemoryProvenance)
    evidence_refs: list[str] = Field(default_factory=list)
    outcome_links: list[str] = Field(default_factory=list)
    verified: bool = False
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    expires_at: str | None = None
    revalidation_days: int = Field(default=90, ge=1, le=3650)

    @model_validator(mode="after")
    def _enforce_write_policy(self) -> MemoryEntryCreate:
        # 1. Default scope: user_preference is private_user unless explicitly set.
        if self.scope is None:
            self.scope = "private_user" if self.memory_type == "user_preference" else "shared"

        # 2. Private user preference isolation.
        if self.memory_type == "user_preference" and self.scope == "shared":
            raise ValueError("user_preference memory cannot be stored in shared scope.")

        # 3. Evidence-backed write policy.
        clean_evidence = [e.strip() for e in self.evidence_refs if e and e.strip()]
        if not clean_evidence:
            raise ValueError("Every engineering memory entry requires at least one evidence_ref.")
        self.evidence_refs = clean_evidence
        self.outcome_links = [o.strip() for o in self.outcome_links if o and o.strip()]

        # 4. A failed attempt MUST NEVER be stored as a successful pattern.
        if (
            self.outcome_type in {"failure", "regression"}
            and self.pattern_kind == "successful_pattern"
        ):
            raise ValueError(
                "A failed or regressed attempt cannot be stored as a successful_pattern; "
                "use pattern_kind='failure_lesson' or 'observation'."
            )
        if self.memory_type == "capability":
            cap_outcome = self.typed_payload.get("outcome")
            if cap_outcome == "failed" and self.pattern_kind == "successful_pattern":
                raise ValueError(
                    "A failed capability attempt cannot be stored as a successful_pattern."
                )

        # 5. Context-specific lessons must state applicable_conditions or project_id.
        if (
            self.reusability == "context_specific"
            and not self.applicable_conditions
            and not self.provenance.project_id
        ):
            raise ValueError(
                "Context-specific lessons must specify applicable_conditions or provenance.project_id."
            )

        # 6. High-confidence or verified promotion policy.
        if not self.verified and self.confidence > HIGH_CONFIDENCE_THRESHOLD:
            raise ValueError(
                "Unverified memory cannot exceed confidence 0.5; propose first and promote with verified outcomes."
            )
        if self.verified and not self.outcome_links:
            raise ValueError("Verified/promoted memory requires at least one outcome_link.")

        # 7. Validate typed payload against the schema for memory_type.
        self.typed_payload = validate_typed_payload(self.memory_type, self.typed_payload)
        return self


class MemoryEntry(BaseModel):
    memory_id: str
    memory_type: MemoryType
    subject: str
    summary: str
    typed_payload: dict[str, Any] = Field(default_factory=dict)
    outcome_type: OutcomeType = "success"
    pattern_kind: PatternKind = "observation"
    reusability: ReusabilityScope = "general"
    applicable_conditions: list[str] = Field(default_factory=list)
    known_failure_conditions: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    scope: MemoryScope = "shared"
    provenance: MemoryProvenance = Field(default_factory=MemoryProvenance)
    evidence_refs: list[str] = Field(default_factory=list)
    outcome_links: list[str] = Field(default_factory=list)
    verified: bool = False
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    status: LifecycleStatus = "proposed"
    version: int = 1
    supersedes: str | None = None
    superseded_by: str | None = None
    contradicts: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utcnow_iso)
    updated_at: str = Field(default_factory=utcnow_iso)
    expires_at: str | None = None
    revalidated_at: str | None = None
    revalidation_days: int = 90
    feedback_history: list[OutcomeFeedback] = Field(default_factory=list)
    history: list[MemoryHistoryEvent] = Field(default_factory=list)


class RetrievalResult(BaseModel):
    entry: MemoryEntry
    score: float
    confidence: float
    effective_confidence: float
    evidence_refs: list[str]
    outcome_links: list[str]
    reusability: ReusabilityScope
    contradicts: list[str] = Field(default_factory=list)
    score_breakdown: dict[str, float] = Field(default_factory=dict)
