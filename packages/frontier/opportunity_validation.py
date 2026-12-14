"""Real-World Problem and Opportunity Validation Gate (PR 5).

Evaluates candidate opportunities using multi-source triangulation, reliability
and freshness scoring, prevalence, stakeholder impact, competitor/existing-solution
saturation, root-cause clarity, feasibility, economic ROI, counterevidence, and
duplicate detection. Explicitly rejects weak, already-solved, uneconomic, or
unsupported opportunities before they reach ENVIOR.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ValidationDecision(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class RejectionReason(StrEnum):
    INSUFFICIENT_SOURCES = "insufficient_independent_sources"
    LOW_RELIABILITY_OR_STALE = "low_source_reliability_or_stale"
    ALREADY_SOLVED = "already_adequately_solved"
    UNECONOMIC = "uneconomic_roi"
    LOW_FEASIBILITY = "low_technical_feasibility"
    DUPLICATE_OPPORTUNITY = "duplicate_opportunity"
    UNRESOLVED_COUNTEREVIDENCE = "strong_counterevidence"


class EvidenceSourceInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_id: str
    origin: str
    reliability: float = Field(ge=0.0, le=1.0)
    freshness_days: int = Field(ge=0)


class OpportunityCandidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    opportunity_id: str
    title: str
    problem_statement: str = Field(min_length=15)
    root_cause: str = Field(min_length=10)
    affected_stakeholders: list[str] = Field(min_length=1)
    sources: list[EvidenceSourceInput]
    recurrence_score: float = Field(ge=0.0, le=1.0)
    existing_solution_coverage: float = Field(ge=0.0, le=1.0)  # 1.0 = completely solved
    technical_feasibility: float = Field(ge=0.0, le=1.0)
    estimated_build_cost_usd: float = Field(ge=0.0)
    estimated_annual_benefit_usd: float = Field(ge=0.0)
    estimated_time_saved_hours_per_month: float = Field(ge=0.0)
    counterevidence: list[str] = Field(default_factory=list)
    uncertainty_notes: list[str] = Field(min_length=1)


class OpportunityValidationReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    opportunity_id: str
    title: str
    decision: ValidationDecision
    rank_score: float = Field(ge=0.0, le=1.0)
    independent_source_count: int
    mean_reliability: float
    mean_freshness_score: float
    roi_ratio: float
    rejection_reasons: list[RejectionReason] = Field(default_factory=list)
    explanation: str
    uncertainty_notes: list[str]


class OpportunityValidator:
    """Validates, ranks, deduplicates, and filters candidate opportunities."""

    def __init__(
        self,
        *,
        min_independent_sources: int = 2,
        min_reliability: float = 0.65,
        max_existing_coverage: float = 0.80,
        min_feasibility: float = 0.50,
        min_roi_ratio: float = 1.5,
    ) -> None:
        self.min_independent_sources = min_independent_sources
        self.min_reliability = min_reliability
        self.max_existing_coverage = max_existing_coverage
        self.min_feasibility = min_feasibility
        self.min_roi_ratio = min_roi_ratio
        self._seen_fingerprints: set[str] = set()

    def _fingerprint(self, title: str) -> str:
        return " ".join(title.lower().split())

    def evaluate(self, candidate: OpportunityCandidate) -> OpportunityValidationReport:
        reasons: list[RejectionReason] = []
        fp = self._fingerprint(candidate.title)
        if fp in self._seen_fingerprints:
            reasons.append(RejectionReason.DUPLICATE_OPPORTUNITY)

        unique_origins = {s.origin.lower().strip() for s in candidate.sources}
        indep_count = len(unique_origins)
        if indep_count < self.min_independent_sources:
            reasons.append(RejectionReason.INSUFFICIENT_SOURCES)

        if candidate.sources:
            mean_rel = sum(s.reliability for s in candidate.sources) / len(candidate.sources)
            mean_fresh = sum(
                max(0.0, 1.0 - s.freshness_days / 730.0) for s in candidate.sources
            ) / len(candidate.sources)
        else:
            mean_rel = 0.0
            mean_fresh = 0.0

        if mean_rel < self.min_reliability or mean_fresh < 0.25:
            reasons.append(RejectionReason.LOW_RELIABILITY_OR_STALE)

        if candidate.existing_solution_coverage > self.max_existing_coverage:
            reasons.append(RejectionReason.ALREADY_SOLVED)

        if candidate.technical_feasibility < self.min_feasibility:
            reasons.append(RejectionReason.LOW_FEASIBILITY)

        roi = (
            candidate.estimated_annual_benefit_usd / candidate.estimated_build_cost_usd
            if candidate.estimated_build_cost_usd > 0
            else candidate.estimated_annual_benefit_usd
        )
        if roi < self.min_roi_ratio:
            reasons.append(RejectionReason.UNECONOMIC)

        if len(candidate.counterevidence) >= max(2, indep_count):
            reasons.append(RejectionReason.UNRESOLVED_COUNTEREVIDENCE)

        gap_score = 1.0 - candidate.existing_solution_coverage
        roi_norm = min(1.0, roi / 5.0)
        rank_score = round(
            max(
                0.0,
                min(
                    1.0,
                    0.25 * mean_rel
                    + 0.15 * mean_fresh
                    + 0.20 * candidate.recurrence_score
                    + 0.15 * gap_score
                    + 0.15 * candidate.technical_feasibility
                    + 0.10 * roi_norm,
                ),
            ),
            4,
        )

        if reasons:
            decision = ValidationDecision.REJECTED
            explanation = "Rejected due to: " + ", ".join(r.value for r in reasons)
        else:
            decision = ValidationDecision.ACCEPTED
            self._seen_fingerprints.add(fp)
            explanation = (
                f"Accepted with rank_score={rank_score} across {indep_count} independent sources "
                f"(ROI={roi:.2f}x)."
            )

        return OpportunityValidationReport(
            opportunity_id=candidate.opportunity_id,
            title=candidate.title,
            decision=decision,
            rank_score=rank_score,
            independent_source_count=indep_count,
            mean_reliability=round(mean_rel, 4),
            mean_freshness_score=round(mean_fresh, 4),
            roi_ratio=round(roi, 2),
            rejection_reasons=reasons,
            explanation=explanation,
            uncertainty_notes=list(candidate.uncertainty_notes),
        )
