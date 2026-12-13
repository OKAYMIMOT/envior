"""Unit tests for AFTERMATH sensitivity and uncertainty analysis (PR 6.5)."""

from __future__ import annotations

import pytest

from packages.aftermath import (
    AlternativeModelSpec,
    ParameterUncertaintySpec,
    SensitivityAnalyzer,
    StructuralAssumptionSpec,
)


def _sample_evaluator(inputs: dict[str, float], choices: dict[str, str]) -> dict[str, float]:
    rate = inputs.get("rate", 1.0)
    overhead = inputs.get("overhead", 10.0)
    regime = choices.get("growth_regime", "linear")
    if regime == "exponential":
        throughput = (rate ** 2) * 100.0 - overhead
    else:
        throughput = rate * 100.0 - overhead
    return {"throughput": throughput}


def _alternative_evaluator(inputs: dict[str, float], choices: dict[str, str]) -> dict[str, float]:
    base = _sample_evaluator(inputs, choices)
    return {"throughput": base["throughput"] * 0.9}


def test_parameter_uncertainty_invalid_bounds_raises() -> None:
    with pytest.raises(ValueError, match="low_value"):
        ParameterUncertaintySpec(
            parameter="rate",
            nominal_value=1.0,
            low_value=2.0,
            high_value=1.5,
        )


def test_sensitivity_analysis_outputs_ranges_and_dominant_assumptions() -> None:
    analyzer = SensitivityAnalyzer()
    report = analyzer.analyze(
        analysis_id="sens-001",
        baseline_model_id="queue-model-v1",
        baseline_inputs={"rate": 2.0, "overhead": 10.0},
        evaluator=_sample_evaluator,
        parameter_uncertainties=[
            ParameterUncertaintySpec(
                parameter="rate",
                nominal_value=2.0,
                low_value=1.0,
                high_value=3.0,
                distribution="triangular",
            ),
            ParameterUncertaintySpec(
                parameter="overhead",
                nominal_value=10.0,
                low_value=8.0,
                high_value=12.0,
                distribution="uniform",
            ),
        ],
        structural_assumptions=[
            StructuralAssumptionSpec(
                assumption_id="growth_regime",
                description="Linear vs exponential scaling",
                baseline_choice="linear",
                alternative_choices=["exponential"],
            )
        ],
        alternative_models=[
            (
                AlternativeModelSpec(
                    model_id="conservative-v1",
                    model_version="1.0.0",
                    description="10% haircut model",
                ),
                _alternative_evaluator,
            )
        ],
        num_samples=40,
        seed=42,
        dominance_threshold=0.25,
    )

    assert "throughput" in report.uncertainty_ranges
    ur = report.uncertainty_ranges["throughput"]
    assert ur.baseline_value == pytest.approx(190.0)
    assert ur.min_value <= ur.p10 <= ur.p50 <= ur.p90 <= ur.max_value
    assert ur.spread == pytest.approx(ur.max_value - ur.min_value)
    assert ur.spread > 0.0

    # Dominant assumptions should include both rate and growth_regime
    assert "param:rate" in report.dominant_assumptions
    assert "assumption:growth_regime" in report.dominant_assumptions

    # Alternative model comparison
    assert len(report.alternative_model_comparisons) == 1
    alt = report.alternative_model_comparisons[0]
    assert alt.model_id == "conservative-v1"
    assert alt.outputs["throughput"] == pytest.approx(171.0)
    assert alt.deltas_from_baseline["throughput"] == pytest.approx(-19.0)


def test_sensitivity_analysis_is_reproducible_with_seed() -> None:
    analyzer = SensitivityAnalyzer()
    kwargs = dict(
        analysis_id="sens-repro",
        baseline_model_id="queue-model-v1",
        baseline_inputs={"rate": 2.0, "overhead": 10.0},
        evaluator=_sample_evaluator,
        parameter_uncertainties=[
            ParameterUncertaintySpec(
                parameter="rate",
                nominal_value=2.0,
                low_value=1.0,
                high_value=3.0,
            )
        ],
        num_samples=25,
        seed=7,
    )
    r1 = analyzer.analyze(**kwargs)
    r2 = analyzer.analyze(**kwargs)
    assert r1.uncertainty_ranges["throughput"] == r2.uncertainty_ranges["throughput"]


def test_dominant_assumption_fallback_when_below_threshold() -> None:
    analyzer = SensitivityAnalyzer()
    report = analyzer.analyze(
        analysis_id="sens-low",
        baseline_model_id="queue-model-v1",
        baseline_inputs={"rate": 2.0, "overhead": 10.0},
        evaluator=_sample_evaluator,
        parameter_uncertainties=[
            ParameterUncertaintySpec(
                parameter="overhead",
                nominal_value=10.0,
                low_value=9.0,
                high_value=11.0,
            )
        ],
        dominance_threshold=0.50,
    )
    assert report.dominant_assumptions == ["param:overhead"]
