"""FastAPI routes for the Discovery Core measurement framework (PR 1.12)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from packages.discovery_core.measurements import MeasurementStore


class MetricCreateRequest(BaseModel):
    metric_id: str | None = None
    name: str
    unit: str
    aggregation_rule: str
    uncertainty_method: str = "ci95"
    dimensions: list[str] = Field(default_factory=list)
    description: str = ""
    created_by: str = "system"


class BaselineCreateRequest(BaseModel):
    metric_id: str
    metric_version: int
    value: float
    uncertainty: float | None = None
    dimensions: dict[str, str] = Field(default_factory=dict)
    label: str = "default"


class SuccessCriteriaCreateRequest(BaseModel):
    criteria_id: str | None = None
    experiment_id: str
    metric_id: str
    metric_version: int
    baseline_id: str
    target_operator: str
    target_value: float
    created_by: str = "system"


class MeasurementRecordRequest(BaseModel):
    experiment_id: str
    metric_id: str
    metric_version: int
    values: list[float] | None = None
    aggregated_value: float | None = None
    uncertainty: float | None = None
    dimensions: dict[str, str] = Field(default_factory=dict)


class CompareRequest(BaseModel):
    measurement_id: str
    baseline_id: str
    criteria_id: str | None = None
    criteria_version: int | None = None


def build_measurements_router(store: MeasurementStore) -> APIRouter:
    router = APIRouter(prefix="/v1/measurements", tags=["measurements"])

    @router.post("/metrics", status_code=status.HTTP_201_CREATED)
    def register_metric(req: MetricCreateRequest) -> dict[str, Any]:
        metric = store.register_metric(
            metric_id=req.metric_id,
            name=req.name,
            unit=req.unit,
            aggregation_rule=req.aggregation_rule,
            uncertainty_method=req.uncertainty_method,
            dimensions=req.dimensions,
            description=req.description,
            created_by=req.created_by,
        )
        return metric.to_dict()

    @router.get("/metrics/{metric_id}")
    def get_metric(metric_id: str, version: int | None = None) -> dict[str, Any]:
        return store.get_metric(metric_id, version).to_dict()

    @router.post("/baselines", status_code=status.HTTP_201_CREATED)
    def create_baseline(req: BaselineCreateRequest) -> dict[str, Any]:
        baseline = store.create_baseline(
            metric_id=req.metric_id,
            metric_version=req.metric_version,
            value=req.value,
            uncertainty=req.uncertainty,
            dimensions=req.dimensions,
            label=req.label,
        )
        return baseline.to_dict()

    @router.post("/criteria", status_code=status.HTTP_201_CREATED)
    def register_criteria(req: SuccessCriteriaCreateRequest) -> dict[str, Any]:
        crit = store.register_success_criteria(
            criteria_id=req.criteria_id,
            experiment_id=req.experiment_id,
            metric_id=req.metric_id,
            metric_version=req.metric_version,
            baseline_id=req.baseline_id,
            target_operator=req.target_operator,
            target_value=req.target_value,
            created_by=req.created_by,
        )
        return crit.to_dict()

    @router.put("/criteria/{criteria_id}")
    def update_criteria_in_place(criteria_id: str) -> dict[str, Any]:
        store.update_success_criteria_in_place(criteria_id)
        return {}

    @router.post("/records", status_code=status.HTTP_201_CREATED)
    def record_measurement(req: MeasurementRecordRequest) -> dict[str, Any]:
        rec = store.record_measurement(
            experiment_id=req.experiment_id,
            metric_id=req.metric_id,
            metric_version=req.metric_version,
            values=req.values,
            aggregated_value=req.aggregated_value,
            uncertainty=req.uncertainty,
            dimensions=req.dimensions,
        )
        return rec.to_dict()

    @router.get("/records")
    def list_measurements(
        experiment_id: str | None = None,
        metric_id: str | None = None,
    ) -> dict[str, Any]:
        records = store.list_measurements(
            experiment_id=experiment_id, metric_id=metric_id
        )
        return {"items": [r.to_dict() for r in records]}

    @router.post("/compare")
    def compare_against_baseline(req: CompareRequest) -> dict[str, Any]:
        return store.compare_against_baseline(
            measurement_id=req.measurement_id,
            baseline_id=req.baseline_id,
            criteria_id=req.criteria_id,
            criteria_version=req.criteria_version,
        )

    return router
