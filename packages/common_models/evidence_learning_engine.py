"""Data models for PR IA-19 — Evidence-Based Learning Engine.

Captures verified execution patterns, recurring failure categories,
traceable improvement suggestions (prompt, context, tool, routing),
controlled experiments, baseline comparisons, regression detection,
and rollback snapshots. Reuses L3-verified ENVIOR capabilities.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.agent_evaluation import (
    L3_VERIFIED_CAPABILITIES,
    EvaluationCategory,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ExecutionOutcome(StrEnum):
    """Verification outcome for an execution pattern."""

    VERIFIED_SUCCESS = "verified_success"
    DIAGNOSED_FAILURE = "diagnosed_failure"
    UNVERIFIED = "unverified"


class FailureCategory(StrEnum):
    """Canonical failure categories for recurring failure analysis."""

    PROMPT_AMBIGUITY = "prompt_ambiguity"
    CONTEXT_GAP = "context_gap"
    TOOL_MISUSE = "tool_misuse"
    ROUTING_MISMATCH = "routing_mismatch"
    SCHEMA_VIOLATION = "schema_violation"
    TIMEOUT = "timeout"
    OTHER = "other"


class ImprovementTarget(StrEnum):
    """Target surface for an evidence-based improvement suggestion."""

    PROMPT = "prompt"
    CONTEXT = "context"
    TOOL = "tool"
    ROUTING = "routing"


class ExperimentStatus(StrEnum):
    """Lifecycle states of a controlled learning experiment."""

    PROPOSED = "proposed"
    RUNNING = "running"
    EVALUATED = "evaluated"
    PROMOTED = "promoted"
    REJECTED = "rejected"
    ROLLED_BACK = "rolled_back"


class ExecutionPatternRecord(BaseModel):
    """A single recorded execution pattern with verification provenance."""

    pattern_id: str
    agent_id: str
    category: EvaluationCategory = EvaluationCategory.CODING
    outcome: ExecutionOutcome
    verified: bool = False
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    failure_category: FailureCategory | None = None
    root_cause: str = ""
    prompt_version: str = "v1"
    context_pack_id: str = ""
    tool_name: str = ""
    model_route: str = ""
    metrics: dict[str, float] = Field(default_factory=dict)
    trace_id: str = ""
    recorded_at: datetime = Field(default_factory=_utc_now)


class FailureCategorySummary(BaseModel):
    """Aggregated summary of a recurring failure category."""

    failure_category: FailureCategory
    occurrences: int = Field(ge=1)
    pattern_ids: list[str] = Field(default_factory=list)
    affected_agents: list[str] = Field(default_factory=list)
    recommended_target: ImprovementTarget


class ImprovementSuggestion(BaseModel):
    """Traceable improvement proposal derived from verified patterns."""

    suggestion_id: str
    target: ImprovementTarget
    title: str
    rationale: str
    proposed_change: dict[str, Any] = Field(default_factory=dict)
    source_pattern_ids: list[str] = Field(default_factory=list)
    failure_category: FailureCategory | None = None
    requires_evaluation: bool = True
    created_at: datetime = Field(default_factory=_utc_now)


class ExperimentMetrics(BaseModel):
    """Quantitative evaluation metrics for baseline or candidate runs."""

    pass_rate: float = Field(ge=0.0, le=1.0)
    avg_score: float = Field(ge=0.0, le=1.0)
    error_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    sample_size: int = Field(default=1, ge=1)


class RegressionReport(BaseModel):
    """Details of a detected regression relative to baseline metrics."""

    detected: bool = False
    reasons: list[str] = Field(default_factory=list)
    pass_rate_delta: float = 0.0
    score_delta: float = 0.0
    error_rate_delta: float = 0.0
    latency_delta_pct: float = 0.0


class AuditEntry(BaseModel):
    """Immutable audit log entry for learning engine traceability."""

    timestamp: datetime = Field(default_factory=_utc_now)
    action: str
    actor: str
    details: str = ""


class LearningExperiment(BaseModel):
    """Controlled experiment comparing candidate changes against a baseline."""

    experiment_id: str
    suggestion_id: str
    target: ImprovementTarget
    baseline_config: dict[str, Any] = Field(default_factory=dict)
    candidate_config: dict[str, Any] = Field(default_factory=dict)
    rollback_snapshot: dict[str, Any] = Field(default_factory=dict)
    baseline_metrics: ExperimentMetrics
    candidate_metrics: ExperimentMetrics | None = None
    status: ExperimentStatus = ExperimentStatus.RUNNING
    min_improvement: float = Field(default=0.02, ge=0.0, le=1.0)
    max_latency_regression_pct: float = Field(default=0.25, ge=0.0)
    regression_report: RegressionReport | None = None
    evaluated_by: str = ""
    audit_trail: list[AuditEntry] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)


class PromotionDecision(BaseModel):
    """Traceable outcome of a promotion or rollback action."""

    experiment_id: str
    target: ImprovementTarget
    status: ExperimentStatus
    promoted: bool
    rolled_back: bool = False
    reason: str
    pass_rate_delta: float = 0.0
    score_delta: float = 0.0
    decided_at: datetime = Field(default_factory=_utc_now)


__all__ = [
    "AuditEntry",
    "EvaluationCategory",
    "ExecutionOutcome",
    "ExecutionPatternRecord",
    "ExperimentMetrics",
    "ExperimentStatus",
    "FailureCategory",
    "FailureCategorySummary",
    "ImprovementSuggestion",
    "ImprovementTarget",
    "L3_VERIFIED_CAPABILITIES",
    "LearningExperiment",
    "PromotionDecision",
    "RegressionReport",
]
