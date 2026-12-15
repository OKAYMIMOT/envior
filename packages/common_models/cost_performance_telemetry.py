"""P7-06: End-to-end cost and performance telemetry data models.

Measures cost per verified outcome across model, API, compute, sandbox, storage,
and human review costs, with per-project and per-task budgets, latency/retry
tracking, cost attribution, estimate-vs-actual comparison, and strict secret/prompt
redaction metadata.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

# L3-verified ENVIOR capabilities reused by P7-06 End-to-End Cost & Performance Telemetry.
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 telemetry event, budget policy, and attribution contracts.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Control-plane REST API patterns for cost telemetry ingestion and dashboards.",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated worker compute and sandbox runtime cost attribution metadata.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "USD spend accounting, budget overruns, and estimate-vs-actual variance tracking.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Workflow and task execution attribution across multi-agent runs.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Storage, embedding, and vector index cost attribution metadata.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy-driven budget overrun behavior gating (warn, throttle, approval, safe_stop).",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Budget overrun alert and human-review escalation notification contract alignment.",
    },
}


class CostCategory(StrEnum):
    """Supported end-to-end cost categories."""

    MODEL = "model"
    API = "api"
    COMPUTE = "compute"
    SANDBOX = "sandbox"
    STORAGE = "storage"
    HUMAN_REVIEW = "human_review"


class OutcomeStatus(StrEnum):
    """Verification outcome of a tracked operation or workflow step."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    FAILED = "failed"
    REWORK = "rework"


class BudgetOverrunAction(StrEnum):
    """Defined behavior triggered when a project or task budget is exceeded."""

    WARN = "warn"
    THROTTLE = "throttle"
    REQUIRE_APPROVAL = "require_approval"
    SAFE_STOP = "safe_stop"


class CostPerformanceEvent(BaseModel):
    """A single redacted end-to-end cost and performance telemetry record."""

    event_id: str = Field(min_length=1, max_length=128)
    project_id: str = Field(min_length=1, max_length=128)
    workflow_id: str = Field(min_length=1, max_length=128)
    task_id: str = Field(min_length=1, max_length=128)
    category: CostCategory
    actual_cost_usd: float = Field(ge=0.0)
    estimated_cost_usd: float | None = Field(default=None, ge=0.0)
    provider: str = Field(default="internal", min_length=1, max_length=128)
    model_id: str | None = Field(default=None, max_length=128)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    retries: int = Field(default=0, ge=0)
    outcome_status: OutcomeStatus = OutcomeStatus.UNVERIFIED
    accepted_quality: float | None = Field(default=None, ge=0.0, le=1.0)
    rework_required: bool = False
    rework_reason: str | None = Field(default=None, max_length=512)
    unit_quantity: float = Field(default=1.0, ge=0.0)
    unit_name: str = Field(default="operation", max_length=64)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = Field(default_factory=dict)
    redacted: bool = False

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class BudgetPolicy(BaseModel):
    """Per-project or per-task budget limit and overrun behavior policy."""

    scope: str = Field(pattern="^(project|task|global)$")
    scope_id: str | None = Field(default=None, max_length=128)
    max_spend_usd: float | None = Field(default=None, ge=0.0)
    max_tokens: int | None = Field(default=None, ge=0)
    max_requests: int | None = Field(default=None, ge=0)
    warning_threshold_ratio: float = Field(default=0.8, ge=0.0, le=1.0)
    overrun_action: BudgetOverrunAction = BudgetOverrunAction.SAFE_STOP


class BudgetEvaluation(BaseModel):
    """Result of evaluating a budget check or recorded spend against active policies."""

    allowed: bool
    safe_stop: bool
    throttled: bool = False
    requires_approval: bool = False
    warning: bool = False
    action_triggered: BudgetOverrunAction | None = None
    violated_scope: str | None = None
    reason: str = "within budget"
    current_spend_usd: float = 0.0
    max_spend_usd: float | None = None
    utilization_ratio: float | None = None


class EstimateComparison(BaseModel):
    """Comparison between estimated and actual costs."""

    compared_events: int = 0
    total_estimated_cost_usd: float = 0.0
    total_actual_cost_usd: float = 0.0
    variance_usd: float = 0.0
    variance_pct: float | None = None
    over_estimate_count: int = 0
    under_estimate_count: int = 0


class CategoryBreakdown(BaseModel):
    """Cost and performance rollup for a single CostCategory."""

    category: CostCategory
    event_count: int = 0
    actual_cost_usd: float = 0.0
    estimated_cost_usd: float = 0.0
    share_of_total_cost: float = 0.0
    avg_latency_ms: float = 0.0
    total_retries: int = 0


class LatencyRetryMetrics(BaseModel):
    """Latency percentiles and retry telemetry."""

    avg_latency_ms: float = 0.0
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    p99_latency_ms: float = 0.0
    total_retries: int = 0
    retry_rate: float = 0.0
    retried_event_count: int = 0
    retry_cost_usd: float = 0.0


class AttributionReport(BaseModel):
    """Cost, latency, quality, and outcome attribution for a project, workflow, or task."""

    project_id: str | None = None
    workflow_id: str | None = None
    task_id: str | None = None
    total_events: int = 0
    total_actual_cost_usd: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    verified_outcomes: int = 0
    failed_outcomes: int = 0
    rework_count: int = 0
    rework_rate: float = 0.0
    rework_cost_usd: float = 0.0
    cost_per_verified_outcome_usd: float | None = None
    avg_accepted_quality: float | None = None
    latency_retries: LatencyRetryMetrics = Field(default_factory=LatencyRetryMetrics)
    estimate_comparison: EstimateComparison = Field(default_factory=EstimateComparison)
    by_category: list[CategoryBreakdown] = Field(default_factory=list)
    by_workflow: dict[str, float] = Field(default_factory=dict)
    by_provider: dict[str, float] = Field(default_factory=dict)


class CostQualityDashboard(BaseModel):
    """Full end-to-end cost/quality dashboard payload (zero fabricated data)."""

    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    fabricated_data: bool = False
    redaction_enforced: bool = True
    summary: AttributionReport
    projects: list[AttributionReport] = Field(default_factory=list)
    workflows: list[AttributionReport] = Field(default_factory=list)
    budget_statuses: list[dict[str, Any]] = Field(default_factory=list)
    reused_capabilities: dict[str, dict[str, str]] = Field(
        default_factory=lambda: dict(L3_VERIFIED_CAPABILITIES)
    )
