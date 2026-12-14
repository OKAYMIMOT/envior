"""Methodology and evidence-quality assessment for EVIDENCE (PR 3.5)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum


class QualityRating(StrEnum):
    """Overall or per-dimension evidence quality rating."""

    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"
    VERY_LOW = "very_low"


class CausalCertainty(StrEnum):
    """Conservative causal certainty level supported by the evidence."""

    ESTABLISHED = "established"
    PROBABLE = "probable"
    PLAUSIBLE = "plausible"
    CORRELATIONAL = "correlational"
    INSUFFICIENT = "insufficient"


class StudyDesign(StrEnum):
    """Supported study design categories."""

    RANDOMIZED_CONTROLLED_TRIAL = "randomized_controlled_trial"
    QUASI_EXPERIMENTAL = "quasi_experimental"
    COHORT = "cohort"
    CASE_CONTROL = "case_control"
    CROSS_SECTIONAL = "cross_sectional"
    CASE_SERIES = "case_series"
    SIMULATION = "simulation"
    SYSTEMATIC_REVIEW = "systematic_review"
    PREPRINT_OBSERVATIONAL = "preprint_observational"
    UNKNOWN = "unknown"


class AssessmentDimension(StrEnum):
    """Six core dimensions of methodology and evidence-quality assessment."""

    STUDY_DESIGN = "study_design"
    SAMPLE = "sample"
    BIAS = "bias"
    MEASUREMENT = "measurement"
    LIMITATIONS = "limitations"
    REPRODUCIBILITY = "reproducibility"


_DEFAULT_DESIGN_BASELINES: dict[StudyDesign, float] = {
    StudyDesign.RANDOMIZED_CONTROLLED_TRIAL: 0.95,
    StudyDesign.SYSTEMATIC_REVIEW: 0.90,
    StudyDesign.QUASI_EXPERIMENTAL: 0.75,
    StudyDesign.COHORT: 0.65,
    StudyDesign.CASE_CONTROL: 0.55,
    StudyDesign.SIMULATION: 0.55,
    StudyDesign.CROSS_SECTIONAL: 0.40,
    StudyDesign.PREPRINT_OBSERVATIONAL: 0.35,
    StudyDesign.CASE_SERIES: 0.25,
    StudyDesign.UNKNOWN: 0.15,
}

_CAUSAL_ELIGIBLE_DESIGNS: frozenset[StudyDesign] = frozenset(
    {
        StudyDesign.RANDOMIZED_CONTROLLED_TRIAL,
        StudyDesign.QUASI_EXPERIMENTAL,
        StudyDesign.SYSTEMATIC_REVIEW,
    }
)


@dataclass(frozen=True)
class DomainRubric:
    """Domain-specific rubric for weighting and interpreting quality dimensions."""

    domain: str
    weights: dict[AssessmentDimension, float]
    design_baseline_scores: dict[StudyDesign, float] = field(
        default_factory=lambda: dict(_DEFAULT_DESIGN_BASELINES)
    )
    min_sample_size_high: int = 200
    min_sample_size_moderate: int = 50
    causal_eligible_designs: frozenset[StudyDesign] = _CAUSAL_ELIGIBLE_DESIGNS


DEFAULT_DOMAIN_RUBRICS: dict[str, DomainRubric] = {
    "general": DomainRubric(
        domain="general",
        weights={
            AssessmentDimension.STUDY_DESIGN: 0.20,
            AssessmentDimension.SAMPLE: 0.15,
            AssessmentDimension.BIAS: 0.20,
            AssessmentDimension.MEASUREMENT: 0.15,
            AssessmentDimension.LIMITATIONS: 0.15,
            AssessmentDimension.REPRODUCIBILITY: 0.15,
        },
    ),
    "biomedical": DomainRubric(
        domain="biomedical",
        weights={
            AssessmentDimension.STUDY_DESIGN: 0.25,
            AssessmentDimension.SAMPLE: 0.20,
            AssessmentDimension.BIAS: 0.25,
            AssessmentDimension.MEASUREMENT: 0.15,
            AssessmentDimension.LIMITATIONS: 0.05,
            AssessmentDimension.REPRODUCIBILITY: 0.10,
        },
        min_sample_size_high=300,
        min_sample_size_moderate=60,
    ),
    "computational": DomainRubric(
        domain="computational",
        weights={
            AssessmentDimension.STUDY_DESIGN: 0.20,
            AssessmentDimension.SAMPLE: 0.10,
            AssessmentDimension.BIAS: 0.10,
            AssessmentDimension.MEASUREMENT: 0.25,
            AssessmentDimension.LIMITATIONS: 0.05,
            AssessmentDimension.REPRODUCIBILITY: 0.30,
        },
        min_sample_size_high=100,
        min_sample_size_moderate=25,
    ),
    "social_science": DomainRubric(
        domain="social_science",
        weights={
            AssessmentDimension.STUDY_DESIGN: 0.15,
            AssessmentDimension.SAMPLE: 0.25,
            AssessmentDimension.BIAS: 0.25,
            AssessmentDimension.MEASUREMENT: 0.20,
            AssessmentDimension.LIMITATIONS: 0.05,
            AssessmentDimension.REPRODUCIBILITY: 0.10,
        },
        min_sample_size_high=500,
        min_sample_size_moderate=100,
    ),
}


@dataclass(frozen=True)
class StudyMetadata:
    """Input metadata describing a study or evidence source to assess."""

    source_id: str
    domain: str = "general"
    study_design: StudyDesign = StudyDesign.UNKNOWN
    sample_size: int | None = None
    has_control_group: bool = False
    is_randomized: bool = False
    is_blinded: bool = False
    bias_risks: list[str] = field(default_factory=list)
    measurement_validated: bool = False
    limitations_disclosed: list[str] = field(default_factory=list)
    reproducibility_artifacts: list[str] = field(default_factory=list)
    claimed_causal: bool = False


@dataclass(frozen=True)
class DimensionScore:
    """Assessment result for a single quality dimension."""

    dimension: AssessmentDimension
    score: float
    rating: QualityRating
    reasons: list[str]


@dataclass(frozen=True)
class QualityAssessment:
    """Complete methodology and evidence-quality assessment for a source."""

    source_id: str
    domain: str
    overall_score: float
    overall_rating: QualityRating
    causal_certainty: CausalCertainty
    causal_overstatement_flagged: bool
    dimension_scores: dict[AssessmentDimension, DimensionScore]
    reasons: list[str]
    limitations: list[str]


def _score_to_rating(score: float) -> QualityRating:
    if score >= 0.75:
        return QualityRating.HIGH
    if score >= 0.55:
        return QualityRating.MODERATE
    if score >= 0.35:
        return QualityRating.LOW
    return QualityRating.VERY_LOW


def _assess_study_design(study: StudyMetadata, rubric: DomainRubric) -> DimensionScore:
    base = rubric.design_baseline_scores.get(study.study_design, 0.15)
    reasons = [f"Study design classified as '{study.study_design.value}' (baseline {base:.2f})."]
    bonus = 0.0
    if study.has_control_group:
        bonus += 0.05
        reasons.append("Includes a control or comparison group.")
    if study.is_randomized:
        bonus += 0.05
        reasons.append("Uses randomized assignment.")
    if study.is_blinded:
        bonus += 0.05
        reasons.append("Uses blinding to reduce performance/detection bias.")
    score = min(1.0, base + bonus)
    return DimensionScore(
        dimension=AssessmentDimension.STUDY_DESIGN,
        score=round(score, 4),
        rating=_score_to_rating(score),
        reasons=reasons,
    )


def _assess_sample(study: StudyMetadata, rubric: DomainRubric) -> DimensionScore:
    if study.sample_size is None:
        return DimensionScore(
            dimension=AssessmentDimension.SAMPLE,
            score=0.20,
            rating=QualityRating.VERY_LOW,
            reasons=["Sample size not reported."],
        )
    if study.sample_size <= 0:
        return DimensionScore(
            dimension=AssessmentDimension.SAMPLE,
            score=0.10,
            rating=QualityRating.VERY_LOW,
            reasons=[f"Invalid or zero sample size reported ({study.sample_size})."],
        )
    if study.sample_size >= rubric.min_sample_size_high:
        score = 0.90
        reasons = [
            f"Sample size ({study.sample_size}) meets high-adequacy threshold "
            f"(>= {rubric.min_sample_size_high}) for domain '{rubric.domain}'."
        ]
    elif study.sample_size >= rubric.min_sample_size_moderate:
        score = 0.65
        reasons = [
            f"Sample size ({study.sample_size}) meets moderate-adequacy threshold "
            f"(>= {rubric.min_sample_size_moderate}) for domain '{rubric.domain}'."
        ]
    else:
        score = 0.35
        reasons = [
            f"Small sample size ({study.sample_size}) below moderate threshold "
            f"({rubric.min_sample_size_moderate}) for domain '{rubric.domain}'."
        ]
    return DimensionScore(
        dimension=AssessmentDimension.SAMPLE,
        score=score,
        rating=_score_to_rating(score),
        reasons=reasons,
    )


def _assess_bias(study: StudyMetadata) -> DimensionScore:
    risk_count = len(study.bias_risks)
    if risk_count == 0:
        score = 0.85
        reasons = ["No explicit bias risks identified."]
    else:
        score = max(0.10, 0.85 - 0.20 * risk_count)
        reasons = [f"Identified {risk_count} bias risk(s): {', '.join(study.bias_risks)}."]
    return DimensionScore(
        dimension=AssessmentDimension.BIAS,
        score=round(score, 4),
        rating=_score_to_rating(score),
        reasons=reasons,
    )


def _assess_measurement(study: StudyMetadata) -> DimensionScore:
    if study.measurement_validated:
        return DimensionScore(
            dimension=AssessmentDimension.MEASUREMENT,
            score=0.85,
            rating=QualityRating.HIGH,
            reasons=["Measurement instruments or metrics are validated."],
        )
    return DimensionScore(
        dimension=AssessmentDimension.MEASUREMENT,
        score=0.40,
        rating=QualityRating.LOW,
        reasons=["Measurement validity is unverified or not reported."],
    )


def _assess_limitations(study: StudyMetadata) -> DimensionScore:
    if study.limitations_disclosed:
        return DimensionScore(
            dimension=AssessmentDimension.LIMITATIONS,
            score=0.80,
            rating=QualityRating.HIGH,
            reasons=[
                f"Discloses {len(study.limitations_disclosed)} limitation(s): "
                f"{', '.join(study.limitations_disclosed)}."
            ],
        )
    return DimensionScore(
        dimension=AssessmentDimension.LIMITATIONS,
        score=0.35,
        rating=QualityRating.LOW,
        reasons=["No study limitations explicitly disclosed."],
    )


def _assess_reproducibility(study: StudyMetadata) -> DimensionScore:
    artifacts = study.reproducibility_artifacts
    if not artifacts:
        return DimensionScore(
            dimension=AssessmentDimension.REPRODUCIBILITY,
            score=0.20,
            rating=QualityRating.VERY_LOW,
            reasons=[
                "No reproducibility artifacts (code, data, protocol, preregistration) provided."
            ],
        )
    score = min(1.0, 0.35 + 0.20 * len(artifacts))
    return DimensionScore(
        dimension=AssessmentDimension.REPRODUCIBILITY,
        score=round(score, 4),
        rating=_score_to_rating(score),
        reasons=[f"Provides reproducibility artifact(s): {', '.join(artifacts)}."],
    )


def _determine_causal_certainty(
    study: StudyMetadata,
    rubric: DomainRubric,
    overall_rating: QualityRating,
) -> tuple[CausalCertainty, bool, list[str]]:
    reasons: list[str] = []
    if overall_rating == QualityRating.VERY_LOW:
        certainty = CausalCertainty.INSUFFICIENT
        reasons.append("Overall evidence quality is very low; causal certainty is insufficient.")
    elif study.study_design not in rubric.causal_eligible_designs:
        certainty = CausalCertainty.CORRELATIONAL
        reasons.append(
            f"Study design '{study.study_design.value}' is non-experimental; "
            "causal certainty is capped at correlational."
        )
    elif overall_rating == QualityRating.HIGH and study.is_randomized and not study.bias_risks:
        certainty = CausalCertainty.ESTABLISHED
        reasons.append(
            "High-quality randomized design with no identified bias risks supports established causality."
        )
    elif overall_rating in (QualityRating.HIGH, QualityRating.MODERATE):
        certainty = CausalCertainty.PROBABLE
        reasons.append(
            "Experimental/quasi-experimental design with moderate-to-high quality supports probable causality."
        )
    else:
        certainty = CausalCertainty.PLAUSIBLE
        reasons.append(
            "Experimental design with low overall quality limits causal certainty to plausible."
        )

    overstated = study.claimed_causal and certainty in (
        CausalCertainty.CORRELATIONAL,
        CausalCertainty.INSUFFICIENT,
    )
    if overstated:
        reasons.append(
            "Causal claim flagged: source asserts causality beyond what the study design and quality support."
        )
    return certainty, overstated, reasons


def assess_evidence_quality(
    study: StudyMetadata,
    rubrics: Mapping[str, DomainRubric] | None = None,
) -> QualityAssessment:
    """Assess methodology and evidence quality for a single study using a domain rubric."""
    rubric_map = rubrics if rubrics is not None else DEFAULT_DOMAIN_RUBRICS
    rubric = (
        rubric_map.get(study.domain)
        or rubric_map.get("general")
        or DEFAULT_DOMAIN_RUBRICS["general"]
    )

    dim_scores: dict[AssessmentDimension, DimensionScore] = {
        AssessmentDimension.STUDY_DESIGN: _assess_study_design(study, rubric),
        AssessmentDimension.SAMPLE: _assess_sample(study, rubric),
        AssessmentDimension.BIAS: _assess_bias(study),
        AssessmentDimension.MEASUREMENT: _assess_measurement(study),
        AssessmentDimension.LIMITATIONS: _assess_limitations(study),
        AssessmentDimension.REPRODUCIBILITY: _assess_reproducibility(study),
    }

    total_weight = sum(rubric.weights.get(dim, 0.0) for dim in AssessmentDimension)
    if total_weight <= 0.0:
        overall_score = sum(ds.score for ds in dim_scores.values()) / len(dim_scores)
    else:
        overall_score = (
            sum(dim_scores[dim].score * rubric.weights.get(dim, 0.0) for dim in AssessmentDimension)
            / total_weight
        )
    overall_score = round(overall_score, 4)
    overall_rating = _score_to_rating(overall_score)

    causal_certainty, overstated, causal_reasons = _determine_causal_certainty(
        study, rubric, overall_rating
    )

    all_reasons: list[str] = []
    for dim in AssessmentDimension:
        all_reasons.extend(dim_scores[dim].reasons)
    all_reasons.extend(causal_reasons)

    return QualityAssessment(
        source_id=study.source_id,
        domain=rubric.domain,
        overall_score=overall_score,
        overall_rating=overall_rating,
        causal_certainty=causal_certainty,
        causal_overstatement_flagged=overstated,
        dimension_scores=dim_scores,
        reasons=all_reasons,
        limitations=list(study.limitations_disclosed),
    )


def assess_batch_quality(
    studies: Sequence[StudyMetadata],
    rubrics: Mapping[str, DomainRubric] | None = None,
) -> list[QualityAssessment]:
    """Assess methodology and evidence quality for a sequence of studies."""
    return [assess_evidence_quality(study, rubrics=rubrics) for study in studies]
