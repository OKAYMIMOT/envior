"""P8-01 — Self-improvement signal detector data models.

Defines typed Pydantic v2 contracts for evidence-backed weakness detection,
all 8 self-improvement signal categories, duplicate proposal clustering,
impact/confidence/risk/effort estimation, and strict read-only safety guarantees.

Reuses ENVIOR L3-verified capability patterns (instructor-data-models,
instructor-api-subsystem, instructor-container-blueprint,
resend-python-container-blueprint, openai-swarm-data-models,
qdrant-client-data-models, unleash-client-python-container-blueprint,
stripe-python-api-subsystem).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 contracts for signals, evidence links, clusters, and estimates.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane endpoints for signal detection, inspection, and clustering.",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Read-only containerized detector contract with zero workspace mutation.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Structured alert and incident/feedback evidence payloads for weakness reporting.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent task failure and repair/rework execution telemetry schemas.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Retrieval precision scoring and semantic similarity clustering metadata.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Configurable signal detection thresholds and protected-path risk gating.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Expensive model routing cost-variance and spend-anomaly accounting.",
    },
}


class SignalCategory(StrEnum):
    """The 8 evidence-backed weakness signal categories required by P8-01."""

    REPEATED_FAILED_TASKS = "repeated_failed_tasks"
    HIGH_REPAIR_REWORK_RATE = "high_repair_rework_rate"
    LOW_RETRIEVAL_PRECISION = "low_retrieval_precision"
    EXPENSIVE_MODEL_ROUTING = "expensive_model_routing"
    UI_TASK_ABANDONMENT = "ui_task_abandonment"
    VERIFIER_FALSE_POSITIVE_NEGATIVE = "verifier_false_positive_negative"
    PRODUCTION_INCIDENT = "production_incident"
    USER_FEEDBACK = "user_feedback"


class EvidenceSourceSystem(StrEnum):
    """Canonical ENVIOR subsystems that emit measurable telemetry evidence."""

    TASK_LEDGER = "task_ledger"
    ENGINEERING_BENCHMARK = "engineering_benchmark"
    CONTEXT_PACK_RETRIEVAL = "context_pack_retrieval"
    ADAPTIVE_MODEL_ROUTER = "adaptive_model_router"
    COST_TELEMETRY = "cost_telemetry"
    UX_TELEMETRY = "ux_telemetry"
    VERIFICATION_CENTER = "verification_center"
    PRODUCTION_MONITORING = "production_monitoring"
    USER_FEEDBACK_CHANNEL = "user_feedback_channel"


class SeverityLevel(StrEnum):
    """Discrete severity / impact / risk level."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ConfidenceLevel(StrEnum):
    """Discrete confidence level based on sample size and consistency."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class EffortSize(StrEnum):
    """T-shirt sizing for estimated engineering effort."""

    XS = "xs"
    S = "s"
    M = "m"
    L = "l"
    XL = "xl"


class MeasuredEvidence(BaseModel):
    """Immutable link to measured evidence backing a signal or proposal."""

    evidence_id: str = Field(..., min_length=1)
    source_system: EvidenceSourceSystem
    metric_name: str = Field(..., min_length=1)
    observed_value: float
    threshold_value: float
    unit: str = Field(default="ratio")
    sample_size: int = Field(default=1, ge=1)
    artifact_ref: str | None = Field(
        default=None,
        description="Pointer to run ID, report artifact, incident ID, or trace.",
    )
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    summary: str = Field(..., min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SignalThresholds(BaseModel):
    """Configurable thresholds governing when observations become weakness signals."""

    min_repeated_task_failures: int = Field(default=3, ge=2)
    max_repair_rework_rate: float = Field(default=0.25, ge=0.0, le=1.0)
    min_retrieval_precision: float = Field(default=0.70, ge=0.0, le=1.0)
    max_model_cost_multiplier: float = Field(default=1.50, ge=1.0)
    max_ui_abandonment_rate: float = Field(default=0.20, ge=0.0, le=1.0)
    max_verifier_error_rate: float = Field(default=0.05, ge=0.0, le=1.0)
    min_incident_severity: SeverityLevel = Field(default=SeverityLevel.MEDIUM)
    max_user_satisfaction_score: float = Field(default=3.0, ge=1.0, le=5.0)
    cluster_similarity_threshold: float = Field(default=0.45, ge=0.0, le=1.0)


class SignalObservation(BaseModel):
    """Raw measurable observation ingested from ENVIOR telemetry or benchmarks."""

    observation_id: str = Field(..., min_length=1)
    category: SignalCategory
    component: str = Field(
        ...,
        min_length=1,
        description="Affected ENVIOR module, subsystem, or route (e.g. workers/intelligence/context_pack_builder.py).",
    )
    symptom_key: str = Field(
        default="",
        description="Optional normalized failure signature or root-cause fingerprint for clustering.",
    )
    title: str = Field(..., min_length=1)
    description: str = Field(default="")
    source_system: EvidenceSourceSystem
    metric_name: str = Field(..., min_length=1)
    observed_value: float
    threshold_value: float | None = None
    unit: str = Field(default="ratio")
    sample_size: int = Field(default=1, ge=1)
    artifact_ref: str | None = None
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    severity_hint: SeverityLevel | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ImpactEstimate(BaseModel):
    """Estimated improvement impact if the detected weakness is resolved."""

    score: float = Field(..., ge=0.0, le=1.0)
    level: SeverityLevel
    rationale: str = Field(..., min_length=1)


class ConfidenceEstimate(BaseModel):
    """Estimated statistical/evidential confidence in the detected weakness."""

    score: float = Field(..., ge=0.0, le=1.0)
    level: ConfidenceLevel
    sample_size: int = Field(..., ge=1)
    evidence_count: int = Field(..., ge=1)
    rationale: str = Field(..., min_length=1)


class RiskEstimate(BaseModel):
    """Estimated operational/regression risk of changing the affected component."""

    score: float = Field(..., ge=0.0, le=1.0)
    level: SeverityLevel
    protected_path_touched: bool = False
    rationale: str = Field(..., min_length=1)


class EffortEstimate(BaseModel):
    """Estimated engineering effort to address the detected weakness."""

    score: float = Field(..., ge=0.0, le=1.0)
    size: EffortSize
    estimated_hours: float = Field(..., gt=0.0)
    rationale: str = Field(..., min_length=1)


class EstimateBreakdown(BaseModel):
    """Complete impact, confidence, risk, and effort estimate for a proposal."""

    impact: ImpactEstimate
    confidence: ConfidenceEstimate
    risk: RiskEstimate
    effort: EffortEstimate
    priority_score: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Composite ranking score balancing impact & confidence against risk & effort.",
    )


class ImprovementSignal(BaseModel):
    """A single validated weakness signal backed by measured evidence."""

    signal_id: str = Field(..., min_length=1)
    category: SignalCategory
    component: str = Field(..., min_length=1)
    symptom_key: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    evidence_links: list[MeasuredEvidence] = Field(..., min_length=1)
    detected_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("evidence_links")
    @classmethod
    def _require_evidence(cls, value: list[MeasuredEvidence]) -> list[MeasuredEvidence]:
        if not value:
            raise ValueError("Every ImprovementSignal must link to at least one MeasuredEvidence.")
        return value


class ImprovementProposal(BaseModel):
    """Evidence-backed, read-only self-improvement proposal candidate."""

    proposal_id: str = Field(..., min_length=1)
    cluster_id: str = Field(..., min_length=1)
    category: SignalCategory
    title: str = Field(..., min_length=1)
    problem_statement: str = Field(..., min_length=1)
    recommended_focus: str = Field(..., min_length=1)
    affected_components: list[str] = Field(..., min_length=1)
    evidence_links: list[MeasuredEvidence] = Field(..., min_length=1)
    estimates: EstimateBreakdown
    code_changes_made: Literal[False] = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("evidence_links")
    @classmethod
    def _require_evidence_links(cls, value: list[MeasuredEvidence]) -> list[MeasuredEvidence]:
        if not value:
            raise ValueError("Every ImprovementProposal must link to measured evidence.")
        return value


class ProposalCluster(BaseModel):
    """Cluster of duplicate or closely related improvement signals/proposals."""

    cluster_id: str = Field(..., min_length=1)
    category: SignalCategory
    canonical_component: str = Field(..., min_length=1)
    symptom_fingerprint: str = Field(..., min_length=1)
    member_signal_ids: list[str] = Field(..., min_length=1)
    duplicate_count: int = Field(..., ge=0)
    affected_components: list[str] = Field(..., min_length=1)
    evidence_links: list[MeasuredEvidence] = Field(..., min_length=1)
    representative_proposal: ImprovementProposal
    first_seen_at: datetime
    last_seen_at: datetime


class ReadOnlySafetyAudit(BaseModel):
    """Explicit invariant confirming the P8-01 detector made zero code modifications."""

    read_only_enforced: Literal[True] = True
    code_changes_made: Literal[False] = False
    mutated_files: list[str] = Field(default_factory=list)
    allowed_actions: list[str] = Field(
        default_factory=lambda: [
            "read_observations",
            "evaluate_thresholds",
            "cluster_duplicates",
            "estimate_impact_confidence_risk_effort",
            "emit_proposals",
        ]
    )

    @field_validator("mutated_files")
    @classmethod
    def _forbid_mutated_files(cls, value: list[str]) -> list[str]:
        if value:
            raise ValueError("P8-01 signal detector must never mutate files or code.")
        return value


class DetectionRequest(BaseModel):
    """Request payload for running the P8-01 self-improvement signal detector."""

    run_label: str = Field(default="ad-hoc")
    observations: list[SignalObservation] = Field(default_factory=list)
    thresholds: SignalThresholds = Field(default_factory=SignalThresholds)


class DetectionReport(BaseModel):
    """Complete output of a read-only P8-01 signal detection run."""

    report_id: str = Field(..., min_length=1)
    run_label: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    total_observations_ingested: int = Field(..., ge=0)
    signals_detected_count: int = Field(..., ge=0)
    clusters_count: int = Field(..., ge=0)
    duplicates_collapsed_count: int = Field(..., ge=0)
    signals_by_category: dict[str, int] = Field(default_factory=dict)
    signals: list[ImprovementSignal] = Field(default_factory=list)
    clusters: list[ProposalCluster] = Field(default_factory=list)
    proposals: list[ImprovementProposal] = Field(default_factory=list)
    safety_audit: ReadOnlySafetyAudit = Field(default_factory=ReadOnlySafetyAudit)
    l3_capabilities_reused: list[str] = Field(
        default_factory=lambda: list(L3_VERIFIED_CAPABILITIES.keys())
    )
