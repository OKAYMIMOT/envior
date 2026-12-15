"""P7-02 — Adaptive model router Pydantic data models.

Reuses ENVIOR L3-verified data-model patterns (instructor-data-models,
openai-swarm-data-models, qdrant-client-data-models) and strict model policy.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured-output Pydantic validation schemas and typed routing contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane routing and benchmark API surface",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized execution contract compatibility for model workers",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent handoff and escalation state payload structures",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Indexed retrieval tier metadata and cache key payload patterns",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy-driven feature/routing threshold toggling semantics",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Budget metering, spend caps, and cost accounting patterns",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Retry, timeout, and structured failure notification patterns",
    },
}


class RiskLevel(StrEnum):
    """Task risk level governing quality thresholds and escalation behavior."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class CachePolicy(BaseModel):
    """Caching rules for adaptive routing execution."""

    enabled: bool = True
    ttl_seconds: float = Field(default=300.0, ge=0.0)
    max_entries: int = Field(default=256, ge=1)
    bypass_on_high_risk: bool = True
    include_schema_in_key: bool = True


class TimeoutPolicy(BaseModel):
    """Timeout and retry policy for model provider execution."""

    timeout_ms: float = Field(default=5000.0, gt=0.0)
    max_retries: int = Field(default=1, ge=0, le=5)
    escalate_on_timeout: bool = True


class StructuredOutputSpec(BaseModel):
    """Contract for validating structured JSON responses from routed models."""

    schema_name: str = Field(min_length=1)
    required_fields: list[str] = Field(default_factory=list)
    field_types: dict[str, str] = Field(default_factory=dict)
    strict: bool = True


class UserBudgetConstraint(BaseModel):
    """Per-user / per-project / per-task budget constraints."""

    user_id: str = Field(default="default-user", min_length=1)
    project_id: str = Field(default="default-project", min_length=1)
    task_id: str = Field(default="default-task", min_length=1)
    max_cost_usd: float | None = Field(default=None, ge=0.0)
    max_tokens: int | None = Field(default=None, ge=1)
    max_requests: int | None = Field(default=None, ge=1)
    prefer_local_when_constrained: bool = True


class ModelCapabilityProfile(BaseModel):
    """Capability, quality, cost, and latency profile for a routing candidate."""

    model_id: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    tier: str = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    quality_by_capability: dict[str, float] = Field(default_factory=dict)
    base_quality_score: float = Field(default=0.80, ge=0.0, le=1.0)
    avg_latency_ms: float = Field(default=250.0, ge=0.0)
    p95_latency_ms: float = Field(default=500.0, ge=0.0)
    input_cost_per_1k_usd: float = Field(default=0.0, ge=0.0)
    output_cost_per_1k_usd: float = Field(default=0.0, ge=0.0)
    context_limit: int = Field(default=32_768, gt=0)
    supports_structured_output: bool = True
    is_local: bool = False
    available: bool = True


class CostLatencyEstimate(BaseModel):
    """Estimated cost and latency for running a task on a specific candidate."""

    model_id: str
    estimated_input_tokens: int = Field(ge=0)
    estimated_output_tokens: int = Field(ge=0)
    estimated_cost_usd: float = Field(ge=0.0)
    estimated_latency_ms: float = Field(ge=0.0)
    quality_score: float = Field(ge=0.0, le=1.0)


class CandidateEvaluation(BaseModel):
    """Explainable evaluation record for a single candidate model."""

    model_id: str
    provider: str
    tier: str
    eligible: bool
    quality_score: float = Field(ge=0.0, le=1.0)
    estimated_cost_usd: float = Field(ge=0.0)
    estimated_latency_ms: float = Field(ge=0.0)
    rejection_reasons: list[str] = Field(default_factory=list)


