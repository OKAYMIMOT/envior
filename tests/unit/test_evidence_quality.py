"""Unit tests for EVIDENCE methodology and evidence-quality assessment (PR 3.5)."""

from packages.evidence import (
    AssessmentDimension,
    CausalCertainty,
    QualityRating,
    StudyDesign,
    StudyMetadata,
    assess_batch_quality,
    assess_evidence_quality,
)


def test_high_quality_biomedical_rct_assessment():
    study = StudyMetadata(
        source_id="src-rct-1",
        domain="biomedical",
        study_design=StudyDesign.RANDOMIZED_CONTROLLED_TRIAL,
        sample_size=450,
        has_control_group=True,
        is_randomized=True,
        is_blinded=True,
        bias_risks=[],
        measurement_validated=True,
        limitations_disclosed=["single-country cohort"],
        reproducibility_artifacts=["protocol", "data", "code"],
        claimed_causal=True,
    )
    result = assess_evidence_quality(study)

    assert result.source_id == "src-rct-1"
    assert result.domain == "biomedical"
    assert result.overall_rating == QualityRating.HIGH
    assert result.causal_certainty == CausalCertainty.ESTABLISHED
    assert result.causal_overstatement_flagged is False
    assert set(result.dimension_scores.keys()) == set(AssessmentDimension)
    assert all(ds.reasons for ds in result.dimension_scores.values())
    assert result.reasons
    assert result.limitations == ["single-country cohort"]


def test_observational_study_does_not_overstate_causal_certainty():
    study = StudyMetadata(
        source_id="src-obs-1",
        domain="social_science",
        study_design=StudyDesign.CROSS_SECTIONAL,
        sample_size=600,
        has_control_group=False,
        is_randomized=False,
        bias_risks=["confounding", "selection_bias"],
        measurement_validated=True,
        limitations_disclosed=["cross-sectional design"],
        reproducibility_artifacts=["data"],
        claimed_causal=True,
    )
    result = assess_evidence_quality(study)

    assert result.causal_certainty == CausalCertainty.CORRELATIONAL
    assert result.causal_overstatement_flagged is True
    assert any("Causal claim flagged" in r for r in result.reasons)


def test_computational_rubric_weights_reproducibility_heavily():
    base_kwargs = dict(
        domain="computational",
        study_design=StudyDesign.SIMULATION,
        sample_size=120,
        measurement_validated=True,
        limitations_disclosed=["synthetic benchmark"],
    )
    reproducible = assess_evidence_quality(
        StudyMetadata(
            source_id="comp-repro",
            reproducibility_artifacts=["code", "data", "protocol"],
            **base_kwargs,
        )
    )
    non_reproducible = assess_evidence_quality(
        StudyMetadata(
            source_id="comp-nonrepro",
            reproducibility_artifacts=[],
            **base_kwargs,
        )
    )

    assert reproducible.overall_score > non_reproducible.overall_score
    assert (
        reproducible.dimension_scores[AssessmentDimension.REPRODUCIBILITY].score
        > non_reproducible.dimension_scores[AssessmentDimension.REPRODUCIBILITY].score
    )


def test_very_low_quality_missing_metadata_is_insufficient():
    study = StudyMetadata(
        source_id="src-unknown",
        domain="unknown_domain",
        study_design=StudyDesign.UNKNOWN,
        sample_size=None,
        bias_risks=["publication_bias", "funding_conflict", "confounding"],
        measurement_validated=False,
        limitations_disclosed=[],
        reproducibility_artifacts=[],
        claimed_causal=True,
    )
    result = assess_evidence_quality(study)

    assert result.domain == "general"
    assert result.overall_rating == QualityRating.VERY_LOW
    assert result.causal_certainty == CausalCertainty.INSUFFICIENT
    assert result.causal_overstatement_flagged is True


def test_assess_batch_quality_returns_ordered_assessments():
    studies = [
        StudyMetadata(source_id="s1", study_design=StudyDesign.COHORT, sample_size=250),
        StudyMetadata(source_id="s2", study_design=StudyDesign.CASE_SERIES, sample_size=12),
    ]
    results = assess_batch_quality(studies)
    assert [r.source_id for r in results] == ["s1", "s2"]
    assert results[0].overall_score > results[1].overall_score
