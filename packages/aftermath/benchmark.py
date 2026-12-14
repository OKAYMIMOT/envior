"""PR 6.7 — AFTERMATH benchmark against held-out historical data and simple baselines."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.aftermath.calibration import (
    CalibrationValidationReport,
    CalibrationValidator,
    DatasetSplit,
    FitMetrics,
    ObservationRecord,
)
from packages.aftermath.sensitivity import SensitivityAnalysisReport


class SimpleBaselineType(StrEnum):
    """Supported simple baseline strategies for benchmark comparison."""

    HISTORICAL_MEAN = "historical_mean"
    PERSISTENCE = "persistence"
    CUSTOM = "custom"


class BaselineBenchmarkResult(BaseModel):
    """Comparison of the AFTERMATH model against a single simple baseline."""

    baseline_name: str = Field(..., min_length=1)
    baseline_type: SimpleBaselineType
    fit_metrics: FitMetrics
    beats_baseline: bool
    rmse_improvement: float


class FailureDomain(BaseModel):
    """Documented failure domain or boundary where the model is unreliable."""

    domain_id: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    trigger_condition: str = Field(..., min_length=1)
    severity: str = Field(default="medium", min_length=1)
    mitigation: str = ""


class BenchmarkPublication(BaseModel):
    """Published AFTERMATH benchmark report with calibration, error, and failure domains."""

    model_id: str = Field(..., min_length=1)
    model_version: str = Field(..., min_length=1)
    held_out_sample_count: int = Field(..., ge=1)
    calibration_summary: dict[str, Any] = Field(default_factory=dict)
    prediction_error: FitMetrics
    baseline_comparisons: list[BaselineBenchmarkResult] = Field(default_factory=list)
    sensitivity_summary: dict[str, Any] = Field(default_factory=dict)
    known_failure_domains: list[FailureDomain] = Field(default_factory=list)
    published_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AftermathBenchmarkRunner:
    """Evaluates an AFTERMATH model against held-out historical data and simple baselines."""

    def evaluate(
        self,
        *,
        model_id: str,
        model_version: str,
        held_out_observations: list[ObservationRecord],
        model_predictions: dict[str, dict[str, float]],
        calibration_report: CalibrationValidationReport | None = None,
        sensitivity_report: SensitivityAnalysisReport | None = None,
        training_observations: list[ObservationRecord] | None = None,
        custom_baselines: dict[str, dict[str, dict[str, float]]] | None = None,
        known_failure_domains: list[FailureDomain] | None = None,
        tolerance: float = 0.2,
    ) -> BenchmarkPublication:
        """Run held-out evaluation, compare against simple baselines, and publish benchmark."""
        if not held_out_observations:
            raise ValueError("held_out_observations must not be empty")

        prediction_error = CalibrationValidator.compute_fit_metrics(
            held_out_observations, model_predictions, DatasetSplit.VALIDATION, tolerance
        )

        baseline_comparisons: list[BaselineBenchmarkResult] = []

        # 1. Historical mean baseline (per output key)
        mean_source = training_observations if training_observations else held_out_observations
        output_keys = {k for obs in mean_source for k in obs.observed_outputs}
        mean_by_key = {
            k: sum(obs.observed_outputs[k] for obs in mean_source if k in obs.observed_outputs)
            / max(1, sum(1 for obs in mean_source if k in obs.observed_outputs))
            for k in output_keys
        }
        mean_preds = {
            obs.record_id: {k: mean_by_key.get(k, 0.0) for k in obs.observed_outputs}
            for obs in held_out_observations
        }
        mean_metrics = CalibrationValidator.compute_fit_metrics(
            held_out_observations, mean_preds, DatasetSplit.VALIDATION, tolerance
        )
        baseline_comparisons.append(
            BaselineBenchmarkResult(
                baseline_name="historical_mean",
                baseline_type=SimpleBaselineType.HISTORICAL_MEAN,
                fit_metrics=mean_metrics,
                beats_baseline=prediction_error.rmse <= mean_metrics.rmse,
                rmse_improvement=round(mean_metrics.rmse - prediction_error.rmse, 6),
            )
        )

        # 2. Persistence baseline (previous observation)
        if len(held_out_observations) >= 2:
            persist_preds: dict[str, dict[str, float]] = {}
            for idx, obs in enumerate(held_out_observations):
                prev_outputs = (
                    held_out_observations[idx - 1].observed_outputs
                    if idx > 0
                    else obs.observed_outputs
                )
                persist_preds[obs.record_id] = {
                    k: prev_outputs.get(k, obs.observed_outputs[k]) for k in obs.observed_outputs
                }
            persist_metrics = CalibrationValidator.compute_fit_metrics(
                held_out_observations, persist_preds, DatasetSplit.VALIDATION, tolerance
            )
            baseline_comparisons.append(
                BaselineBenchmarkResult(
                    baseline_name="persistence",
                    baseline_type=SimpleBaselineType.PERSISTENCE,
                    fit_metrics=persist_metrics,
                    beats_baseline=prediction_error.rmse <= persist_metrics.rmse,
                    rmse_improvement=round(persist_metrics.rmse - prediction_error.rmse, 6),
                )
            )

        # 3. Custom baselines
        for name, preds in (custom_baselines or {}).items():
            custom_metrics = CalibrationValidator.compute_fit_metrics(
                held_out_observations, preds, DatasetSplit.VALIDATION, tolerance
            )
            baseline_comparisons.append(
                BaselineBenchmarkResult(
                    baseline_name=name,
                    baseline_type=SimpleBaselineType.CUSTOM,
                    fit_metrics=custom_metrics,
                    beats_baseline=prediction_error.rmse <= custom_metrics.rmse,
                    rmse_improvement=round(custom_metrics.rmse - prediction_error.rmse, 6),
                )
            )

        calibration_summary: dict[str, Any] = {}
        if calibration_report is not None:
            calibration_summary = {
                "status": calibration_report.status.value,
                "calibration_rmse": (
                    calibration_report.calibration_fit.rmse
                    if calibration_report.calibration_fit is not None
                    else None
                ),
                "validation_rmse": (
                    calibration_report.validation_fit.rmse
                    if calibration_report.validation_fit is not None
                    else None
                ),
                "parameter_count": len(calibration_report.parameters),
            }

        sensitivity_summary: dict[str, Any] = {}
        if sensitivity_report is not None:
            sensitivity_summary = {
                "dominant_assumptions": list(sensitivity_report.dominant_assumptions),
                "parameter_count": len(sensitivity_report.parameter_sensitivities),
                "structural_count": len(sensitivity_report.structural_sensitivities),
            }

        return BenchmarkPublication(
            model_id=model_id,
            model_version=model_version,
            held_out_sample_count=len(held_out_observations),
            calibration_summary=calibration_summary,
            prediction_error=prediction_error,
            baseline_comparisons=baseline_comparisons,
            sensitivity_summary=sensitivity_summary,
            known_failure_domains=list(known_failure_domains or []),
        )
