"""Impact, feasibility, and opportunity assessment engine for FRONTIER (PR 2.7)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from packages.frontier.contracts import DimensionScore, RankingDimension


class UncertaintyLevel(StrEnum):
    """Qualitative uncertainty level derived from confidence and evidence."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class DimensionInput(BaseModel):
    """Input data for assessing a single ranking dimension."""

    dimension: RankingDimension
    score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)
    uncertainty_note: str = Field(min_length=3)
    rationale: str = Field(default="")


class DimensionAssessment(BaseModel):
    """Explainable assessment of a single dimension with evidence and uncertainty."""

    dimension: RankingDimension
    score: float = Field(ge=0.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)
    evidence_count: int = Field(ge=0)
    uncertainty_level: UncertaintyLevel
    uncertainty_note: str = Field(min_length=3)
    rationale: str = Field(min_length=1)

    def to_dimension_score(self) -> DimensionScore:
        """Convert to the canonical FRONTIER DimensionScore contract."""
        return DimensionScore(
            dimension=self.dimension,
            score=self.score,
            confidence=self.confidence,
            evidence_ids=list(self.evidence_ids),
            uncertainty_note=self.uncertainty_note,
        )


class WeightProfile(BaseModel):
    """Named weight profile for sensitivity analysis (not an opaque composite)."""

    name: str = Field(min_length=1)
    weights: dict[RankingDimension, float]


class WeightSensitivityScenario(BaseModel):
    """Shows how a problem's weighted score and rank-band shift under a weight profile."""

    profile_name: str = Field(min_length=1)
    weights: dict[RankingDimension, float]
    weighted_score: float = Field(ge=0.0, le=1.0)
    dominant_dimension: RankingDimension
    weakest_dimension: RankingDimension


class OpportunityAssessmentResult(BaseModel):
    """Complete multi-dimensional impact, feasibility, and opportunity assessment."""

    problem_id: str = Field(min_length=1)
    problem_title: str = Field(min_length=1)
    dimensions: dict[RankingDimension, DimensionAssessment]
    weight_sensitivity: list[WeightSensitivityScenario]
    sensitivity_spread: float = Field(ge=0.0, le=1.0)
    explainability_summary: str = Field(min_length=1)
    missing_dimensions: list[RankingDimension] = Field(default_factory=list)


_DEFAULT_WEIGHT_PROFILES: list[WeightProfile] = [
    WeightProfile(
        name="equal_weights",
        weights={dim: 1.0 / len(RankingDimension) for dim in RankingDimension},
    ),
    WeightProfile(
        name="impact_focused",
        weights={
            RankingDimension.SCALE: 0.25,
            RankingDimension.SEVERITY: 0.25,
            RankingDimension.POTENTIAL_IMPACT: 0.30,
            RankingDimension.FEASIBILITY: 0.10,
            RankingDimension.TRACTABILITY: 0.05,
            RankingDimension.COST: 0.05,
        },
    ),
    WeightProfile(
        name="feasibility_focused",
        weights={
            RankingDimension.FEASIBILITY: 0.35,
            RankingDimension.TRACTABILITY: 0.30,
            RankingDimension.COST: 0.15,
            RankingDimension.POTENTIAL_IMPACT: 0.10,
            RankingDimension.SCALE: 0.05,
            RankingDimension.SEVERITY: 0.05,
        },
    ),
    WeightProfile(
        name="cost_sensitive",
        weights={
            RankingDimension.COST: 0.35,
            RankingDimension.FEASIBILITY: 0.25,
            RankingDimension.TRACTABILITY: 0.15,
            RankingDimension.POTENTIAL_IMPACT: 0.15,
            RankingDimension.SCALE: 0.05,
            RankingDimension.SEVERITY: 0.05,
        },
    ),
]


def _classify_uncertainty(confidence: float, evidence_count: int) -> UncertaintyLevel:
    if confidence >= 0.75 and evidence_count >= 2:
        return UncertaintyLevel.LOW
    if confidence >= 0.45 and evidence_count >= 1:
        return UncertaintyLevel.MODERATE
    return UncertaintyLevel.HIGH


