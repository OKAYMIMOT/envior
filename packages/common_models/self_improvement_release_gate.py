"""P8-04 — Self-improvement evaluation and release gate data models.

Defines typed Pydantic v2 contracts for proving that a self-improvement
candidate measurably improves ENVIOR before gradual, reversible production
rollout:
- Baseline vs. candidate benchmark comparison with target + guardrail metrics
- Full relevant regression suite results
- Security and verifier review (including independent adversarial review for verifier changes)
- Performance and cost comparison
- Human approval decisions
- Gradual, reversible rollout stages and rollback automation
- Learning record retention for failed candidates and rolled-back releases

Reuses P7-01, P8-01, and P8-02 contracts and ENVIOR L3-verified capabilities:
instructor-container-blueprint, instructor-data-models, instructor-api-subsystem,
resend-python-container-blueprint, openai-swarm-data-models,
qdrant-client-data-models, unleash-client-python-container-blueprint,
stripe-python-api-subsystem.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from packages.common_models.engineering_task_benchmark import PromotionVerdict
from packages.common_models.self_improvement_proposals import (
    ApprovalStatus,
    MetricTarget,
    ProtectedControlCategory,
)
from packages.common_models.self_improvement_signals import (
    L3_VERIFIED_CAPABILITIES,
    SeverityLevel,
)

P8_04_REUSED_L3_CAPABILITIES: list[str] = list(L3_VERIFIED_CAPABILITIES.keys())

P8_04_CAPABILITY_ROLES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 evaluation reports, gate verdicts, rollout plans, and learning records.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane release gate endpoints for evaluation, approval, rollout, and rollback.",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated containerized evaluation and regression suite execution contract.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Structured approval notifications, rollback alerts, and learning-record summaries.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Independent adversarial reviewer separation and multi-agent audit attribution.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Retained failed-candidate and rollback learning record indexing metadata.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Gradual staged rollout (shadow, canary 10%, canary 50%, full) and instant rollback toggles.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Baseline vs. candidate cost-per-task and latency regression budget enforcement.",
    },
}


class GateStatus(StrEnum):
    """Aggregate status of the P8-04 self-improvement release gate."""

    PASSED = "passed"
    FAILED = "failed"
    PENDING_APPROVAL = "pending_approval"


class RolloutStage(StrEnum):
    """Gradual production rollout stages for an approved self-improvement release."""

    NOT_STARTED = "not_started"
    SHADOW = "shadow"
    CANARY_10 = "canary_10"
    CANARY_50 = "canary_50"
    FULL_PRODUCTION = "full_production"
    ROLLED_BACK = "rolled_back"


class RolloutStatus(StrEnum):
    """Lifecycle status of a gradual rollout plan."""

    IDLE = "idle"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    ROLLED_BACK = "rolled_back"


DEFAULT_ROLLOUT_SEQUENCE: list[RolloutStage] = [
    RolloutStage.SHADOW,
    RolloutStage.CANARY_10,
    RolloutStage.CANARY_50,
    RolloutStage.FULL_PRODUCTION,
]

ROLLOUT_STAGE_TRAFFIC_PERCENT: dict[RolloutStage, int] = {
    RolloutStage.NOT_STARTED: 0,
    RolloutStage.SHADOW: 0,
    RolloutStage.CANARY_10: 10,
    RolloutStage.CANARY_50: 50,
    RolloutStage.FULL_PRODUCTION: 100,
    RolloutStage.ROLLED_BACK: 0,
}


class GuardrailMetricCheck(BaseModel):
    """Guardrail metric that must not regress beyond its allowed tolerance."""

    metric_name: str = Field(..., min_length=1)
    baseline_value: float
    candidate_value: float
    direction: Literal["increase", "decrease"]
    max_regression_tolerance: float = Field(default=0.0, ge=0.0)
    unit: str = Field(default="ratio", min_length=1)


class BenchmarkComparisonInput(BaseModel):
    """Baseline vs. candidate benchmark comparison input."""

    target_metric: MetricTarget
    candidate_target_value: float
    guardrails: list[GuardrailMetricCheck] = Field(default_factory=list)
    baseline_benchmark_run_id: str | None = None
    candidate_benchmark_run_id: str | None = None


class BenchmarkComparisonResult(BaseModel):
    """Outcome of comparing candidate benchmark results against baseline and guardrails."""

    target_metric_name: str
    baseline_value: float
    target_value: float
    candidate_value: float
    observed_delta: float
    target_improved: bool
    meets_minimum_delta: bool
    meets_target_value: bool
    guardrail_violations: list[str] = Field(default_factory=list)
    passed: bool
    reasons: list[str] = Field(default_factory=list)


class RegressionSuiteInput(BaseModel):
    """Results from running the full relevant regression suite."""

    suite_name: str = Field(default="envior-regression", min_length=1)
    total_tests: int = Field(..., ge=1)
    passed_tests: int = Field(..., ge=0)
    failed_tests: int = Field(default=0, ge=0)
    skipped_tests: int = Field(default=0, ge=0)
    flaky_tests: int = Field(default=0, ge=0)
    affected_subsystems: list[str] = Field(default_factory=list)
    command: str = Field(default="pytest", min_length=1)

    @model_validator(mode="after")
    def _validate_counts(self) -> RegressionSuiteInput:
        if self.passed_tests + self.failed_tests + self.skipped_tests > self.total_tests:
            raise ValueError(
                "Sum of passed_tests, failed_tests, and skipped_tests cannot exceed total_tests."
            )
        return self


class RegressionSuiteResult(BaseModel):
    """Evaluation outcome for the regression suite gate."""

    suite_name: str
    total_tests: int
    passed_tests: int
    failed_tests: int
    pass_rate: float = Field(..., ge=0.0, le=1.0)
    passed: bool
    reasons: list[str] = Field(default_factory=list)


class SecurityAndVerifierReviewInput(BaseModel):
    """Security scan and verifier/adversarial review evidence."""

    touches_verifier: bool = False
    touched_files: list[str] = Field(default_factory=list)
    security_scan_passed: bool = True
    critical_vulnerabilities: int = Field(default=0, ge=0)
    high_vulnerabilities: int = Field(default=0, ge=0)
    verifier_review_passed: bool = True
    adversarial_review_completed: bool = False
    adversarial_reviewer_id: str | None = None
    author_agent_id: str = Field(default="self-improvement-agent", min_length=1)
    adversarial_findings: list[str] = Field(default_factory=list)


class SecurityAndVerifierReviewResult(BaseModel):
    """Evaluation outcome for security and verifier review (with adversarial check)."""

    touches_verifier: bool
    independent_adversarial_review_required: bool
    independent_adversarial_review_satisfied: bool
    security_passed: bool
    verifier_passed: bool
    passed: bool
    blocking_reasons: list[str] = Field(default_factory=list)


class PerformanceCostComparisonInput(BaseModel):
    """Baseline vs. candidate latency and cost comparison input."""

    baseline_p95_latency_ms: float = Field(..., gt=0.0)
    candidate_p95_latency_ms: float = Field(..., gt=0.0)
    baseline_cost_per_task_usd: float = Field(..., ge=0.0)
    candidate_cost_per_task_usd: float = Field(..., ge=0.0)
    max_latency_regression_pct: float = Field(default=10.0, ge=0.0)
    max_cost_regression_pct: float = Field(default=10.0, ge=0.0)


class PerformanceCostComparisonResult(BaseModel):
    """Evaluation outcome for latency and cost regression budgets."""

    latency_delta_pct: float
    cost_delta_pct: float
    latency_within_budget: bool
    cost_within_budget: bool
    passed: bool
    reasons: list[str] = Field(default_factory=list)


class HumanApprovalRecord(BaseModel):
    """Human approval gate state for releasing a self-improvement candidate."""

    required: bool = True
    status: ApprovalStatus = ApprovalStatus.PENDING_REVIEW
    reviewer_id: str | None = None
    decision_note: str | None = None
    decided_at: str | None = None


class LearningRecord(BaseModel):
    """Retained learning record for failed candidates and rolled-back releases."""

    record_id: str = Field(..., min_length=1)
    evaluation_id: str = Field(..., min_length=1)
    proposal_id: str = Field(..., min_length=1)
    outcome: Literal["rejected_candidate", "rolled_back_release", "promoted_release"]
    failure_categories: list[str] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)
    target_metric_name: str = Field(..., min_length=1)
    observed_delta: float
    lessons_summary: str = Field(..., min_length=1)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class RolloutStepEvent(BaseModel):
    """Audit event recorded for each gradual rollout or rollback transition."""

    stage: RolloutStage
    traffic_percent: int = Field(..., ge=0, le=100)
    status: Literal["applied", "verified", "rolled_back"]
    actor: str = Field(..., min_length=1)
    note: str = ""
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class RolloutPlan(BaseModel):
    """Gradual, reversible production rollout plan for an approved candidate."""

    rollout_id: str = Field(..., min_length=1)
    evaluation_id: str = Field(..., min_length=1)
    proposal_id: str = Field(..., min_length=1)
    current_stage: RolloutStage = RolloutStage.NOT_STARTED
    status: RolloutStatus = RolloutStatus.IDLE
    current_traffic_percent: int = Field(default=0, ge=0, le=100)
    reversible: bool = True
    rollback_ref: str = Field(..., min_length=1)
    stage_sequence: list[RolloutStage] = Field(
        default_factory=lambda: list(DEFAULT_ROLLOUT_SEQUENCE)
    )
    events: list[RolloutStepEvent] = Field(default_factory=list)
    rollback_reason: str | None = None


class EvaluationGateRequest(BaseModel):
    """Input payload for evaluating a self-improvement candidate at the release gate."""

    proposal_id: str = Field(..., min_length=1)
    workspace_id: str = Field(..., min_length=1)
    candidate_commit_sha: str = Field(..., min_length=7)
    rollback_ref: str = Field(..., min_length=1)
    risk_level: SeverityLevel = SeverityLevel.MEDIUM
    touched_protected_controls: list[ProtectedControlCategory] = Field(default_factory=list)
    benchmark: BenchmarkComparisonInput
    regression_suite: RegressionSuiteInput
    security_verifier_review: SecurityAndVerifierReviewInput
    performance_cost: PerformanceCostComparisonInput
    require_human_approval: bool = True


class EvaluationGateReport(BaseModel):
    """Complete P8-04 evaluation and release gate report."""

    evaluation_id: str = Field(..., min_length=1)
    proposal_id: str = Field(..., min_length=1)
    workspace_id: str = Field(..., min_length=1)
    candidate_commit_sha: str = Field(..., min_length=7)
    rollback_ref: str = Field(..., min_length=1)
    verdict: PromotionVerdict
    gate_status: GateStatus
    benchmark_result: BenchmarkComparisonResult
    regression_result: RegressionSuiteResult
    security_verifier_result: SecurityAndVerifierReviewResult
    performance_cost_result: PerformanceCostComparisonResult
    human_approval: HumanApprovalRecord
    blocking_reasons: list[str] = Field(default_factory=list)
    learning_record_id: str | None = None
    rollout_plan: RolloutPlan | None = None
    reused_l3_capabilities: list[str] = Field(
        default_factory=lambda: list(P8_04_REUSED_L3_CAPABILITIES)
    )
    evaluated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class HumanApprovalDecisionRequest(BaseModel):
    """Human reviewer decision for a pending self-improvement release gate."""

    reviewer_id: str = Field(..., min_length=1)
    approved: bool
    decision_note: str = Field(..., min_length=1)


class RolloutAdvanceRequest(BaseModel):
    """Request to advance a gradual rollout to its next stage."""

    actor: str = Field(default="release-operator", min_length=1)
    note: str = ""
    guardrail_healthy: bool = True


class RolloutRollbackRequest(BaseModel):
    """Request to reverse an active or completed rollout back to rollback_ref."""

    actor: str = Field(default="release-operator", min_length=1)
    reason: str = Field(..., min_length=1)
