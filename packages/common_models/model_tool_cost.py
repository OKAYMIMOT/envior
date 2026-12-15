"""UI-21 — Model, Tool, and Cost Inspection data models (Spec Section 9.4).

Typed Pydantic v2 contracts for Observatory's Model/Tool/Cost Inspection surface:
- Available model/provider and capability metadata (policy-validated)
- Routing policies, reason categories, and server-enforced model selection controls
- Measured latency, token use, cost, cache use, failures, fallbacks, and retries
- Budget limits, utilization, and threshold alerts
- Secret redaction status and caller permission status (zero secret exposure)
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 contracts for model/tool routing, cost, and budget inspection.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Authoritative FastAPI Control Plane API routes for inspection and policy controls.",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated worker execution & sandbox compute metadata attribution.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "USD cost accounting, token pricing estimates, and budget threshold tracking.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent-to-model and tool invocation routing attribution records.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Indexed retrieval / vector-search zero-inference tier telemetry metadata.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy-gated model selection and budget overrun enforcement controls.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Budget threshold alert escalation payload alignment.",
    },
}


class RoutingReasonCategory(StrEnum):
    """Canonical reason categories explaining why a model or tool was selected."""

    PLANNING = "planning"
    CODING_REPAIR = "coding_repair"
    LOCAL_INTELLIGENCE = "local_intelligence"
    INDEXED_RETRIEVAL = "indexed_retrieval"
    DETERMINISTIC_TOOL = "deterministic_tool"
    FALLBACK_RECOVERY = "fallback_recovery"
    POLICY_OVERRIDE = "policy_override"


class AlertSeverity(StrEnum):
    """Severity level for budget and reliability threshold alerts."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class ModelMetadataView(BaseModel):
    """Registered provider/model capability, pricing, and policy-compliance metadata."""

    provider: str
    model_id: str
    capabilities: list[str] = Field(default_factory=list)
    context_limit: int = Field(gt=0)
    input_cost_per_1k_usd: float = Field(default=0.0, ge=0.0)
    output_cost_per_1k_usd: float = Field(default=0.0, ge=0.0)
    currency: str = "USD"
    available: bool = True
    is_local: bool = False
    policy_allowed: bool = True
    policy_note: str = "Approved by ENVIOR model policy"


