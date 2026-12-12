"""Measurement framework for Discovery Core (PR 1.12).

Provides metric definitions (units, aggregation rules, uncertainty methods,
dimensions), baselines, pre-registered success criteria with versioned
immutability, subgroup measurement recording, and baseline comparison.
"""

from __future__ import annotations

import math
import statistics
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from packages.discovery_core.errors import DiscoveryServiceError

ALLOWED_AGGREGATION_RULES = frozenset(
    {"mean", "median", "sum", "min", "max", "p95", "p99", "rate"}
)
ALLOWED_UNCERTAINTY_METHODS = frozenset(
    {"ci95", "stddev", "iqr", "stderr", "none"}
)
ALLOWED_TARGET_OPERATORS = frozenset(
    {"gt", "gte", "lt", "lte", "eq", "delta_pct_gte", "delta_pct_lte"}
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


def aggregate_values(values: list[float], rule: str) -> float:
    """Aggregate numeric observations using the declared aggregation rule."""
    if not values:
        raise DiscoveryServiceError(
            code="invalid_request",
            message="At least one observation value is required for aggregation.",
            status_code=400,
        )
    if rule == "mean":
        return float(statistics.fmean(values))
    if rule == "median":
        return float(statistics.median(values))
    if rule == "sum":
        return float(sum(values))
    if rule == "min":
        return float(min(values))
    if rule == "max":
        return float(max(values))
    if rule == "p95":
        return float(_percentile(sorted(values), 95.0))
    if rule == "p99":
        return float(_percentile(sorted(values), 99.0))
    if rule == "rate":
        return float(statistics.fmean(values))
    raise DiscoveryServiceError(
        code="invalid_request",
        message=f"Unsupported aggregation rule: {rule}",
        status_code=400,
    )


def compute_uncertainty(values: list[float], method: str) -> float | None:
    """Compute uncertainty according to the declared uncertainty method."""
    if method == "none" or len(values) < 2:
        return None if method == "none" else 0.0
    if method == "stddev":
        return float(statistics.stdev(values))
    if method == "stderr":
        return float(statistics.stdev(values) / math.sqrt(len(values)))
    if method == "ci95":
        se = statistics.stdev(values) / math.sqrt(len(values))
        return float(1.96 * se)
    if method == "iqr":
        s = sorted(values)
        return float(_percentile(s, 75.0) - _percentile(s, 25.0))
    raise DiscoveryServiceError(
        code="invalid_request",
        message=f"Unsupported uncertainty method: {method}",
        status_code=400,
    )


@dataclass
class MetricDefinition:
    metric_id: str
    version: int
    name: str
    unit: str
    aggregation_rule: str
    uncertainty_method: str
    dimensions: list[str] = field(default_factory=list)
    description: str = ""
    created_at: datetime = field(default_factory=_utcnow)
    created_by: str = "system"

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "version": self.version,
            "name": self.name,
            "unit": self.unit,
            "aggregation_rule": self.aggregation_rule,
            "uncertainty_method": self.uncertainty_method,
            "dimensions": list(self.dimensions),
            "description": self.description,
            "created_at": self.created_at.isoformat(),
            "created_by": self.created_by,
        }