class AdaptiveRoutingRequest(BaseModel):
    """Input request for adaptive model routing."""

    task_type: str = Field(min_length=1)
    prompt: str = Field(default="")
    task_id: str | None = None
    required_capabilities: list[str] = Field(default_factory=list)
    risk_level: RiskLevel | None = None
    min_quality_override: float | None = Field(default=None, ge=0.0, le=1.0)
    max_latency_ms: float | None = Field(default=None, gt=0.0)
    estimated_input_tokens: int | None = Field(default=None, ge=0)
    estimated_output_tokens: int = Field(default=512, ge=1)
    has_images: bool = False
    reliability_critical: bool = False
    require_local: bool = False
    allow_remote: bool = True
    verification_required: bool = True
    structured_output: StructuredOutputSpec | None = None
    cache_policy: CachePolicy = Field(default_factory=CachePolicy)
    timeout_policy: TimeoutPolicy = Field(default_factory=TimeoutPolicy)
    budget: UserBudgetConstraint = Field(default_factory=UserBudgetConstraint)


class AdaptiveRoutingDecision(BaseModel):
    """Logged, explainable routing decision produced by AdaptiveModelRouter."""

    decision_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    task_type: str
    primary_capability: str
    required_capabilities: list[str]
    risk_level: RiskLevel
    quality_threshold: float = Field(ge=0.0, le=1.0)
    selected_model: str
    selected_provider: str
    selected_tier: str
    estimated_cost_usd: float = Field(ge=0.0)
    estimated_latency_ms: float = Field(ge=0.0)
    selected_quality_score: float = Field(ge=0.0, le=1.0)
    fallback_chain: list[str] = Field(default_factory=list)
    escalated: bool = False
    escalation_reason: str | None = None
    verification_required: bool = True
    verification_bypassed: bool = False
    cache_eligible: bool = True
    prompt_redacted: bool = False
    candidates_evaluated: list[CandidateEvaluation] = Field(default_factory=list)
    explanation: str
    l3_reused_capabilities: list[str] = Field(
        default_factory=lambda: sorted(L3_VERIFIED_CAPABILITIES.keys())
    )


class ExecutionAttempt(BaseModel):
    """Record of a single model execution attempt including fallback/validation status."""

    model_id: str
    provider: str
    status: str
    latency_ms: float = Field(ge=0.0)
    cost_usd: float = Field(ge=0.0)
    structured_valid: bool | None = None
    verification_passed: bool | None = None
    error: str | None = None


class AdaptiveExecutionResult(BaseModel):
    """End-to-end result of executing a routed task with fallback, validation, and verification."""

    decision: AdaptiveRoutingDecision
    status: str
    final_model: str
    final_provider: str
    output: Any = None
    parsed_output: dict[str, Any] | None = None
    cached: bool = False
    escalated_at_runtime: bool = False
    attempts: list[ExecutionAttempt] = Field(default_factory=list)
    actual_cost_usd: float = Field(ge=0.0)
    actual_latency_ms: float = Field(ge=0.0)
    verification_required: bool = True
    verification_executed: bool = False
    verification_passed: bool | None = None
    verification_bypassed: bool = False
    telemetry_event_id: str | None = None


class ABBenchmarkCase(BaseModel):
    """Single task case in an A/B routing benchmark."""

    case_id: str
    task_type: str
    prompt: str
    risk_level: RiskLevel | None = None
    estimated_input_tokens: int = 800
    estimated_output_tokens: int = 400
    required_capabilities: list[str] = Field(default_factory=list)
    verification_required: bool = True


class ABBenchmarkRequest(BaseModel):
    """Optional parameters for running the A/B routing benchmark."""

    baseline_model: str = "gemini-neon-low"
    max_allowed_quality_regression: float = Field(default=0.08, ge=0.0, le=1.0)
    cases: list[ABBenchmarkCase] | None = None


class ABBenchmarkResult(BaseModel):
    """A/B benchmark comparing baseline static routing vs adaptive routing."""

    total_cases: int
    baseline_model: str
    baseline_total_cost_usd: float
    adaptive_total_cost_usd: float
    cost_reduction_pct: float
    baseline_avg_latency_ms: float
    adaptive_avg_latency_ms: float
    latency_reduction_pct: float
    baseline_avg_quality: float
    adaptive_avg_quality: float
    quality_delta: float
    max_allowed_quality_regression: float
    verification_coverage_pct: float
    model_distribution: dict[str, int]
    passed: bool
    summary: str
