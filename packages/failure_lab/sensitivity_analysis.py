"""Sensitivity, bias, and robustness analysis for FAILURE LAB (PR 4.5)."""

from __future__ import annotations

from enum import Enum
from pydantic import BaseModel, Field


class SensitivityDimension(str, Enum):
    """Dimensions tested for sensitivity, bias, and robustness."""

    METRIC_CHOICE = "metric_choice"
    ASSUMPTION = "assumption"
    SAMPLE_SELECTION = "sample_selection"
    MISSINGNESS = "missingness"
    SUBGROUP_EFFECT = "subgroup_effect"


class FindingGrade(str, Enum):
    """Confidence grade of a finding before and after sensitivity analysis."""

    STRONG = "strong"
    MODERATE = "moderate"
    WEAK = "weak"
    DOWNGRADED = "downgraded"


_DOWNGRADE_MAP: dict[FindingGrade, FindingGrade] = {
    FindingGrade.STRONG: FindingGrade.MODERATE,
    FindingGrade.MODERATE: FindingGrade.WEAK,
    FindingGrade.WEAK: FindingGrade.DOWNGRADED,
    FindingGrade.DOWNGRADED: FindingGrade.DOWNGRADED,
}


class SensitivityCheckInput(BaseModel):
    """Input specification for a single sensitivity/bias/robustness check."""

    dimension: SensitivityDimension
    label: str
    baseline_value: float
    perturbed_value: float
    materiality_threshold: float = Field(default=0.10, gt=0.0)
    notes: str = ""


class SensitivityCheckResult(BaseModel):
    """Evaluated result of a single sensitivity check."""

    dimension: SensitivityDimension
    label: str
    baseline_value: float
    perturbed_value: float
    absolute_delta: float
    relative_delta: float | None
    is_material: bool
    disclosure: str


class SensitivityAnalysisReport(BaseModel):
    """Aggregated sensitivity, bias, and robustness report for a finding."""

    finding_id: str
    initial_grade: FindingGrade
    final_grade: FindingGrade
    downgraded: bool
    material_sensitivities: list[SensitivityCheckResult]
    all_checks: list[SensitivityCheckResult]
    dimensions_tested: list[SensitivityDimension]
    disclosures: list[str]
    robustness_score: float


class SensitivityAnalyzer:
    """Evaluates metric, assumption, selection, missingness, and subgroup sensitivity."""

    def evaluate_check(self, check: SensitivityCheckInput) -> SensitivityCheckResult:
        """Evaluate a single sensitivity check and determine materiality."""
        abs_delta = abs(check.perturbed_value - check.baseline_value)
        rel_delta: float | None = (
            abs_delta / abs(check.baseline_value)
            if check.baseline_value != 0.0
            else None
        )
        is_material = (
            rel_delta >= check.materiality_threshold
            if rel_delta is not None
            else abs_delta >= check.materiality_threshold
        )

        if is_material:
            delta_str = (
                f"{rel_delta:.1%}" if rel_delta is not None else f"{abs_delta:.4f}"
            )
            disclosure = (
                f"Material sensitivity in {check.dimension.value} ({check.label}): "
                f"baseline={check.baseline_value:.4f}, perturbed={check.perturbed_value:.4f}, "
                f"delta={delta_str} >= threshold={check.materiality_threshold:.1%}."
            )
            if check.notes:
                disclosure = f"{disclosure} {check.notes}"
        else:
            disclosure = (
                f"Non-material sensitivity in {check.dimension.value} ({check.label})."
            )

        return SensitivityCheckResult(
            dimension=check.dimension,
            label=check.label,
            baseline_value=check.baseline_value,
            perturbed_value=check.perturbed_value,
            absolute_delta=abs_delta,
            relative_delta=rel_delta,
            is_material=is_material,
            disclosure=disclosure,
        )

    def analyze(
        self,
        finding_id: str,
        initial_grade: FindingGrade,
        checks: list[SensitivityCheckInput],
        downgrade_on_material: bool = True,
    ) -> SensitivityAnalysisReport:
        """Run sensitivity analysis across checks, disclose material ones, and downgrade if needed."""
        results = [self.evaluate_check(c) for c in checks]
        material = [r for r in results if r.is_material]
        dimensions_tested = list(dict.fromkeys(r.dimension for r in results))
        disclosures = [r.disclosure for r in material]

        final_grade = initial_grade
        if downgrade_on_material and material:
            if len(material) >= 2:
                final_grade = FindingGrade.DOWNGRADED
            else:
                final_grade = _DOWNGRADE_MAP[initial_grade]

        robustness_score = (
            1.0 - (len(material) / len(results)) if results else 1.0
        )

        return SensitivityAnalysisReport(
            finding_id=finding_id,
            initial_grade=initial_grade,
            final_grade=final_grade,
            downgraded=final_grade != initial_grade,
            material_sensitivities=material,
            all_checks=results,
            dimensions_tested=dimensions_tested,
            disclosures=disclosures,
            robustness_score=robustness_score,
        )