class RoutingInvocationRecord(BaseModel):
    """Single measured model or tool invocation record (redacted, zero secrets)."""

    invocation_id: str = Field(min_length=1, max_length=128)
    project_id: str = Field(default="default", min_length=1, max_length=128)
    workflow_id: str = Field(default="default", min_length=1, max_length=128)
    task_id: str = Field(default="default", min_length=1, max_length=128)
    provider: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    tool_name: str | None = Field(default=None, max_length=128)
    routing_tier: str = Field(default="advanced_reasoning", max_length=64)
    routing_policy: str = Field(default="envior_policy_v1", max_length=128)
    reason_category: RoutingReasonCategory = RoutingReasonCategory.CODING_REPAIR
    reason_summary: str = Field(default="", max_length=512)
    latency_ms: float = Field(default=0.0, ge=0.0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    cache_hit: bool = False
    failed: bool = False
    error_summary: str | None = Field(default=None, max_length=512)
    retries: int = Field(default=0, ge=0)
    fallback_from_model: str | None = Field(default=None, max_length=128)
    fallback_reason: str | None = Field(default=None, max_length=512)
    redaction_applied: bool = False
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModelUsageAggregate(BaseModel):
    """Aggregated measured telemetry for a single provider/model."""

    provider: str
    model_id: str
    invocations: int = 0
    failures: int = 0
    failure_rate: float = 0.0
    retries: int = 0
    fallbacks_to_model: int = 0
    cache_hits: int = 0
    cache_hit_rate: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    avg_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    measured: bool = False


class ToolUsageAggregate(BaseModel):
    """Aggregated measured telemetry for a single tool."""

    tool_name: str
    invocations: int = 0
    failures: int = 0
    retries: int = 0
    cache_hits: int = 0
    avg_latency_ms: float = 0.0
    total_cost_usd: float = 0.0
    models_used: list[str] = Field(default_factory=list)


class FallbackEventView(BaseModel):
    """Recorded fallback transition from a primary model to a recovery model."""

    invocation_id: str
    project_id: str
    from_model: str
    to_model: str
    reason: str
    retries: int = 0
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class BudgetAlertView(BaseModel):
    """Budget limit status and threshold alert for a scope."""

    scope: str
    scope_id: str
    limit_usd: float | None = None
    spent_usd: float = 0.0
    utilization_pct: float = 0.0
    warning_threshold_pct: float = 80.0
    overrun_action: str = "warn"
    severity: AlertSeverity = AlertSeverity.INFO
    alert_active: bool = False
    message: str = ""


class SecretRedactionStatus(BaseModel):
    """Proof of active secret redaction without exposing any credential values."""

    redaction_active: bool = True
    secrets_exposed: bool = False
    redacted_events_count: int = 0
    protected_patterns: list[str] = Field(
        default_factory=lambda: [
            "openai_api_key (sk-*)",
            "github_token (ghp_*)",
            "aws_access_key (AKIA*)",
            "bearer_token",
            "inline_credentials (password/secret/api_key/token)",
            "private_key_blocks",
        ]
    )
    provider_credential_status: dict[str, str] = Field(default_factory=dict)


class PermissionStatusView(BaseModel):
    """Caller's RBAC permissions governing inspection and model-selection controls."""

    role: str
    can_inspect: bool = True
    can_select_model: bool = False
    can_update_budgets: bool = False
    enforced_by: str = "server_side_rbac_and_model_policy"
    allowed_remote_models: list[str] = Field(default_factory=list)
    local_models_allowed: bool = True


class ModelSelectionOverride(BaseModel):
    """Policy-validated model selection binding for a project/task category."""

    project_id: str = Field(min_length=1, max_length=128)
    reason_category: RoutingReasonCategory
    provider: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    updated_by: str = Field(default="operator", min_length=1, max_length=128)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModelToolCostSummary(BaseModel):
    """Top-level KPI summary for UI-21 Model/Tool/Cost Inspection."""

    registered_models: int = 0
    available_models: int = 0
    total_invocations: int = 0
    total_failures: int = 0
    total_retries: int = 0
    total_fallbacks: int = 0
    total_cache_hits: int = 0
    cache_hit_rate: float = 0.0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    avg_latency_ms: float = 0.0
    active_budget_alerts: int = 0
    redacted_events: int = 0


class ModelToolCostInspectionState(BaseModel):
    """Complete UI-21 Model/Tool/Cost Inspection workspace payload."""

    project_id: str | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    fabricated_telemetry: bool = False
    summary: ModelToolCostSummary = Field(default_factory=ModelToolCostSummary)
    models: list[ModelMetadataView] = Field(default_factory=list)
    model_usage: list[ModelUsageAggregate] = Field(default_factory=list)
    tool_usage: list[ToolUsageAggregate] = Field(default_factory=list)
    recent_invocations: list[RoutingInvocationRecord] = Field(default_factory=list)
    fallbacks: list[FallbackEventView] = Field(default_factory=list)
    budget_alerts: list[BudgetAlertView] = Field(default_factory=list)
    active_selections: list[ModelSelectionOverride] = Field(default_factory=list)
    redaction_status: SecretRedactionStatus = Field(default_factory=SecretRedactionStatus)
    permission_status: PermissionStatusView = Field(
        default_factory=lambda: PermissionStatusView(role="read_only_viewer")
    )
    l3_capabilities: dict[str, dict[str, str]] = Field(
        default_factory=lambda: dict(L3_VERIFIED_CAPABILITIES)
    )
