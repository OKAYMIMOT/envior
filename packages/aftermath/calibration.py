"""AFTERMATH calibration and held-out validation."""

from __future__ import annotations

import math
from enum import Enum

from pydantic import BaseModel, Field, model_validator


class DatasetSplit(str, Enum):
    """Dataset partition for calibration vs held-out validation."""

    CALIBRATION = "calibration"
    VALIDATION = "validation"


class ValidationStatus(str, Enum):
    """Validation status of a simulation model."""

    UNVALIDATED = "unvalidated"
    CALIBRATED_ONLY = "calibrated_only"
    VALIDATED = "validated"
    FAILED_VALIDATION = "failed_validation"


class ObservationRecord(BaseModel):
    """Single observed data point assigned to a dataset split."""

    record_id: str
    split: DatasetSplit
    inputs: dict[str, float] = Field(default_factory=dict)
    observed_outputs: dict[str, float]
    timestamp: str | None = None


class ParameterEstimate(BaseModel):
    """Calibrated parameter with uncertainty bounds."""

    name: str
    point_estimate: float
    lower_bound: float
    upper_bound: float
    uncertainty_std: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def _check_bounds(self) -> ParameterEstimate:
        if not (self.lower_bound <= self.point_estimate <= self.upper_bound):
            raise ValueError(
                f"Parameter '{self.name}' point_estimate ({self.point_estimate}) "
                f"must lie within [{self.lower_bound}, {self.upper_bound}]"
            )
        return self


class FitMetrics(BaseModel):
    """Model fit summary on a specific dataset split."""

    split: DatasetSplit
    sample_count: int = Field(ge=1)
    mae: float = Field(ge=0.0)
    rmse: float = Field(ge=0.0)
    max_abs_error: float = Field(ge=0.0)
    within_tolerance: bool


class DomainLimit(BaseModel):
    """Documented domain validity boundary for a model input or output."""

    variable: str
    min_value: float | None = None
    max_value: float | None = None
    description: str = ""


class CalibrationBlockedError(ValueError):
    """Raised when poor or missing calibration blocks predictive claims."""


class CalibrationValidationReport(BaseModel):
    """Calibration and held-out validation report for a model."""

    model_id: str
    model_version: str
    status: ValidationStatus
    parameters: list[ParameterEstimate] = Field(default_factory=list)
    calibration_fit: FitMetrics | None = None
    validation_fit: FitMetrics | None = None
    tolerance: float = Field(gt=0.0)
    domain_limits: list[DomainLimit] = Field(default_factory=list)
    is_calibrated: bool = False
    predictive_claims_allowed: bool = False
    calibration_badge: str = "UNCALIBRATED"
    notes: list[str] = Field(default_factory=list)

    def require_predictive_claims_allowed(self) -> None:
        """Raise CalibrationBlockedError if predictive claims are blocked."""
        if not self.predictive_claims_allowed:
            raise CalibrationBlockedError(
                f"Predictive claims blocked for {self.model_id}@{self.model_version}: "
                f"status={self.status.value}, badge={self.calibration_badge}."
            )


