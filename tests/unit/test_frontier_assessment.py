"""Unit tests for FRONTIER impact, feasibility, and opportunity assessment (PR 2.7)."""

from __future__ import annotations

from packages.frontier import (
    DimensionInput,
    FrontierService,
    RankingDimension,
    UncertaintyLevel,
    WeightProfile,
)


def _sample_inputs() -> list[DimensionInput]:
    return [
        DimensionInput(
            dimension=RankingDimension.SCALE,
            score=0.85,
            confidence=0.80,
            evidence_ids=["ev-1", "ev-2"],
            uncertainty_note="Regional clinics well-sampled; rural clinics estimated.",
            rationale="Affects ~1.2M patients annually.",
        ),
        DimensionInput(
            dimension=RankingDimension.SEVERITY,
            score=0.90,
            confidence=0.85,
            evidence_ids=["ev-3", "ev-4"],
            uncertainty_note="Mortality and morbidity rates confirmed in two studies.",
            rationale="High preventable complication rate.",
        ),
        DimensionInput(
            dimension=RankingDimension.COST,
            score=0.40,
            confidence=0.60,
            evidence_ids=["ev-5"],
            uncertainty_note="Unit cost modeled from pilot; scale pricing uncertain.",
            rationale="Moderate implementation cost per site.",
        ),
        DimensionInput(
            dimension=RankingDimension.FEASIBILITY,
            score=0.55,
            confidence=0.50,
            evidence_ids=["ev-6"],
            uncertainty_note="Requires EHR integration across heterogeneous vendors.",
            rationale="Technically feasible with adapter layer.",
        ),
        DimensionInput(
            dimension=RankingDimension.TRACTABILITY,
            score=0.50,
            confidence=0.40,
            evidence_ids=[],
            uncertainty_note="Regulatory approval timeline is uncertain.",
            rationale="Moderate institutional friction.",
        ),
        DimensionInput(
            dimension=RankingDimension.POTENTIAL_IMPACT,
            score=0.88,
            confidence=0.78,
            evidence_ids=["ev-7", "ev-8"],
            uncertainty_note="Long-term adherence effect needs longitudinal follow-up.",
            rationale="Strong projected reduction in readmissions.",
        ),
    ]


def test_assessment_provides_all_six_separate_dimensions_with_evidence_and_uncertainty() -> None:
    service = FrontierService()
    result = service.assess_opportunity(
        problem_id="prob-27",
        problem_title="Preventable post-discharge readmissions",
        dimension_inputs=_sample_inputs(),
    )

    assert set(result.dimensions.keys()) == set(RankingDimension)
    assert result.missing_dimensions == []

    scale = result.dimensions[RankingDimension.SCALE]
    assert scale.score == 0.85
    assert scale.evidence_ids == ["ev-1", "ev-2"]
    assert scale.evidence_count == 2
    assert scale.uncertainty_level == UncertaintyLevel.LOW
    assert "rural clinics" in scale.uncertainty_note
    assert scale.to_dimension_score().dimension == RankingDimension.SCALE

    tractability = result.dimensions[RankingDimension.TRACTABILITY]
    assert tractability.evidence_count == 0
    assert tractability.uncertainty_level == UncertaintyLevel.HIGH


def test_assessment_exposes_weight_sensitivity_without_opaque_composite() -> None:
    service = FrontierService()
    result = service.assess_opportunity(
        problem_id="prob-27",
        problem_title="Preventable post-discharge readmissions",
        dimension_inputs=_sample_inputs(),
    )

    by_profile = {s.profile_name: s for s in result.weight_sensitivity}
    assert {"equal_weights", "impact_focused", "feasibility_focused", "cost_sensitive"} <= set(
        by_profile.keys()
    )
    assert by_profile["impact_focused"].weighted_score > by_profile["cost_sensitive"].weighted_score
    assert result.sensitivity_spread > 0.0
    assert "Weight sensitivity spread:" in result.explainability_summary


def test_assessment_handles_missing_dimensions_and_custom_weight_profiles() -> None:
    service = FrontierService()
    partial_inputs = _sample_inputs()[:2]
    custom_profiles = [
        WeightProfile(
            name="severity_only",
            weights={RankingDimension.SEVERITY: 1.0},
        ),
        WeightProfile(
            name="scale_only",
            weights={RankingDimension.SCALE: 1.0},
        ),
    ]

    result = service.assess_opportunity(
        problem_id="prob-partial",
        problem_title="Partial evidence problem",
        dimension_inputs=partial_inputs,
        weight_profiles=custom_profiles,
    )

    assert len(result.missing_dimensions) == 4
    assert result.dimensions[RankingDimension.COST].uncertainty_level == UncertaintyLevel.HIGH
    assert result.dimensions[RankingDimension.COST].score == 0.0
    assert len(result.weight_sensitivity) == 2
    assert result.sensitivity_spread == 0.05
