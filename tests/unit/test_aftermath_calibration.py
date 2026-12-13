"""Unit tests for AFTERMATH calibration and held-out validation (PR 6.3)."""

from __future__ import annotations

import pytest

from packages.aftermath import (
    CalibrationBlockedError,
    CalibrationValidator,
    DatasetSplit,
    DomainLimit,
    ObservationRecord,
    ParameterEstimate,
    ValidationStatus,
)


def _sample_parameters() -> list[ParameterEstimate]:
    return [
        ParameterEstimate(
            name="decay_rate",
            point_estimate=0.25,
            lower_bound=0.15,
            upper_bound=0.35,
            uncertainty_std=0.05,
        )
    ]


def test_calibration_only_cannot_be_validated() -> None:
    validator = CalibrationValidator()
    records = [
        ObservationRecord(
            record_id="cal-1",
            split=DatasetSplit.CALIBRATION,
            observed_outputs={"throughput": 100.0},
        ),
        ObservationRecord(
            record_id="cal-2",
            split=DatasetSplit.CALIBRATION,
            observed_outputs={"throughput": 110.0},
        ),
    ]
    predictions = {
        "cal-1": {"throughput": 100.0},
        "cal-2": {"throughput": 110.0},
    }

    report = validator.evaluate(
        model_id="supply-chain-v1",
        model_version="1.0.0",
        records=records,
        predictions=predictions,
        parameters=_sample_parameters(),
        tolerance=5.0,
    )

    assert report.status == ValidationStatus.CALIBRATED_ONLY
    assert report.calibration_fit is not None
    assert report.calibration_fit.within_tolerance is True
    assert report.validation_fit is None
    assert any("calibration set alone" in note for note in report.notes)


def test_held_out_validation_passes_within_tolerance() -> None:
    validator = CalibrationValidator()
    records = [
        ObservationRecord(
            record_id="cal-1",
            split=DatasetSplit.CALIBRATION,
            observed_outputs={"throughput": 100.0},
        ),
        ObservationRecord(
            record_id="val-1",
            split=DatasetSplit.VALIDATION,
            observed_outputs={"throughput": 120.0},
        ),
        ObservationRecord(
            record_id="val-2",
            split=DatasetSplit.VALIDATION,
            observed_outputs={"throughput": 130.0},
        ),
    ]
    predictions = {
        "cal-1": {"throughput": 101.0},
        "val-1": {"throughput": 122.0},
        "val-2": {"throughput": 128.0},
    }

    report = validator.evaluate(
        model_id="supply-chain-v1",
        model_version="1.0.0",
        records=records,
        predictions=predictions,
        parameters=_sample_parameters(),
        tolerance=3.0,
    )

    assert report.status == ValidationStatus.VALIDATED
    assert report.calibration_fit is not None
    assert report.validation_fit is not None
    assert report.validation_fit.sample_count == 2
    assert report.validation_fit.mae == pytest.approx(2.0)
    assert report.validation_fit.rmse == pytest.approx(2.0)
    assert report.validation_fit.max_abs_error == pytest.approx(2.0)
    assert report.validation_fit.within_tolerance is True


def test_held_out_validation_fails_when_over_tolerance() -> None:
    validator = CalibrationValidator()
    records = [
        ObservationRecord(
            record_id="cal-1",
            split=DatasetSplit.CALIBRATION,
            observed_outputs={"throughput": 100.0},
        ),
        ObservationRecord(
            record_id="val-1",
            split=DatasetSplit.VALIDATION,
            observed_outputs={"throughput": 120.0},
        ),
    ]
    predictions = {
        "cal-1": {"throughput": 100.0},
        "val-1": {"throughput": 130.0},
    }

    report = validator.evaluate(
        model_id="supply-chain-v1",
        model_version="1.0.0",
        records=records,
        predictions=predictions,
        parameters=_sample_parameters(),
        tolerance=5.0,
    )

    assert report.status == ValidationStatus.FAILED_VALIDATION
    assert report.calibration_fit is not None
    assert report.calibration_fit.within_tolerance is True
    assert report.validation_fit is not None
    assert report.validation_fit.within_tolerance is False


def test_data_leakage_raises_value_error() -> None:
    validator = CalibrationValidator()
    records = [
        ObservationRecord(
            record_id="dup-1",
            split=DatasetSplit.CALIBRATION,
            observed_outputs={"throughput": 100.0},
        ),
        ObservationRecord(
            record_id="dup-1",
            split=DatasetSplit.VALIDATION,
            observed_outputs={"throughput": 100.0},
        ),
    ]

    with pytest.raises(ValueError, match="Data leakage"):
        validator.split_dataset(records)


def test_parameter_estimate_rejects_out_of_bounds_point() -> None:
    with pytest.raises(ValueError, match="must lie within"):
        ParameterEstimate(
            name="decay_rate",
            point_estimate=0.5,
            lower_bound=0.1,
            upper_bound=0.3,
        )


def test_uncalibrated_model_is_visibly_marked_and_blocks_claims() -> None:
    validator = CalibrationValidator()
    report = validator.evaluate(
        model_id="m-uncal",
        model_version="0.1.0",
        records=[],
        predictions={},
        parameters=[],
        tolerance=5.0,
    )

    assert report.is_calibrated is False
    assert report.calibration_badge == "UNCALIBRATED"
    assert report.predictive_claims_allowed is False
    assert any("UNCALIBRATED" in note for note in report.notes)
    with pytest.raises(CalibrationBlockedError, match="Predictive claims blocked"):
        report.require_predictive_claims_allowed()


def test_poor_calibration_blocks_predictive_claims_and_records_domain_limits() -> None:
    validator = CalibrationValidator()
    records = [
        ObservationRecord(
            record_id="cal-1",
            split=DatasetSplit.CALIBRATION,
            observed_outputs={"throughput": 100.0},
        ),
        ObservationRecord(
            record_id="val-1",
            split=DatasetSplit.VALIDATION,
            observed_outputs={"throughput": 100.0},
        ),
    ]
    predictions = {
        "cal-1": {"throughput": 101.0},
        "val-1": {"throughput": 125.0},
    }
    limits = [
        DomainLimit(
            variable="concurrency",
            min_value=1.0,
            max_value=64.0,
            description="Tested only up to 64 concurrent workers",
        )
    ]

    report = validator.evaluate(
        model_id="m-poor",
        model_version="1.0.0",
        records=records,
        predictions=predictions,
        parameters=_sample_parameters(),
        tolerance=5.0,
        domain_limits=limits,
    )

    assert report.status == ValidationStatus.FAILED_VALIDATION
    assert report.calibration_badge == "POOR_CALIBRATION_BLOCKED"
    assert report.predictive_claims_allowed is False
    assert len(report.domain_limits) == 1
    assert report.domain_limits[0].variable == "concurrency"
    with pytest.raises(CalibrationBlockedError, match="POOR_CALIBRATION_BLOCKED"):
        report.require_predictive_claims_allowed()