@dataclass
class Baseline:
    baseline_id: str
    metric_id: str
    metric_version: int
    value: float
    uncertainty: float | None = None
    dimensions: dict[str, str] = field(default_factory=dict)
    label: str = "default"
    created_at: datetime = field(default_factory=_utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_id": self.baseline_id,
            "metric_id": self.metric_id,
            "metric_version": self.metric_version,
            "value": self.value,
            "uncertainty": self.uncertainty,
            "dimensions": dict(self.dimensions),
            "label": self.label,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class SuccessCriteria:
    criteria_id: str
    experiment_id: str
    metric_id: str
    metric_version: int
    baseline_id: str
    target_operator: str
    target_value: float
    version: int = 1
    locked: bool = True
    created_at: datetime = field(default_factory=_utcnow)
    created_by: str = "system"

    def to_dict(self) -> dict[str, Any]:
        return {
            "criteria_id": self.criteria_id,
            "experiment_id": self.experiment_id,
            "metric_id": self.metric_id,
            "metric_version": self.metric_version,
            "baseline_id": self.baseline_id,
            "target_operator": self.target_operator,
            "target_value": self.target_value,
            "version": self.version,
            "locked": self.locked,
            "created_at": self.created_at.isoformat(),
            "created_by": self.created_by,
        }


@dataclass
class MeasurementRecord:
    measurement_id: str
    experiment_id: str
    metric_id: str
    metric_version: int
    aggregated_value: float
    uncertainty: float | None = None
    sample_size: int = 1
    dimensions: dict[str, str] = field(default_factory=dict)
    recorded_at: datetime = field(default_factory=_utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "measurement_id": self.measurement_id,
            "experiment_id": self.experiment_id,
            "metric_id": self.metric_id,
            "metric_version": self.metric_version,
            "aggregated_value": self.aggregated_value,
            "uncertainty": self.uncertainty,
            "sample_size": self.sample_size,
            "dimensions": dict(self.dimensions),
            "recorded_at": self.recorded_at.isoformat(),
        }


class MeasurementStore:
    """In-memory store for versioned metrics, baselines, success criteria, and measurements."""

    def __init__(self) -> None:
        self._metrics: dict[str, list[MetricDefinition]] = {}
        self._baselines: dict[str, Baseline] = {}
        self._criteria: dict[str, list[SuccessCriteria]] = {}
        self._measurements: list[MeasurementRecord] = []

    def register_metric(
        self,
        *,
        name: str,
        unit: str,
        aggregation_rule: str,
        uncertainty_method: str = "ci95",
        dimensions: list[str] | None = None,
        description: str = "",
        created_by: str = "system",
        metric_id: str | None = None,
    ) -> MetricDefinition:
        if aggregation_rule not in ALLOWED_AGGREGATION_RULES:
            raise DiscoveryServiceError(
                code="invalid_request",
                message=f"Unsupported aggregation rule: {aggregation_rule}",
                status_code=400,
            )
        if uncertainty_method not in ALLOWED_UNCERTAINTY_METHODS:
            raise DiscoveryServiceError(
                code="invalid_request",
                message=f"Unsupported uncertainty method: {uncertainty_method}",
                status_code=400,
            )
        mid = metric_id or _new_id("met")
        versions = self._metrics.setdefault(mid, [])
        next_version = len(versions) + 1
        metric = MetricDefinition(
            metric_id=mid,
            version=next_version,
            name=name,
            unit=unit,
            aggregation_rule=aggregation_rule,
            uncertainty_method=uncertainty_method,
            dimensions=list(dimensions or []),
            description=description,
            created_by=created_by,
        )
        versions.append(metric)
        return metric

    def get_metric(
        self, metric_id: str, version: int | None = None
    ) -> MetricDefinition:
        versions = self._metrics.get(metric_id)
        if not versions:
            raise DiscoveryServiceError(
                code="not_found",
                message=f"Metric '{metric_id}' not found.",
                status_code=404,
            )
        if version is None:
            return versions[-1]
        for m in versions:
            if m.version == version:
                return m
        raise DiscoveryServiceError(
            code="not_found",
            message=f"Metric '{metric_id}' version {version} not found.",
            status_code=404,
        )

    def create_baseline(
        self,
        *,
        metric_id: str,
        metric_version: int,
        value: float,
        uncertainty: float | None = None,
        dimensions: dict[str, str] | None = None,
        label: str = "default",
    ) -> Baseline:
        metric = self.get_metric(metric_id, metric_version)
        dims = dict(dimensions or {})
        unknown_dims = set(dims.keys()) - set(metric.dimensions)
        if unknown_dims:
            raise DiscoveryServiceError(
                code="invalid_request",
                message=f"Undeclared dimensions for metric '{metric_id}': {sorted(unknown_dims)}",
                status_code=400,
            )
        baseline = Baseline(
            baseline_id=_new_id("base"),
            metric_id=metric_id,
            metric_version=metric_version,
            value=float(value),
            uncertainty=uncertainty,
            dimensions=dims,
            label=label,
        )
        self._baselines[baseline.baseline_id] = baseline
        return baseline

    def get_baseline(self, baseline_id: str) -> Baseline:
        baseline = self._baselines.get(baseline_id)
        if not baseline:
            raise DiscoveryServiceError(
                code="not_found",
                message=f"Baseline '{baseline_id}' not found.",
                status_code=404,
            )
        return baseline

    def register_success_criteria(
        self,
        *,
        experiment_id: str,
        metric_id: str,
        metric_version: int,
        baseline_id: str,
        target_operator: str,
        target_value: float,
        created_by: str = "system",
        criteria_id: str | None = None,
    ) -> SuccessCriteria:
        if target_operator not in ALLOWED_TARGET_OPERATORS:
            raise DiscoveryServiceError(
                code="invalid_request",
                message=f"Unsupported target operator: {target_operator}",
                status_code=400,
            )
        self.get_metric(metric_id, metric_version)
        baseline = self.get_baseline(baseline_id)
        if baseline.metric_id != metric_id or baseline.metric_version != metric_version:
            raise DiscoveryServiceError(
                code="invalid_request",
                message="Baseline metric_id/metric_version does not match success criteria.",
                status_code=400,
            )
        cid = criteria_id or _new_id("crit")
        versions = self._criteria.setdefault(cid, [])
        next_version = len(versions) + 1
        criteria = SuccessCriteria(
            criteria_id=cid,
            experiment_id=experiment_id,
            metric_id=metric_id,
            metric_version=metric_version,
            baseline_id=baseline_id,
            target_operator=target_operator,
            target_value=float(target_value),
            version=next_version,
            locked=True,
            created_by=created_by,
        )
        versions.append(criteria)
        return criteria

    def update_success_criteria_in_place(self, criteria_id: str, **_: Any) -> None:
        """Explicitly reject post-hoc in-place mutation of pre-registered criteria."""
        if criteria_id not in self._criteria:
            raise DiscoveryServiceError(
                code="not_found",
                message=f"Success criteria '{criteria_id}' not found.",
                status_code=404,
            )
        raise DiscoveryServiceError(
            code="conflict",
            message="Pre-registered success criteria cannot be modified post-hoc without creating a new version.",
            status_code=409,
        )

    def get_success_criteria(
        self, criteria_id: str, version: int | None = None
    ) -> SuccessCriteria:
        versions = self._criteria.get(criteria_id)
        if not versions:
            raise DiscoveryServiceError(
                code="not_found",
                message=f"Success criteria '{criteria_id}' not found.",
                status_code=404,
            )
        if version is None:
            return versions[-1]
        for c in versions:
            if c.version == version:
                return c
        raise DiscoveryServiceError(
            code="not_found",
            message=f"Success criteria '{criteria_id}' version {version} not found.",
            status_code=404,
        )

    def record_measurement(
        self,
        *,
        experiment_id: str,
        metric_id: str,
        metric_version: int,
        values: list[float] | None = None,
        aggregated_value: float | None = None,
        uncertainty: float | None = None,
        dimensions: dict[str, str] | None = None,
    ) -> MeasurementRecord:
        metric = self.get_metric(metric_id, metric_version)
        dims = dict(dimensions or {})
        unknown_dims = set(dims.keys()) - set(metric.dimensions)
        if unknown_dims:
            raise DiscoveryServiceError(
                code="invalid_request",
                message=f"Undeclared dimensions for metric '{metric_id}': {sorted(unknown_dims)}",
                status_code=400,
            )
        if values is not None:
            agg = aggregate_values(values, metric.aggregation_rule)
            unc = (
                uncertainty
                if uncertainty is not None
                else compute_uncertainty(values, metric.uncertainty_method)
            )
            sample_size = len(values)
        elif aggregated_value is not None:
            agg = float(aggregated_value)
            unc = uncertainty
            sample_size = 1
        else:
            raise DiscoveryServiceError(
                code="invalid_request",
                message="Either 'values' or 'aggregated_value' must be provided.",
                status_code=400,
            )

        record = MeasurementRecord(
            measurement_id=_new_id("meas"),
            experiment_id=experiment_id,
            metric_id=metric_id,
            metric_version=metric_version,
            aggregated_value=agg,
            uncertainty=unc,
            sample_size=sample_size,
            dimensions=dims,
        )
        self._measurements.append(record)
        return record

    def list_measurements(
        self,
        *,
        experiment_id: str | None = None,
        metric_id: str | None = None,
        dimensions: dict[str, str] | None = None,
    ) -> list[MeasurementRecord]:
        results = self._measurements
        if experiment_id is not None:
            results = [r for r in results if r.experiment_id == experiment_id]
        if metric_id is not None:
            results = [r for r in results if r.metric_id == metric_id]
        if dimensions:
            results = [
                r
                for r in results
                if all(r.dimensions.get(k) == v for k, v in dimensions.items())
            ]
        return list(results)

    def compare_against_baseline(
        self,
        *,
        measurement_id: str,
        baseline_id: str,
        criteria_id: str | None = None,
        criteria_version: int | None = None,
    ) -> dict[str, Any]:
        record = next(
            (m for m in self._measurements if m.measurement_id == measurement_id),
            None,
        )
        if not record:
            raise DiscoveryServiceError(
                code="not_found",
                message=f"Measurement '{measurement_id}' not found.",
                status_code=404,
            )
        baseline = self.get_baseline(baseline_id)
        if (
            record.metric_id != baseline.metric_id
            or record.metric_version != baseline.metric_version
        ):
            raise DiscoveryServiceError(
                code="invalid_request",
                message="Measurement and baseline must share the same metric_id and metric_version.",
                status_code=400,
            )

        abs_delta = record.aggregated_value - baseline.value
        rel_delta_pct = (
            (abs_delta / baseline.value) * 100.0 if baseline.value != 0 else None
        )

        criteria_met: bool | None = None
        if criteria_id is not None:
            crit = self.get_success_criteria(criteria_id, criteria_version)
            op = crit.target_operator
            tv = crit.target_value
            obs = record.aggregated_value
            if op == "gt":
                criteria_met = obs > tv
            elif op == "gte":
                criteria_met = obs >= tv
            elif op == "lt":
                criteria_met = obs < tv
            elif op == "lte":
                criteria_met = obs <= tv
            elif op == "eq":
                criteria_met = obs == tv
            elif op == "delta_pct_gte":
                criteria_met = rel_delta_pct is not None and rel_delta_pct >= tv
            elif op == "delta_pct_lte":
                criteria_met = rel_delta_pct is not None and rel_delta_pct <= tv

        return {
            "measurement_id": record.measurement_id,
            "metric_id": record.metric_id,
            "metric_version": record.metric_version,
            "baseline_id": baseline.baseline_id,
            "baseline_value": baseline.value,
            "observed_value": record.aggregated_value,
            "observed_uncertainty": record.uncertainty,
            "absolute_delta": abs_delta,
            "relative_delta_pct": rel_delta_pct,
            "dimensions": dict(record.dimensions),
            "criteria_met": criteria_met,
        }
