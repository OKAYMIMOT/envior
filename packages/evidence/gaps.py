"""Research gap identification and experiment recommendation for EVIDENCE (PR 3.6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Sequence


class GapReason(str, Enum):
    """Reason a research question remains unanswered."""

    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    CONTRADICTORY_FINDINGS = "contradictory_findings"
    LOW_METHODOLOGICAL_QUALITY = "low_methodological_quality"
    MISSING_SUBGROUP_DATA = "missing_subgroup_data"
    UNREPLICATED_CLAIM = "unreplicated_claim"


class RecommendationStatus(str, Enum):
    """Outcome of feasibility and ethics gating for an experiment recommendation."""

    RECOMMENDED = "recommended"
    NOT_RECOMMENDED_INFEASIBLE = "not_recommended_infeasible"
    NOT_RECOMMENDED_UNETHICAL = "not_recommended_unethical"
    NOT_RECOMMENDED_INFEASIBLE_AND_UNETHICAL = "not_recommended_infeasible_and_unethical"


@dataclass(frozen=True)
class ResearchGap:
    """An identified unanswered question, needed evidence, and hypothesis linkage."""

    gap_id: str
    topic: str
    unanswered_question: str
    needed_evidence: str
    reason: GapReason
    linked_hypothesis_id: Optional[str] = None
    no_hypothesis_justification: Optional[str] = None

    def __post_init__(self) -> None:
        has_hypothesis = bool(self.linked_hypothesis_id and self.linked_hypothesis_id.strip())
        has_justification = bool(
            self.no_hypothesis_justification and self.no_hypothesis_justification.strip()
        )
        if not has_hypothesis and not has_justification:
            raise ValueError(
                "ResearchGap must either link to a registered hypothesis (linked_hypothesis_id) "
                "or explain why one is not justified (no_hypothesis_justification)."
            )


@dataclass(frozen=True)
class ExperimentRecommendation:
    """A gated experiment recommendation for addressing a research gap."""

    recommendation_id: str
    gap_id: str
    proposed_test: str
    is_feasible: bool
    is_ethically_permissible: bool
    status: RecommendationStatus
    rationale: str
    recommended_design: Optional[str] = None


@dataclass(frozen=True)
class GapAnalysisResult:
    """Aggregated research gaps and gated experiment recommendations."""

    gaps: tuple[ResearchGap, ...] = field(default_factory=tuple)
    recommendations: tuple[ExperimentRecommendation, ...] = field(default_factory=tuple)

    @property
    def recommended_experiments(self) -> tuple[ExperimentRecommendation, ...]:
        """Return only experiments that passed both feasibility and ethics gates."""
        return tuple(
            rec for rec in self.recommendations if rec.status == RecommendationStatus.RECOMMENDED
        )


def identify_research_gap(
    gap_id: str,
    topic: str,
    unanswered_question: str,
    needed_evidence: str,
    reason: GapReason,
    linked_hypothesis_id: Optional[str] = None,
    no_hypothesis_justification: Optional[str] = None,
) -> ResearchGap:
    """Create and validate a ResearchGap with hypothesis linkage or justification."""
    return ResearchGap(
        gap_id=gap_id,
        topic=topic,
        unanswered_question=unanswered_question,
        needed_evidence=needed_evidence,
        reason=reason,
        linked_hypothesis_id=linked_hypothesis_id,
        no_hypothesis_justification=no_hypothesis_justification,
    )


def recommend_experiment(
    recommendation_id: str,
    gap: ResearchGap,
    proposed_test: str,
    is_feasible: bool,
    feasibility_reason: str,
    is_ethically_permissible: bool,
    ethics_reason: str,
    recommended_design: Optional[str] = None,
) -> ExperimentRecommendation:
    """Recommend a test only when it is both feasible and ethically permissible."""
    if is_feasible and is_ethically_permissible:
        status = RecommendationStatus.RECOMMENDED
        design = recommended_design or proposed_test
        rationale = f"Feasible ({feasibility_reason}) and ethically permissible ({ethics_reason})."
    elif not is_feasible and not is_ethically_permissible:
        status = RecommendationStatus.NOT_RECOMMENDED_INFEASIBLE_AND_UNETHICAL
        design = None
        rationale = (
            f"Not recommended: infeasible ({feasibility_reason}) "
            f"and ethically impermissible ({ethics_reason})."
        )
    elif not is_feasible:
        status = RecommendationStatus.NOT_RECOMMENDED_INFEASIBLE
        design = None
        rationale = f"Not recommended: infeasible ({feasibility_reason})."
    else:
        status = RecommendationStatus.NOT_RECOMMENDED_UNETHICAL
        design = None
        rationale = f"Not recommended: ethically impermissible ({ethics_reason})."

    return ExperimentRecommendation(
        recommendation_id=recommendation_id,
        gap_id=gap.gap_id,
        proposed_test=proposed_test,
        is_feasible=is_feasible,
        is_ethically_permissible=is_ethically_permissible,
        status=status,
        rationale=rationale,
        recommended_design=design,
    )


def analyze_gaps_and_recommend(
    gaps: Sequence[ResearchGap],
    recommendations: Sequence[ExperimentRecommendation],
) -> GapAnalysisResult:
    """Bundle validated research gaps and their gated experiment recommendations."""
    return GapAnalysisResult(
        gaps=tuple(gaps),
        recommendations=tuple(recommendations),
    )
