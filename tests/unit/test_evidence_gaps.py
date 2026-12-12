"""Unit tests for PR 3.6: Research gap and experiment recommendation."""

import pytest

from packages.evidence import (
    GapReason,
    RecommendationStatus,
    ResearchGap,
    analyze_gaps_and_recommend,
    identify_research_gap,
    recommend_experiment,
)


def test_research_gap_with_linked_hypothesis() -> None:
    gap = identify_research_gap(
        gap_id="gap-1",
        topic="Pediatric dosage",
        unanswered_question="Does weight-based dosing improve outcomes in under-5 patients?",
        needed_evidence="Randomized controlled trial stratified by age and weight.",
        reason=GapReason.MISSING_SUBGROUP_DATA,
        linked_hypothesis_id="hyp-101",
    )
    assert gap.linked_hypothesis_id == "hyp-101"
    assert gap.no_hypothesis_justification is None


def test_research_gap_with_no_hypothesis_justification() -> None:
    gap = identify_research_gap(
        gap_id="gap-2",
        topic="Rare adverse events",
        unanswered_question="What is the 20-year incidence in <1000-patient cohorts?",
        needed_evidence="Longitudinal registry follow-up.",
        reason=GapReason.INSUFFICIENT_EVIDENCE,
        no_hypothesis_justification="Sample size too small to power a falsifiable hypothesis.",
    )
    assert gap.linked_hypothesis_id is None
    assert "Sample size too small" in (gap.no_hypothesis_justification or "")


def test_research_gap_requires_hypothesis_or_justification() -> None:
    with pytest.raises(ValueError, match="linked_hypothesis_id"):
        ResearchGap(
            gap_id="gap-invalid",
            topic="Missing link",
            unanswered_question="Why?",
            needed_evidence="Data",
            reason=GapReason.UNREPLICATED_CLAIM,
        )


def test_recommend_experiment_only_when_feasible_and_ethical() -> None:
    gap = identify_research_gap(
        gap_id="gap-3",
        topic="Grid battery degradation",
        unanswered_question="Does thermal pre-conditioning extend cycle life?",
        needed_evidence="Controlled benchtop cycling test.",
        reason=GapReason.CONTRADICTORY_FINDINGS,
        linked_hypothesis_id="hyp-202",
    )

    rec_ok = recommend_experiment(
        recommendation_id="rec-1",
        gap=gap,
        proposed_test="100-cycle benchtop thermal test",
        is_feasible=True,
        feasibility_reason="Equipment and cells available in lab",
        is_ethically_permissible=True,
        ethics_reason="Non-human benchtop hardware test with containment",
        recommended_design="2x2 factorial benchtop cycling protocol",
    )
    assert rec_ok.status == RecommendationStatus.RECOMMENDED
    assert rec_ok.recommended_design == "2x2 factorial benchtop cycling protocol"

    rec_infeasible = recommend_experiment(
        recommendation_id="rec-2",
        gap=gap,
        proposed_test="20-year field study",
        is_feasible=False,
        feasibility_reason="Exceeds 6-month project horizon",
        is_ethically_permissible=True,
        ethics_reason="No human subjects",
    )
    assert rec_infeasible.status == RecommendationStatus.NOT_RECOMMENDED_INFEASIBLE
    assert rec_infeasible.recommended_design is None

    rec_unethical = recommend_experiment(
        recommendation_id="rec-3",
        gap=gap,
        proposed_test="Unshielded thermal runaway in occupied building",
        is_feasible=True,
        feasibility_reason="Low cost",
        is_ethically_permissible=False,
        ethics_reason="Unacceptable safety risk to occupants",
    )
    assert rec_unethical.status == RecommendationStatus.NOT_RECOMMENDED_UNETHICAL
    assert rec_unethical.recommended_design is None

    rec_both = recommend_experiment(
        recommendation_id="rec-4",
        gap=gap,
        proposed_test="Unfunded human challenge",
        is_feasible=False,
        feasibility_reason="No funding",
        is_ethically_permissible=False,
        ethics_reason="No IRB approval or safety justification",
    )
    assert rec_both.status == RecommendationStatus.NOT_RECOMMENDED_INFEASIBLE_AND_UNETHICAL
    assert rec_both.recommended_design is None

    result = analyze_gaps_and_recommend([gap], [rec_ok, rec_infeasible, rec_unethical, rec_both])
    assert len(result.gaps) == 1
    assert len(result.recommendations) == 4
    assert [r.recommendation_id for r in result.recommended_experiments] == ["rec-1"]