class CalibrationValidator:
    """Separates calibration from held-out validation and tracks model fit."""

    @staticmethod
    def split_dataset(
        records: list[ObservationRecord],
    ) -> tuple[list[ObservationRecord], list[ObservationRecord]]:
        """Separate calibration records from held-out validation records.

        Raises ValueError if any record_id appears in both splits (data leakage).
        """
        calibration: list[ObservationRecord] = []
        validation: list[ObservationRecord] = []
        cal_ids: set[str] = set()
        val_ids: set[str] = set()

        for record in records:
            if record.split == DatasetSplit.CALIBRATION:
                if record.record_id in val_ids:
                    raise ValueError(
                        f"Data leakage detected: record_id '{record.record_id}' "
                        "appears in both calibration and validation splits"
                    )
                cal_ids.add(record.record_id)
                calibration.append(record)
            else:
                if record.record_id in cal_ids:
                    raise ValueError(
                        f"Data leakage detected: record_id '{record.record_id}' "
                        "appears in both calibration and validation splits"
                    )
                val_ids.add(record.record_id)
                validation.append(record)

        return calibration, validation

    @staticmethod
    def compute_fit_metrics(
        records: list[ObservationRecord],
        predictions: dict[str, dict[str, float]],
        split: DatasetSplit,
        tolerance: float,
    ) -> FitMetrics:
        """Compute MAE, RMSE, and max absolute error for a dataset split."""
        if not records:
            raise ValueError(f"Cannot compute fit metrics for empty {split.value} split")

        abs_errors: list[float] = []
        sq_errors: list[float] = []

        for record in records:
            if record.split != split:
                raise ValueError(
                    f"Record '{record.record_id}' has split '{record.split.value}', "
                    f"expected '{split.value}'"
                )
            pred_outputs = predictions.get(record.record_id)
            if pred_outputs is None:
                raise ValueError(
                    f"Missing prediction for record_id '{record.record_id}'"
                )
            for key, observed_val in record.observed_outputs.items():
                if key not in pred_outputs:
                    raise ValueError(
                        f"Missing predicted output '{key}' for record_id '{record.record_id}'"
                    )
                err = abs(pred_outputs[key] - observed_val)
                abs_errors.append(err)
                sq_errors.append(err * err)

        if not abs_errors:
            raise ValueError(f"No observed outputs found in {split.value} split")

        n = len(abs_errors)
        mae = sum(abs_errors) / n
        rmse = math.sqrt(sum(sq_errors) / n)
        max_abs = max(abs_errors)

        return FitMetrics(
            split=split,
            sample_count=len(records),
            mae=mae,
            rmse=rmse,
            max_abs_error=max_abs,
            within_tolerance=max_abs <= tolerance,
        )

    def evaluate(
        self,
        model_id: str,
        model_version: str,
        records: list[ObservationRecord],
        predictions: dict[str, dict[str, float]],
        parameters: list[ParameterEstimate],
        tolerance: float,
        domain_limits: list[DomainLimit] | None = None,
    ) -> CalibrationValidationReport:
        """Evaluate calibration and held-out validation fit.

        Acceptance rule: No model is labelled validated on its calibration set alone.
        """
        calibration_records, validation_records = self.split_dataset(records)

        calibration_fit = (
            self.compute_fit_metrics(
                calibration_records, predictions, DatasetSplit.CALIBRATION, tolerance
            )
            if calibration_records
            else None
        )
        validation_fit = (
            self.compute_fit_metrics(
                validation_records, predictions, DatasetSplit.VALIDATION, tolerance
            )
            if validation_records
            else None
        )

        notes: list[str] = []
        is_calibrated = calibration_fit is not None and len(parameters) > 0
        predictive_claims_allowed = False
        calibration_badge = "UNCALIBRATED"

        if not is_calibrated:
            notes.append("UNCALIBRATED: Model has not been calibrated against observed data.")

        if validation_fit is None:
            if calibration_fit is not None:
                status = ValidationStatus.CALIBRATED_ONLY
                calibration_badge = "CALIBRATED_ONLY" if is_calibrated else "UNCALIBRATED"
                notes.append(
                    "Model cannot be labelled validated on its calibration set alone; "
                    "held-out validation data is required."
                )
            else:
                status = ValidationStatus.UNVALIDATED
                calibration_badge = "UNCALIBRATED"
                notes.append("No calibration or validation data provided.")
        elif validation_fit.within_tolerance and (
            calibration_fit is None or calibration_fit.within_tolerance
        ):
            status = ValidationStatus.VALIDATED
            if is_calibrated:
                predictive_claims_allowed = True
                calibration_badge = "VALIDATED"
            else:
                calibration_badge = "UNCALIBRATED"
                notes.append("Predictive claims blocked: model is uncalibrated.")
        else:
            status = ValidationStatus.FAILED_VALIDATION
            calibration_badge = "POOR_CALIBRATION_BLOCKED"
            notes.append(
                f"Held-out validation max_abs_error ({validation_fit.max_abs_error:.4f}) "
                f"exceeded tolerance ({tolerance:.4f}); predictive claims blocked."
            )

        return CalibrationValidationReport(
            model_id=model_id,
            model_version=model_version,
            status=status,
            parameters=parameters,
            calibration_fit=calibration_fit,
            validation_fit=validation_fit,
            tolerance=tolerance,
            domain_limits=domain_limits or [],
            is_calibrated=is_calibrated,
            predictive_claims_allowed=predictive_claims_allowed,
            calibration_badge=calibration_badge,
            notes=notes,
        )