class ImpactOpportunityAssessor:
    """Assesses problems across 6 separate dimensions with explicit evidence, uncertainty, and weight sensitivity."""

    def assess(
        self,
        problem_id: str,
        problem_title: str,
        dimension_inputs: list[DimensionInput],
        weight_profiles: list[WeightProfile] | None = None,
    ) -> OpportunityAssessmentResult:
        """Assess a problem across scale, severity, cost, feasibility, tractability, and potential_impact."""
        by_dim: dict[RankingDimension, DimensionInput] = {
            item.dimension: item for item in dimension_inputs
        }
        missing: list[RankingDimension] = [
            dim for dim in RankingDimension if dim not in by_dim
        ]

        assessed: dict[RankingDimension, DimensionAssessment] = {}
        for dim in RankingDimension:
            if dim in by_dim:
                inp = by_dim[dim]
                ev_count = len(inp.evidence_ids)
                rationale = (
                    inp.rationale.strip()
                    if inp.rationale.strip()
                    else f"{dim.value} scored {inp.score:.2f} based on {ev_count} evidence item(s)."
                )
                assessed[dim] = DimensionAssessment(
                    dimension=dim,
                    score=inp.score,
                    confidence=inp.confidence,
                    evidence_ids=list(inp.evidence_ids),
                    evidence_count=ev_count,
                    uncertainty_level=_classify_uncertainty(inp.confidence, ev_count),
                    uncertainty_note=inp.uncertainty_note,
                    rationale=rationale,
                )
            else:
                assessed[dim] = DimensionAssessment(
                    dimension=dim,
                    score=0.0,
                    confidence=0.0,
                    evidence_ids=[],
                    evidence_count=0,
                    uncertainty_level=UncertaintyLevel.HIGH,
                    uncertainty_note=f"No evidence provided for {dim.value}; defaulted to 0.0.",
                    rationale=f"Missing input for {dim.value}; requires evidence collection.",
                )

        profiles = weight_profiles if weight_profiles else _DEFAULT_WEIGHT_PROFILES
        scenarios: list[WeightSensitivityScenario] = []
        for profile in profiles:
            total_weight = sum(profile.weights.get(d, 0.0) for d in RankingDimension)
            norm = total_weight if total_weight > 0.0 else 1.0
            norm_weights = {
                d: round(profile.weights.get(d, 0.0) / norm, 4) for d in RankingDimension
            }
            weighted = round(
                sum(assessed[d].score * norm_weights[d] for d in RankingDimension), 4
            )
            contributions = {
                d: assessed[d].score * norm_weights[d] for d in RankingDimension
            }
            dominant = max(contributions, key=lambda d: contributions[d])
            weakest = min(assessed, key=lambda d: assessed[d].score)
            scenarios.append(
                WeightSensitivityScenario(
                    profile_name=profile.name,
                    weights=norm_weights,
                    weighted_score=weighted,
                    dominant_dimension=dominant,
                    weakest_dimension=weakest,
                )
            )

        scores = [s.weighted_score for s in scenarios]
        spread = round(max(scores) - min(scores), 4) if scores else 0.0

        high_uncertainty = [
            d.value
            for d, a in assessed.items()
            if a.uncertainty_level == UncertaintyLevel.HIGH
        ]
        top_dim = max(assessed, key=lambda d: assessed[d].score)
        low_dim = min(assessed, key=lambda d: assessed[d].score)
        summary = (
            f"Strongest dimension: {top_dim.value} ({assessed[top_dim].score:.2f}); "
            f"weakest: {low_dim.value} ({assessed[low_dim].score:.2f}). "
            f"Weight sensitivity spread: {spread:.4f} across {len(scenarios)} profiles. "
            f"High-uncertainty dimensions: {', '.join(high_uncertainty) if high_uncertainty else 'none'}."
        )

        return OpportunityAssessmentResult(
            problem_id=problem_id,
            problem_title=problem_title,
            dimensions=assessed,
            weight_sensitivity=scenarios,
            sensitivity_spread=spread,
            explainability_summary=summary,
            missing_dimensions=missing,
        )
