"""Unit tests for FAILURE LAB sensitivity, bias, and robustness analysis (PR 4.5)."""

from packages.failure_lab import (
    FindingGrade,
    SensitivityAnalyzer,
    SensitivityCheckInput,
    SensitivityDimension,
)


def test_non_material_sensitivity_preserves_grade():
    analyzer = SensitivityAnalyzer()
    checks = [
        SensitivityCheckInput(
            dimension=SensitivityDimension.METRIC_CHOICE,
            label="F1 vs Accuracy",
            baseline_value=0.90,
            perturbed_value=0.88,
            materiality_threshold=0.10,
        ),
        SensitivityCheckInput(
            dimension=SensitivityDimension.MISSINGNESS,
            label="Complete-case vs Mean imputation",
            baseline_value=0.90,
            perturbed_value=0.87,
            materiality_threshold=0.10,
        ),
    ]
    report = analyzer.analyze(
        finding_id="finding-001",
        initial_grade=FindingGrade.STRONG,
        checks=checks,
    )
    assert report.final_grade == FindingGrade.STRONG
    assert report.downgraded is False
    assert report.material_sensitivities == []
    assert report.disclosures == []
    assert report.robustness_score == 1.0


def test_single_material_sensitivity_discloses_and_downgrades():
    analyzer = SensitivityAnalyzer()
    checks = [
        SensitivityCheckInput(
            dimension=SensitivityDimension.SAMPLE_SELECTION,
            label="Exclude outliers > 3 sigma",
            baseline_value=0.80,
            perturbed_value=0.64,
            materiality_threshold=0.10,
            notes="Effect driven by top 2% tail.",
        ),
        SensitivityCheckInput(
            dimension=SensitivityDimension.ASSUMPTION,
            label="Linear vs log-linear",
            baseline_value=0.80,
            perturbed_value=0.79,
            materiality_threshold=0.10,
        ),
    ]
    report = analyzer.analyze(
        finding_id="finding-002",
        initial_grade=FindingGrade.STRONG,
        checks=checks,
    )
    assert report.final_grade == FindingGrade.MODERATE
    assert report.downgraded is True
    assert len(report.material_sensitivities) == 1
    assert len(report.disclosures) == 1
    assert "sample_selection" in report.disclosures[0]
    assert "Effect driven by top 2% tail." in report.disclosures[0]
    assert report.robustness_score == 0.5


def test_multiple_material_sensitivities_downgrade_to_downgraded():
    analyzer = SensitivityAnalyzer()
    checks = [
        SensitivityCheckInput(
            dimension=SensitivityDimension.SUBGROUP_EFFECT,
            label="Subgroup age >= 65",
            baseline_value=0.75,
            perturbed_value=0.50,
            materiality_threshold=0.10,
        ),
        SensitivityCheckInput(
            dimension=SensitivityDimension.MISSINGNESS,
            label="MNAR sensitivity",
            baseline_value=0.75,
            perturbed_value=0.55,
            materiality_threshold=0.10,
        ),
    ]
    report = analyzer.analyze(
        finding_id="finding-003",
        initial_grade=FindingGrade.STRONG,
        checks=checks,
    )
    assert report.final_grade == FindingGrade.DOWNGRADED
    assert report.downgraded is True
    assert len(report.material_sensitivities) == 2
    assert report.robustness_score == 0.0


def test_zero_baseline_and_no_downgrade_flag():
    analyzer = SensitivityAnalyzer()
    checks = [
        SensitivityCheckInput(
            dimension=SensitivityDimension.ASSUMPTION,
            label="Zero-baseline perturbation",
            baseline_value=0.0,
            perturbed_value=0.25,
            materiality_threshold=0.10,
        ),
    ]
    report = analyzer.analyze(
        finding_id="finding-004",
        initial_grade=FindingGrade.MODERATE,
        checks=checks,
        downgrade_on_material=False,
    )
    assert report.all_checks[0].relative_delta is None
    assert report.all_checks[0].is_material is True
    assert report.final_grade == FindingGrade.MODERATE
    assert report.downgraded is False
    assert len(report.disclosures) == 1
