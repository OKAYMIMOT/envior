"""Experiment Lab models and service for PR 18.6.

Manages isolated tests, benchmarks, comparisons, and controlled experiments
with explicit provenance, uncertainty, and inspectable lifecycle controls.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ExperimentKind(str, Enum):
    """Supported experiment types in the Experiment Lab."""

    ISOLATED_TEST = "isolated_test"
    BENCHMARK = "benchmark"
    COMPARISON = "comparison"
    CONTROLLED_EXPERIMENT = "controlled_experiment"


class ExperimentStatus(str, Enum):
    """Lifecycle status of an experiment."""

    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class MetricSample(BaseModel):
    """Measured metric for an experiment variant."""

    name: str
    value: float
    unit: str = ""
    baseline_value: Optional[float] = None
    uncertainty: Optional[float] = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExperimentVariant(BaseModel):
    """A single variant or arm evaluated in an experiment."""

    variant_id: str
    name: str
    description: str = ""
    parameters: Dict[str, Any] = Field(default_factory=dict)
    metrics: List[MetricSample] = Field(default_factory=list)
    passed: Optional[bool] = None
    error_message: Optional[str] = None


class ExperimentComparison(BaseModel):
    """Comparison summary between two variants of an experiment."""

    experiment_id: str
    baseline_variant_id: str
    candidate_variant_id: str
    metric_deltas: Dict[str, float] = Field(default_factory=dict)
    winner_variant_id: Optional[str] = None
    notes: str = ""


class ExperimentRecord(BaseModel):
    """Full record for an isolated test, benchmark, or controlled experiment."""

    experiment_id: str
    title: str
    kind: ExperimentKind
    status: ExperimentStatus = ExperimentStatus.PENDING
    hypothesis: str = ""
    sandbox_id: Optional[str] = None
    provenance_ref: Optional[str] = None
    variants: List[ExperimentVariant] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExperimentLabService:
    """In-memory service for creating, controlling, and comparing experiments."""

    def __init__(self) -> None:
        self._experiments: Dict[str, ExperimentRecord] = {}

    def create_experiment(
        self,
        experiment_id: str,
        title: str,
        kind: ExperimentKind,
        hypothesis: str = "",
        provenance_ref: Optional[str] = None,
        variants: Optional[List[ExperimentVariant]] = None,
    ) -> ExperimentRecord:
        if experiment_id in self._experiments:
            raise ValueError(f"Experiment '{experiment_id}' already exists")
        record = ExperimentRecord(
            experiment_id=experiment_id,
            title=title,
            kind=kind,
            hypothesis=hypothesis,
            provenance_ref=provenance_ref,
            variants=list(variants or []),
        )
        self._experiments[experiment_id] = record
        return record

    def get_experiment(self, experiment_id: str) -> Optional[ExperimentRecord]:
        return self._experiments.get(experiment_id)

    def list_experiments(
        self,
        kind: Optional[ExperimentKind] = None,
        status: Optional[ExperimentStatus] = None,
    ) -> List[ExperimentRecord]:
        results = list(self._experiments.values())
        if kind is not None:
            results = [exp for exp in results if exp.kind == kind]
        if status is not None:
            results = [exp for exp in results if exp.status == status]
        return results

    def _require(self, experiment_id: str) -> ExperimentRecord:
        record = self._experiments.get(experiment_id)
        if record is None:
            raise KeyError(f"Experiment '{experiment_id}' not found")
        return record

    def start_experiment(
        self, experiment_id: str, sandbox_id: Optional[str] = None
    ) -> ExperimentRecord:
        record = self._require(experiment_id)
        if record.status not in (ExperimentStatus.PENDING, ExperimentStatus.PAUSED):
            raise ValueError(f"Cannot start experiment in status '{record.status.value}'")
        record.status = ExperimentStatus.RUNNING
        if sandbox_id is not None:
            record.sandbox_id = sandbox_id
        record.updated_at = datetime.now(timezone.utc)
        return record

    def pause_experiment(self, experiment_id: str) -> ExperimentRecord:
        record = self._require(experiment_id)
        if record.status != ExperimentStatus.RUNNING:
            raise ValueError(f"Cannot pause experiment in status '{record.status.value}'")
        record.status = ExperimentStatus.PAUSED
        record.updated_at = datetime.now(timezone.utc)
        return record

    def resume_experiment(self, experiment_id: str) -> ExperimentRecord:
        record = self._require(experiment_id)
        if record.status != ExperimentStatus.PAUSED:
            raise ValueError(f"Cannot resume experiment in status '{record.status.value}'")
        record.status = ExperimentStatus.RUNNING
        record.updated_at = datetime.now(timezone.utc)
        return record

    def cancel_experiment(self, experiment_id: str) -> ExperimentRecord:
        record = self._require(experiment_id)
        if record.status in (ExperimentStatus.COMPLETED, ExperimentStatus.CANCELLED):
            raise ValueError(f"Cannot cancel experiment in status '{record.status.value}'")
        record.status = ExperimentStatus.CANCELLED
        record.updated_at = datetime.now(timezone.utc)
        return record

    def complete_experiment(
        self, experiment_id: str, failed: bool = False
    ) -> ExperimentRecord:
        record = self._require(experiment_id)
        if record.status != ExperimentStatus.RUNNING:
            raise ValueError(f"Cannot complete experiment in status '{record.status.value}'")
        record.status = ExperimentStatus.FAILED if failed else ExperimentStatus.COMPLETED
        record.updated_at = datetime.now(timezone.utc)
        return record

    def record_variant_result(
        self,
        experiment_id: str,
        variant_id: str,
        metrics: List[MetricSample],
        passed: Optional[bool] = None,
        error_message: Optional[str] = None,
    ) -> ExperimentRecord:
        record = self._require(experiment_id)
        for variant in record.variants:
            if variant.variant_id == variant_id:
                variant.metrics.extend(metrics)
                variant.passed = passed
                variant.error_message = error_message
                record.updated_at = datetime.now(timezone.utc)
                return record
        raise KeyError(f"Variant '{variant_id}' not found in experiment '{experiment_id}'")

    def compare_variants(
        self,
        experiment_id: str,
        baseline_variant_id: str,
        candidate_variant_id: str,
        higher_is_better: bool = True,
    ) -> ExperimentComparison:
        record = self._require(experiment_id)
        variants_by_id = {v.variant_id: v for v in record.variants}
        baseline = variants_by_id.get(baseline_variant_id)
        candidate = variants_by_id.get(candidate_variant_id)
        if baseline is None or candidate is None:
            raise KeyError("Both baseline and candidate variants must exist")

        baseline_metrics = {m.name: m.value for m in baseline.metrics}
        candidate_metrics = {m.name: m.value for m in candidate.metrics}
        deltas: Dict[str, float] = {}
        candidate_wins = 0
        baseline_wins = 0

        for name, base_val in baseline_metrics.items():
            if name in candidate_metrics:
                delta = candidate_metrics[name] - base_val
                deltas[name] = delta
                if delta > 0:
                    if higher_is_better:
                        candidate_wins += 1
                    else:
                        baseline_wins += 1
                elif delta < 0:
                    if higher_is_better:
                        baseline_wins += 1
                    else:
                        candidate_wins += 1

        winner: Optional[str] = None
        if candidate_wins > baseline_wins:
            winner = candidate_variant_id
        elif baseline_wins > candidate_wins:
            winner = baseline_variant_id

        return ExperimentComparison(
            experiment_id=experiment_id,
            baseline_variant_id=baseline_variant_id,
            candidate_variant_id=candidate_variant_id,
            metric_deltas=deltas,
            winner_variant_id=winner,
        )
