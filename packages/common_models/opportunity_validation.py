"""Canonical Pydantic data models for P5-04 Opportunity Validation & Outcome Tracking.

Reuses existing ENVIOR Discovery contracts (`packages/discovery_contracts/models.py`)
including `VersionedResearchModel`, `SCHEMA_VERSION`, and `OutcomeStatus`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.discovery_contracts.models import (
    SCHEMA_VERSION,
    OutcomeStatus,
    VersionedResearchModel,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class EvidenceType(StrEnum):
    """Distinct evidence types separating desk research from real-world validation."""

    DESK_RESEARCH = "desk_research"
    MARKET_SIGNAL = "market_signal"
    COMPETITOR_ANALYSIS = "competitor_analysis"
    USER_INTERVIEW = "user_interview"
    EXPERIMENT = "experiment"
    OUTCOME = "outcome"
    TECHNICAL_PROTOTYPE = "technical_prototype"


DESK_ONLY_EVIDENCE_TYPES: frozenset[EvidenceType] = frozenset(
    {
        EvidenceType.DESK_RESEARCH,
        EvidenceType.MARKET_SIGNAL,
        EvidenceType.COMPETITOR_ANALYSIS,
    }
)

REAL_WORLD_EVIDENCE_TYPES: frozenset[EvidenceType] = frozenset(
    {
        EvidenceType.USER_INTERVIEW,
        EvidenceType.EXPERIMENT,
        EvidenceType.OUTCOME,
        EvidenceType.TECHNICAL_PROTOTYPE,
    }
)


class EvidencePolarity(StrEnum):
    """Direction of evidence relative to the hypothesis."""

    SUPPORTING = "supporting"
    CONTRADICTING = "contradicting"
    NEUTRAL = "neutral"


class FindingStatus(StrEnum):
    """Lifecycle status of an opportunity/problem hypothesis and finding."""

    HYPOTHESIS = "hypothesis"
    DESK_VALIDATED = "desk_validated"
    IN_EXPERIMENT = "in_experiment"
    VERIFIED_FINDING = "verified_finding"
    FALSIFIED = "falsified"
    REVISED = "revised"
    ARCHIVED = "archived"


class ExperimentStatus(StrEnum):
    """Lifecycle status of an opportunity validation experiment plan."""

    PLANNED = "planned"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class UserProblemEvidence(VersionedResearchModel):
    """Typed user/problem evidence record with provenance and reliability."""

    evidence_id: str = Field(default_factory=lambda: _new_id("ev"))
    evidence_type: EvidenceType
    summary: str = Field(min_length=5, max_length=2000)
    source_ref: str = Field(min_length=2, max_length=1000)
    polarity: EvidencePolarity = EvidencePolarity.SUPPORTING
    reliability: float = Field(default=0.7, ge=0.0, le=1.0)
    sample_size: int = Field(default=1, ge=0)
    participant_segment: str = Field(default="general", min_length=1)
    limitations: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=_utcnow)
    metadata: dict[str, Any] = Field(default_factory=dict)
    schema_version: str = SCHEMA_VERSION

    @field_validator("recorded_at")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class FeasibilityAssessment(BaseModel):
    """Market and technical feasibility evaluation for an opportunity."""

    market_feasibility: float = Field(ge=0.0, le=1.0)
    technical_feasibility: float = Field(ge=0.0, le=1.0)
    estimated_build_cost_usd: float = Field(default=0.0, ge=0.0)
    estimated_annual_benefit_usd: float = Field(default=0.0, ge=0.0)
    time_to_first_value_days: int = Field(default=30, ge=1)
    key_risks: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    assessed_at: datetime = Field(default_factory=_utcnow)

    @property
    def roi_ratio(self) -> float:
        if self.estimated_build_cost_usd <= 0:
            return round(self.estimated_annual_benefit_usd, 2)
        return round(self.estimated_annual_benefit_usd / self.estimated_build_cost_usd, 2)


class CompetingSolution(BaseModel):
    """Structured record of an existing competing or substitute solution."""

    solution_id: str = Field(default_factory=lambda: _new_id("comp"))
    name: str = Field(min_length=2, max_length=200)
    category: str = Field(default="direct_competitor", min_length=2)
    coverage_score: float = Field(ge=0.0, le=1.0)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    pricing_model: str = Field(default="unknown")
    source_url: str | None = None


class ExperimentPlan(VersionedResearchModel):
    """Structured real-world validation experiment plan for a hypothesis."""

    experiment_id: str = Field(default_factory=lambda: _new_id("exp"))
    hypothesis_id: str = Field(min_length=1)
    title: str = Field(min_length=3, max_length=300)
    objective: str = Field(min_length=5, max_length=1000)
    method: str = Field(min_length=2, max_length=120)
    baseline_metric: str = Field(min_length=3, max_length=300)
    target_metric: str = Field(min_length=3, max_length=300)
    success_criteria: list[str] = Field(min_length=1)
    sample_size_target: int = Field(default=10, ge=1)
    duration_days: int = Field(default=14, ge=1)
    status: ExperimentStatus = ExperimentStatus.PLANNED
    created_at: datetime = Field(default_factory=_utcnow)
    schema_version: str = SCHEMA_VERSION


class OutcomeRecord(VersionedResearchModel):
    """Captured real-world outcome linked to a hypothesis and optional experiment."""

    outcome_id: str = Field(default_factory=lambda: _new_id("out"))
    hypothesis_id: str = Field(min_length=1)
    experiment_id: str | None = None
    evidence_type: EvidenceType = EvidenceType.OUTCOME
    status: OutcomeStatus = OutcomeStatus.PENDING
    summary: str = Field(min_length=5, max_length=2000)
    observed_metrics: dict[str, float] = Field(default_factory=dict)
    expected_metrics: dict[str, float] = Field(default_factory=dict)
    decision_taken: str = Field(default="pending", min_length=2)
    lessons_learned: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=_utcnow)
    schema_version: str = SCHEMA_VERSION

    @field_validator("evidence_type")
    @classmethod
    def _enforce_outcome_evidence_type(cls, value: EvidenceType) -> EvidenceType:
        if value != EvidenceType.OUTCOME:
            raise ValueError("OutcomeRecord.evidence_type must be 'outcome'.")
        return value


class ConfidenceUpdate(BaseModel):
    """Append-only record of a confidence calibration event."""

    model_config = ConfigDict(frozen=True)

    update_id: str = Field(default_factory=lambda: _new_id("conf"))
    previous_confidence: float = Field(ge=0.0, le=1.0)
    new_confidence: float = Field(ge=0.0, le=1.0)
    delta: float
    reason: str = Field(min_length=3)
    trigger_evidence_id: str | None = None
    trigger_evidence_type: EvidenceType | None = None
    recorded_at: datetime = Field(default_factory=_utcnow)


class FindingRevision(BaseModel):
    """Immutable append-only revision entry preserving full finding history."""

    model_config = ConfigDict(frozen=True)

    revision_number: int = Field(ge=1)
    previous_status: FindingStatus
    new_status: FindingStatus
    previous_problem_statement: str
    new_problem_statement: str
    previous_opportunity_statement: str
    new_opportunity_statement: str
    previous_confidence: float = Field(ge=0.0, le=1.0)
    new_confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=3)
    revised_by: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    revised_at: datetime = Field(default_factory=_utcnow)


class OpportunityHypothesisRecord(VersionedResearchModel):
    """Canonical P5-04 record connecting research hypotheses to validation & outcomes."""

    hypothesis_id: str = Field(default_factory=lambda: _new_id("hyp"))
    title: str = Field(min_length=3, max_length=300)
    problem_statement: str = Field(min_length=10, max_length=2000)
    opportunity_statement: str = Field(min_length=10, max_length=2000)
    affected_stakeholders: list[str] = Field(min_length=1)
    requires_real_world_validation: bool = True
    status: FindingStatus = FindingStatus.HYPOTHESIS
    confidence: float = Field(default=0.35, ge=0.0, le=1.0)
    version: int = Field(default=1, ge=1)
    evidence: list[UserProblemEvidence] = Field(default_factory=list)
    feasibility: FeasibilityAssessment | None = None
    competing_solutions: list[CompetingSolution] = Field(default_factory=list)
    experiment_plans: list[ExperimentPlan] = Field(default_factory=list)
    outcomes: list[OutcomeRecord] = Field(default_factory=list)
    confidence_history: list[ConfidenceUpdate] = Field(default_factory=list)
    revision_history: list[FindingRevision] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    schema_version: str = SCHEMA_VERSION


class VerificationGateResult(BaseModel):
    """Structured result of evaluating whether a hypothesis can become a verified finding."""

    hypothesis_id: str
    allowed: bool
    current_status: FindingStatus
    requested_status: FindingStatus = FindingStatus.VERIFIED_FINDING
    blocking_reasons: list[str] = Field(default_factory=list)
    evidence_type_counts: dict[str, int] = Field(default_factory=dict)
    real_world_evidence_count: int = 0
    desk_research_evidence_count: int = 0
    confidence: float = Field(ge=0.0, le=1.0)
    evaluated_at: datetime = Field(default_factory=_utcnow)
