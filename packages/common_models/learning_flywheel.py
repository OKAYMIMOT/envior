"""P8-05 — Outcome-based learning flywheel data models.

Defines typed Pydantic v2 contracts for outcome capture, memory update proposals,
evidence validation, confidence calibration, held-out evaluation, and regression
monitoring.

Reuses ENVIOR L3-verified capability patterns (instructor-data-models,
instructor-api-subsystem, instructor-container-blueprint,
resend-python-container-blueprint, openai-swarm-data-models,
qdrant-client-data-models, unleash-client-python-container-blueprint,
stripe-python-api-subsystem) and existing ENVIOR engineering memory contracts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator

from packages.common_models.engineering_memory import (
    MemoryScope,
    MemoryType,
    PatternKind,
    ReusabilityScope,
    utcnow_iso,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 contracts for outcomes, memory proposals, calibration, and evaluations.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane endpoints for outcome capture, validation, evaluation, and monitoring.",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated read-only held-out evaluation contract preventing benchmark contamination.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Structured regression alert payloads for monitoring and rollback notifications.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent task outcome and downstream benefit attribution schemas.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Semantic memory retrieval and fingerprint-based held-out contamination guard metadata.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Gradual trial activation and rollback controls for memory update proposals.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent outcome recording and cost-savings / budget attribution tracking.",
    },
}


class OutcomeStatus(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"
    NEUTRAL = "neutral"
    PARTIAL = "partial"
    REGRESSION = "regression"


class ProposalStatus(StrEnum):
    PROPOSED = "proposed"
    VALIDATED = "validated"
    REJECTED = "rejected"
    SUCCESSFUL = "successful"
    ROLLED_BACK = "rolled_back"


class RegressionSeverity(StrEnum):
    NONE = "none"
    WARNING = "warning"
    CRITICAL = "critical"


class OutcomeMetrics(BaseModel):
    """Measured quantitative metrics from a completed task or run."""

    pass_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    rework_count: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    quality_score: float = Field(default=0.0, ge=0.0, le=1.0)


class OutcomeCaptureRequest(BaseModel):
    """Request payload to capture a task or workflow outcome (success, failure, or neutral)."""

    task_id: str = Field(min_length=1, max_length=128)
    project_id: str | None = Field(default=None, max_length=128)
    run_id: str | None = Field(default=None, max_length=128)
    actor: str = Field(default="agent", min_length=1, max_length=128)
    status: OutcomeStatus
    summary: str = Field(min_length=3, max_length=2000)
    lesson_subject: str | None = Field(default=None, max_length=200)
    capability_ids: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    metrics: OutcomeMetrics = Field(default_factory=OutcomeMetrics)
    scope: MemoryScope = "shared"
    contains_private_user_data: bool = False
    explicit_share_authorized: bool = False
    is_held_out: bool = False
    benchmark_id: str | None = Field(default=None, max_length=128)
    content_fingerprint: str | None = Field(default=None, max_length=128)
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("evidence_refs")
    @classmethod
    def _clean_refs(cls, value: list[str]) -> list[str]:
        return [ref.strip() for ref in value if ref and ref.strip()]


class OutcomeRecord(BaseModel):
    """Durable record of a captured outcome (success, failure, neutral, partial, or regression)."""

    outcome_id: str
    task_id: str
    project_id: str | None = None
    run_id: str | None = None
    actor: str = "agent"
    status: OutcomeStatus
    summary: str
    lesson_subject: str | None = None
    capability_ids: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    metrics: OutcomeMetrics = Field(default_factory=OutcomeMetrics)
    scope: MemoryScope = "shared"
    contains_private_user_data: bool = False
    explicit_share_authorized: bool = False
    is_held_out: bool = False
    benchmark_id: str | None = None
    content_fingerprint: str
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    retained: bool = True
    captured_at: str = Field(default_factory=utcnow_iso)


class MemoryProposalRequest(BaseModel):
    """Request to propose a memory update derived from one or more captured outcomes."""

    source_outcome_ids: list[str] = Field(min_length=1)
    memory_type: MemoryType = "engineering"
    subject: str = Field(min_length=2, max_length=200)
    summary: str = Field(min_length=3, max_length=2000)
    typed_payload: dict[str, Any] = Field(default_factory=dict)
    pattern_kind: PatternKind = "observation"
    reusability: ReusabilityScope = "general"
    applicable_conditions: list[str] = Field(default_factory=list)
    known_failure_conditions: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    requested_scope: MemoryScope = "shared"
    explicit_share_authorized: bool = False
    initial_confidence: float = Field(default=0.4, ge=0.0, le=0.5)
    actor: str = Field(default="learning-flywheel", min_length=1, max_length=128)


class EvidenceValidationResult(BaseModel):
    """Result of validating evidence, contamination, privacy, and policy rules for a proposal."""

    proposal_id: str
    valid: bool
    evidence_count: int = 0
    contamination_detected: bool = False
    privacy_violation: bool = False
    policy_violations: list[str] = Field(default_factory=list)
    effective_scope: MemoryScope = "shared"
    validated_at: str = Field(default_factory=utcnow_iso)


class DownstreamBenefitRecord(BaseModel):
    """Measured effect of a proposed/validated memory update on a subsequent task."""

    trial_id: str
    proposal_id: str
    task_id: str
    outcome_id: str | None = None
    helped: bool
    status: OutcomeStatus
    baseline_pass_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    observed_pass_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    rework_avoided: int = Field(default=0, ge=0)
    cost_saved_usd: float = Field(default=0.0, ge=0.0)
    latency_delta_ms: float = 0.0
    notes: str = ""
    recorded_at: str = Field(default_factory=utcnow_iso)


class DownstreamTrialRequest(BaseModel):
    """Input for recording a later task's outcome when using a proposed memory update."""

    task_id: str = Field(min_length=1, max_length=128)
    outcome_id: str | None = None
    helped: bool
    status: OutcomeStatus = OutcomeStatus.SUCCESS
    baseline_pass_rate: float = Field(default=0.5, ge=0.0, le=1.0)
    observed_pass_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    rework_avoided: int = Field(default=0, ge=0)
    cost_saved_usd: float = Field(default=0.0, ge=0.0)
    latency_delta_ms: float = 0.0
    notes: str = ""
    actor: str = Field(default="evaluator", min_length=1, max_length=128)


