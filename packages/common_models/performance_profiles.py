"""PR IA-18 — Data models for Model and Agent Performance Profiles.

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
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.common_models.task_model_routing import (
    L3_VERIFIED_CAPABILITIES,
    ExecutionTier,
    TaskCategory,
    TaskComplexity,
)

__all__ = [
    "L3_VERIFIED_CAPABILITIES",
    "ExecutionTier",
    "TaskCategory",
    "TaskComplexity",
    "SubjectType",
    "PerformanceStatus",
    "PerformanceThresholds",
    "TaskOutcomeRecord",
    "PerformanceMetricsSummary",
    "SlicePerformanceProfile",
    "PerformanceHistorySnapshot",
    "PerformanceProfile",
    "ComparisonEntry",
    "EquivalentTaskComparison",
    "RoutingRecommendation",
    "PoorPerformanceAlert",
]


class SubjectType(StrEnum):
    """Entity type being profiled."""

    MODEL = "model"
    AGENT = "agent"


class PerformanceStatus(StrEnum):
    """Health classification for a model or agent performance profile."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    POOR = "poor"
    INSUFFICIENT_DATA = "insufficient_data"


class PerformanceThresholds(BaseModel):
    """Thresholds for flagging degraded or poor performance."""

    min_samples_for_evaluation: int = Field(default=3, ge=1)
    poor_success_rate: float = Field(default=0.5, ge=0.0, le=1.0)
    degraded_success_rate: float = Field(default=0.75, ge=0.0, le=1.0)
    poor_quality_score: float = Field(default=0.5, ge=0.0, le=1.0)
    degraded_quality_score: float = Field(default=0.75, ge=0.0, le=1.0)
    poor_tool_accuracy: float = Field(default=0.6, ge=0.0, le=1.0)
    poor_reliability_rate: float = Field(default=0.7, ge=0.0, le=1.0)
    max_human_correction_rate: float = Field(default=0.4, ge=0.0, le=1.0)


class TaskOutcomeRecord(BaseModel):
    """Single observed execution outcome for a model or agent."""

    record_id: str = Field(default_factory=lambda: uuid4().hex)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    subject_type: SubjectType
    subject_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    task_category: TaskCategory
    task_difficulty: TaskComplexity
    execution_tier: ExecutionTier | None = None

    # Core measured dimensions (PR IA-18)
    task_success: bool
    quality_score: float = Field(ge=0.0, le=1.0)
    tool_calls_total: int = Field(default=0, ge=0)
    tool_calls_accurate: int = Field(default=0, ge=0)
    reliable: bool = True
    latency_ms: float = Field(ge=0.0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    cpu_seconds: float = Field(default=0.0, ge=0.0)
    peak_memory_mb: float = Field(default=0.0, ge=0.0)
    repair_attempted: bool = False
    repair_succeeded: bool = False
    human_corrected: bool = False
    cost_usd: float = Field(default=0.0, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def slice_key(self) -> str:
        return f"{self.task_category.value}:{self.task_difficulty.value}"


class PerformanceMetricsSummary(BaseModel):
    """Aggregated performance metrics across a set of task outcomes."""

    sample_count: int = Field(default=0, ge=0)
    verified_outcomes: int = Field(default=0, ge=0)
    task_success_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    avg_quality_score: float = Field(default=0.0, ge=0.0, le=1.0)
    tool_call_accuracy: float = Field(default=1.0, ge=0.0, le=1.0)
    reliability_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    avg_latency_ms: float = Field(default=0.0, ge=0.0)
    p95_latency_ms: float = Field(default=0.0, ge=0.0)
    avg_tokens: float = Field(default=0.0, ge=0.0)
    total_tokens: int = Field(default=0, ge=0)
    avg_cpu_seconds: float = Field(default=0.0, ge=0.0)
    avg_peak_memory_mb: float = Field(default=0.0, ge=0.0)
    repair_attempt_count: int = Field(default=0, ge=0)
    repair_success_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    human_correction_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    total_cost_usd: float = Field(default=0.0, ge=0.0)
    cost_per_verified_outcome: float | None = Field(default=None, ge=0.0)
    composite_score: float = Field(default=0.0, ge=0.0, le=1.0)


class SlicePerformanceProfile(BaseModel):
    """Performance metrics separated by task category and difficulty."""

    task_category: TaskCategory
    task_difficulty: TaskComplexity
    metrics: PerformanceMetricsSummary
    status: PerformanceStatus = PerformanceStatus.INSUFFICIENT_DATA
    degradation_reasons: list[str] = Field(default_factory=list)


class PerformanceHistorySnapshot(BaseModel):
    """Point-in-time historical snapshot of a subject's performance."""

    snapshot_id: str = Field(default_factory=lambda: uuid4().hex)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    trigger_record_id: str
    sample_count: int = Field(ge=0)
    metrics: PerformanceMetricsSummary
    status: PerformanceStatus


class PerformanceProfile(BaseModel):
    """Persisted performance profile for a model or agent."""

    subject_type: SubjectType
    subject_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    overall_metrics: PerformanceMetricsSummary = Field(default_factory=PerformanceMetricsSummary)
    overall_status: PerformanceStatus = PerformanceStatus.INSUFFICIENT_DATA
    degradation_reasons: list[str] = Field(default_factory=list)
    slices: dict[str, SlicePerformanceProfile] = Field(default_factory=dict)
    history: list[PerformanceHistorySnapshot] = Field(default_factory=list)


class ComparisonEntry(BaseModel):
    """Single subject's standing in an equivalent-task comparison."""

    subject_type: SubjectType
    subject_id: str
    status: PerformanceStatus
    metrics: PerformanceMetricsSummary
    degradation_reasons: list[str] = Field(default_factory=list)


class EquivalentTaskComparison(BaseModel):
    """Comparison of models or agents on equivalent (category, difficulty) tasks."""

    subject_type: SubjectType
    task_category: TaskCategory
    task_difficulty: TaskComplexity
    compared_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    entries: list[ComparisonEntry] = Field(default_factory=list)
    winner_subject_id: str | None = None
    excluded_subjects: dict[str, str] = Field(default_factory=dict)


class RoutingRecommendation(BaseModel):
    """Performance-informed routing recommendation for a task slice."""

    subject_type: SubjectType
    task_category: TaskCategory
    task_difficulty: TaskComplexity
    recommended_subject_id: str | None = None
    ranked_candidates: list[ComparisonEntry] = Field(default_factory=list)
    rationale: str = ""
    fallback_required: bool = False


class PoorPerformanceAlert(BaseModel):
    """Visibility record for a poorly performing or degraded model/agent."""

    subject_type: SubjectType
    subject_id: str
    scope: str
    status: PerformanceStatus
    reasons: list[str] = Field(default_factory=list)
    metrics: PerformanceMetricsSummary
