"""Unit tests for PR 6.7 — AFTERMATH benchmark."""

from __future__ import annotations

import pytest

from packages.aftermath import (
    AftermathBenchmarkRunner,
    BenchmarkPublication,
    CalibrationValidator,
    DatasetSplit,
    FailureDomain,
    ObservationRecord,
    ParameterEstimate,
    ParameterUncertaintySpec,
    SensitivityAnalyzer,
    SimpleBaselineType,
)


def _held_out_obs() -> list[ObservationRecord]:
    return [
        ObservationRecord(
            record_id="h1",
            observed_outputs={"demand": 10.0},
            split=DatasetSplit.VALIDATION,
        ),
        ObservationRecord(
            record_id="h2",
            observed_outputs={"demand": 20.0},
            split=DatasetSplit.VALIDATION,
        ),
        ObservationRecord(
            record_id="h3",
            observed_outputs={"demand": 30.0},
            split=DatasetSplit.VALIDATION,
        ),
    ]


def test_benchmark_evaluates_against_held_out_and_baselines() -> None:
    held_out = _held_out_obs()
    training = [
        ObservationRecord(
            record_id="t1", observed_outputs={"demand": 5.0}, split=DatasetSplit.CALIBRATION
        ),
        ObservationRecord(
            record_id="t2", observed_outputs={"demand": 15.0}, split=DatasetSplit.CALIBRATION
        ),
    ]
    model_preds = {
        "h1": {"demand": 10.5},
        "h2": {"demand": 19.5},
        "h3": {"demand": 30.2},
    }

    runner = AftermathBenchmarkRunner()
    pub = runner.evaluate(
        model_id="aftermath-supply-v1",
        model_version="1.0.0",
        held_out_observations=held_out,
        model_predictions=model_preds,
        training_observations=training,
        known_failure_domains=[
            FailureDomain(
                domain_id="fd-1",
                description="Supply shock > 50% capacity drop",
                trigger_condition="capacity_ratio < 0.5",
                severity="high",
                mitigation="Fall back to manual allocation",
            )
        ],
    )

    assert isinstance(pub, BenchmarkPublication)
    assert pub.held_out_sample_count == 3
    assert pub.prediction_error.rmse < 1.0
    baseline_types = {b.baseline_type for b in pub.baseline_comparisons}
    assert SimpleBaselineType.HISTORICAL_MEAN in baseline_types
    assert SimpleBaselineType.PERSISTENCE in baseline_types
    assert all(b.beats_baseline for b in pub.baseline_comparisons)
    assert len(pub.known_failure_domains) == 1
    assert pub.known_failure_domains[0].domain_id == "fd-1"


def test_benchmark_includes_calibration_and_sensitivity_summaries() -> None:
    held_out = _held_out_obs()
    cal_obs = [
        ObservationRecord(
            record_id="c1", observed_outputs={"demand": 10.0}, split=DatasetSplit.CALIBRATION
        ),
        ObservationRecord(
            record_id="c2", observed_outputs={"demand": 20.0}, split=DatasetSplit.CALIBRATION
        ),
    ]
    cal_report = CalibrationValidator().evaluate(
        model_id="m1",
        model_version="1.0.0",
        records=cal_obs + held_out,
        predictions={
            "c1": {"demand": 10.0},
            "c2": {"demand": 20.0},
            "h1": {"demand": 10.0},
            "h2": {"demand": 20.0},
            "h3": {"demand": 30.0},
        },
        parameters=[
            ParameterEstimate(name="alpha", point_estimate=0.5, lower_bound=0.0, upper_bound=1.0)
        ],
        tolerance=0.2,
    )
    sens_report = SensitivityAnalyzer().analyze(
        analysis_id="sens-1",
        baseline_model_id="m1",
        baseline_inputs={"alpha": 0.5},
        evaluator=lambda inputs, _choices: {"demand": 20.0 * (inputs["alpha"] / 0.5)},
        parameter_uncertainties=[
            ParameterUncertaintySpec(
                parameter="alpha",
                nominal_value=0.5,
                low_value=0.3,
                high_value=0.7,
            )
        ],
    )

    pub = AftermathBenchmarkRunner().evaluate(
        model_id="m1",
        model_version="1.0.0",
        held_out_observations=held_out,
        model_predictions={
            "h1": {"demand": 10.0},
            "h2": {"demand": 20.0},
            "h3": {"demand": 30.0},
        },
        calibration_report=cal_report,
        sensitivity_report=sens_report,
        custom_baselines={
            "constant_zero": {
                "h1": {"demand": 0.0},
                "h2": {"demand": 0.0},
                "h3": {"demand": 0.0},
            }
        },
    )

    assert pub.calibration_summary["status"] == "validated"
    assert pub.calibration_summary["parameter_count"] == 1
    assert pub.sensitivity_summary["parameter_count"] == 1
    assert "param:alpha" in pub.sensitivity_summary["dominant_assumptions"]
    assert any(b.baseline_name == "constant_zero" for b in pub.baseline_comparisons)


def test_benchmark_rejects_empty_held_out() -> None:
    with pytest.raises(ValueError, match="held_out_observations must not be empty"):
        AftermathBenchmarkRunner().evaluate(
            model_id="m1",
            model_version="1.0.0",
            held_out_observations=[],
            model_predictions={},
        )