class MemoryUpdateProposal(BaseModel):
    """A lifecycle-tracked memory update proposal in the outcome-based learning flywheel."""

    proposal_id: str
    memory_id: str | None = None
    source_outcome_ids: list[str]
    source_task_ids: list[str]
    memory_type: MemoryType
    subject: str
    summary: str
    typed_payload: dict[str, Any] = Field(default_factory=dict)
    pattern_kind: PatternKind = "observation"
    reusability: ReusabilityScope = "general"
    scope: MemoryScope = "shared"
    evidence_refs: list[str] = Field(default_factory=list)
    status: ProposalStatus = ProposalStatus.PROPOSED
    predicted_confidence: float = Field(default=0.4, ge=0.0, le=1.0)
    calibrated_confidence: float = Field(default=0.4, ge=0.0, le=1.0)
    demonstrated_benefit: bool = False
    beneficial_task_ids: list[str] = Field(default_factory=list)
    validation: EvidenceValidationResult | None = None
    trials: list[DownstreamBenefitRecord] = Field(default_factory=list)
    created_at: str = Field(default_factory=utcnow_iso)
    updated_at: str = Field(default_factory=utcnow_iso)


class CalibrationBucket(BaseModel):
    """Confidence calibration reliability bin."""

    bin_label: str
    lower_bound: float
    upper_bound: float
    count: int
    avg_predicted_confidence: float
    empirical_success_rate: float
    calibration_gap: float


class CalibrationReport(BaseModel):
    """Confidence calibration summary across evaluated proposals and trials."""

    total_trials: int
    brier_score: float = Field(ge=0.0, le=1.0)
    expected_calibration_error: float = Field(ge=0.0, le=1.0)
    overconfident_proposals: list[str] = Field(default_factory=list)
    underconfident_proposals: list[str] = Field(default_factory=list)
    buckets: list[CalibrationBucket] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utcnow_iso)


class HeldOutCase(BaseModel):
    """An isolated held-out benchmark case that must never contaminate learning memory."""

    case_id: str = Field(min_length=1, max_length=128)
    benchmark_id: str = Field(min_length=1, max_length=128)
    query: str = Field(min_length=2, max_length=500)
    expected_keywords: list[str] = Field(default_factory=list)
    baseline_score: float = Field(default=0.5, ge=0.0, le=1.0)
    content_fingerprint: str | None = Field(default=None, max_length=128)


class HeldOutEvaluationCaseResult(BaseModel):
    """Read-only evaluation result for a single held-out benchmark case."""

    case_id: str
    baseline_score: float
    with_memory_score: float
    score_delta: float
    retrieved_memory_ids: list[str] = Field(default_factory=list)
    contaminated: bool = False


class HeldOutEvaluationReport(BaseModel):
    """Aggregate read-only held-out evaluation report."""

    evaluation_id: str
    benchmark_id: str
    total_cases: int
    mean_baseline_score: float
    mean_with_memory_score: float
    mean_delta: float
    contamination_free: bool
    improved_cases: int
    regressed_cases: int
    case_results: list[HeldOutEvaluationCaseResult] = Field(default_factory=list)
    evaluated_at: str = Field(default_factory=utcnow_iso)


class RegressionAlert(BaseModel):
    """Detected regression from post-update monitoring or held-out evaluation."""

    alert_id: str
    proposal_id: str
    memory_id: str | None = None
    severity: RegressionSeverity
    reason: str
    metric_deltas: dict[str, float] = Field(default_factory=dict)
    rolled_back: bool = False
    detected_at: str = Field(default_factory=utcnow_iso)


class RegressionMonitorReport(BaseModel):
    """Summary of regression monitoring across active proposals and outcomes."""

    checked_proposals: int
    alerts: list[RegressionAlert] = Field(default_factory=list)
    rolled_back_proposal_ids: list[str] = Field(default_factory=list)
    healthy: bool = True
    checked_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
