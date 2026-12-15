"""PR IA-10 — Data models for Task-Based Model Routing.

Reuses L3-verified ENVIOR capabilities:
- instructor-data-models / openai-swarm-data-models / qdrant-client-data-models
- instructor-api-subsystem / stripe-python-api-subsystem
- instructor-container-blueprint / resend-python-container-blueprint /
  unleash-client-python-container-blueprint
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.model_session_manager import MemoryPressureLevel

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime compatibility and tier-isolation contract",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Validated Pydantic v2 routing request, policy, and decision schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane routing and decision inspection contract",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Structured fallback and error-resilient dispatch metadata",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Typed routing decision handoff payloads for orchestrator and subagents",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Filterable candidate evaluation and routing telemetry schemas",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy-gated tier fallback and escalation toggles",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Budget, latency, and token-accounting routing constraints",
    },
}


class ExecutionTier(StrEnum):
    """Four-tier execution policy for Shared Intelligence Runtime."""

    TIER0_DETERMINISTIC = "tier0_deterministic"
    TIER1_SMALL_QWEN = "tier1_small_qwen"
    TIER2_STRONG_QWEN = "tier2_strong_qwen"
    TIER3_ESCALATION = "tier3_escalation"


class TaskComplexity(StrEnum):
    """Estimated cognitive/engineering complexity of a task."""

    TRIVIAL = "trivial"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class TaskCategory(StrEnum):
    """Canonical task categories for model routing."""

    DETERMINISTIC = "deterministic"
    CLASSIFICATION = "classification"
    EXTRACTION = "extraction"
    SUMMARIZATION = "summarization"
    TOOL_SELECTION = "tool_selection"
    CODE_GENERATION = "code_generation"
    DEBUGGING = "debugging"
    REPO_ANALYSIS = "repo_analysis"
    ARCHITECTURE = "architecture"
    PLANNING = "planning"
    SECURITY_REVIEW = "security_review"
    GENERAL = "general"


class ResourceAvailabilitySnapshot(BaseModel):
    """Point-in-time host resource snapshot used by the router."""

    available_ram_gb: float = Field(default=24.0, ge=0.0)
    memory_pressure: MemoryPressureLevel = MemoryPressureLevel.NORMAL
    loaded_models: list[str] = Field(default_factory=list)
    active_requests: int = Field(default=0, ge=0)
    max_concurrent_requests: int = Field(default=4, ge=1)
    gpu_available: bool = False


class FailureHistoryEntry(BaseModel):
    """Tracks recent failures for a model on a specific task category."""

    model_id: str = Field(min_length=1)
    task_category: TaskCategory
    consecutive_failures: int = Field(default=0, ge=0)
    total_failures: int = Field(default=0, ge=0)
    last_error: str | None = None
    last_failed_at: datetime | None = None


class EscalationRule(BaseModel):
    """Controls when tasks may escalate to Tier 3 approved remote models."""

    enabled: bool = True
    escalate_on_consecutive_failures: int = Field(default=2, ge=1)
    escalate_on_no_local_candidate: bool = True
    allowed_categories: list[TaskCategory] | None = None


class FallbackRule(BaseModel):
    """Defines ordered fallback tiers when the target tier has no eligible model."""

    tier2_fallback_order: list[ExecutionTier] = Field(
        default_factory=lambda: [
            ExecutionTier.TIER1_SMALL_QWEN,
            ExecutionTier.TIER3_ESCALATION,
        ]
    )
    tier1_fallback_order: list[ExecutionTier] = Field(
        default_factory=lambda: [
            ExecutionTier.TIER2_STRONG_QWEN,
            ExecutionTier.TIER3_ESCALATION,
        ]
    )


class RoutingPolicy(BaseModel):
    """Configurable policy governing task-based model routing."""

    max_consecutive_failures: int = Field(default=3, ge=1)
    min_benchmark_success_rate: float = Field(default=0.5, ge=0.0, le=1.0)
    ram_headroom_gb: float = Field(default=2.0, ge=0.0)
    prefer_loaded_model_bonus: float = Field(default=0.15, ge=0.0, le=1.0)
    large_context_tier2_threshold: int = Field(default=16384, gt=0)
    fallback_rule: FallbackRule = Field(default_factory=FallbackRule)
    escalation_rule: EscalationRule = Field(default_factory=EscalationRule)


class TaskRoutingRequest(BaseModel):
    """Input describing a task to be routed to an execution tier and model."""

    task_id: str = Field(min_length=1)
    task_category: TaskCategory = TaskCategory.GENERAL
    complexity: TaskComplexity = TaskComplexity.MEDIUM
    required_capabilities: list[str] = Field(default_factory=list)
    context_tokens: int = Field(default=2048, ge=1)
    latency_budget_ms: float | None = Field(default=None, gt=0.0)
    token_budget: int | None = Field(default=None, gt=0)
    allow_escalation: bool = True
    preferred_tier: ExecutionTier | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class CandidateEvaluation(BaseModel):
    """Audit record of how a candidate model was scored or rejected."""

    model_id: str = Field(min_length=1)
    tier: ExecutionTier
    eligible: bool
    score: float = 0.0
    rejection_reasons: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class RoutingDecision(BaseModel):
    """Recorded, auditable routing decision produced by TaskBasedModelRouter."""

    decision_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    task_category: TaskCategory
    target_tier: ExecutionTier
    selected_tier: ExecutionTier
    selected_model_id: str | None = None
    provider: str = Field(default="none")
    fallback_used: bool = False
    escalated: bool = False
    reason: str = Field(min_length=1)
    reasons: list[str] = Field(default_factory=list)
    candidate_evaluations: list[CandidateEvaluation] = Field(default_factory=list)
    estimated_latency_ms: float | None = None
    estimated_ram_gb: float | None = None
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
