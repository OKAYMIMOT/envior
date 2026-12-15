"""Data contracts for LM-12 — Evidence-Based Routing and Learning.

Defines versioned routing/profile policies, task evaluation telemetry,
performance comparisons, recommendations, canary experiments, regression reports,
and rollback records. Automatic model fine-tuning is explicitly disallowed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def _utc_now() -> datetime:
    return datetime.now(UTC)


class RoutingChangeType(StrEnum):
    """Supported evidence-based improvement types (no auto fine-tuning)."""

    PROFILE_REASSIGNMENT = "profile_reassignment"
    ROUTING_WEIGHT_ADJUSTMENT = "routing_weight_adjustment"
    CONTEXT_POLICY_UPDATE = "context_policy_update"
    PROMPT_CONTRACT_UPDATE = "prompt_contract_update"
    AUTO_FINE_TUNE = "auto_fine_tune"  # Explicitly blocked in LM-12


class ExperimentStage(StrEnum):
    """Lifecycle stages for a versioned routing/profile learning experiment."""

    PROPOSED = "proposed"
    CANARY_RUNNING = "canary_running"
    CANARY_PASSED = "canary_passed"
    CANARY_FAILED = "canary_failed"
    PROMOTED = "promoted"
    ROLLED_BACK = "rolled_back"
    REJECTED = "rejected"


class TaskEvaluationRecord(BaseModel):
    """Per-task evidence record for routing and specialist learning."""

    record_id: str = Field(default_factory=lambda: f"ev-{uuid4().hex[:12]}")
    task_id: str
    task_category: str
    profile_id: str
    model_id: str
    routing_reason: str = ""
    profile_version: str = "1.0.0"
    context_package_ref: str | None = None
    runtime_config: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[str] = Field(default_factory=list)
    output_ref: str | None = None
    tests_passed: bool = False
    independent_eval_score: float = Field(ge=0.0, le=1.0)
    independent_evaluator_id: str | None = None
    latency_ms: float = Field(default=0.0, ge=0.0)
    memory_mb: float = Field(default=0.0, ge=0.0)
    failure_category: str | None = None
    final_outcome: str = "completed"
    recorded_at: datetime = Field(default_factory=_utc_now)


class ModelProfilePerformance(BaseModel):
    """Aggregated performance summary for a (profile_id, model_id, task_category) tuple."""

    profile_id: str
    model_id: str
    task_category: str
    sample_count: int
    avg_eval_score: float
    test_pass_rate: float
    avg_latency_ms: float
    avg_memory_mb: float
    failure_rate: float
    underperforming: bool = False
    qualified_for_promotion: bool = False
    failure_categories: dict[str, int] = Field(default_factory=dict)


class RoutingRecommendation(BaseModel):
    """Evidence-backed recommendation for routing or profile improvement."""

    recommendation_id: str = Field(default_factory=lambda: f"rec-{uuid4().hex[:10]}")
    change_type: RoutingChangeType
    profile_id: str
    task_category: str
    current_model_id: str
    recommended_model_id: str | None = None
    rationale: str
    expected_score_delta: float = 0.0
    supporting_record_ids: list[str] = Field(default_factory=list)
    proposed_patch: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utc_now)


class RoutingPolicyVersion(BaseModel):
    """Immutable, versioned routing and specialist profile configuration."""

    version: int = Field(ge=1)
    policy_id: str = Field(default_factory=lambda: f"pol-{uuid4().hex[:10]}")
    profile_primary_models: dict[str, str] = Field(default_factory=dict)
    routing_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "quality": 0.50,
            "latency": 0.25,
            "memory": 0.15,
            "reliability": 0.10,
        }
    )
    context_policies: dict[str, dict[str, Any]] = Field(default_factory=dict)
    prompt_contracts: dict[str, str] = Field(default_factory=dict)
    parent_version: int | None = None
    source_experiment_id: str | None = None
    created_at: datetime = Field(default_factory=_utc_now)
    notes: str = ""


class BenchmarkSnapshot(BaseModel):
    """Measured benchmark metrics for baseline or canary evaluation."""

    sample_count: int = Field(ge=0)
    avg_eval_score: float = Field(ge=0.0, le=1.0)
    test_pass_rate: float = Field(ge=0.0, le=1.0)
    avg_latency_ms: float = Field(default=0.0, ge=0.0)
    failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    independent_verified: bool = True


class CanaryEvaluationResult(BaseModel):
    """Comparison of a canary candidate against the retained baseline."""

    baseline: BenchmarkSnapshot
    canary: BenchmarkSnapshot
    score_delta: float
    pass_rate_delta: float
    latency_delta_ms: float
    failure_rate_delta: float
    regression_detected: bool
    regression_reasons: list[str] = Field(default_factory=list)
    passed: bool
    evaluated_at: datetime = Field(default_factory=_utc_now)


class RoutingLearningExperiment(BaseModel):
    """Versioned learning experiment with baseline retention, canary, and rollback."""

    experiment_id: str = Field(default_factory=lambda: f"exp-{uuid4().hex[:10]}")
    change_type: RoutingChangeType
    profile_id: str
    task_category: str
    description: str
    baseline_version: int
    baseline_policy: RoutingPolicyVersion
    candidate_patch: dict[str, Any] = Field(default_factory=dict)
    canary_traffic_fraction: float = Field(default=0.10, gt=0.0, le=0.50)
    stage: ExperimentStage = ExperimentStage.PROPOSED
    canary_result: CanaryEvaluationResult | None = None
    promoted_version: int | None = None
    rolled_back_to_version: int | None = None
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)
    audit_trail: list[str] = Field(default_factory=list)
