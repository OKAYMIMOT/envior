"""FastAPI routes for PR QA-36 — Operational Monitoring and Alerting."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.monitoring_models import (
    AlertAcknowledge,
    AlertCreate,
    AlertResolve,
    AlertSeverity,
    AlertStatus,
    ApiErrorCreate,
    ApiErrorRecord,
    AuthFailureCreate,
    AuthFailureRecord,
    BackgroundTaskRecord,
    BackgroundTaskUpdate,
    BackupStatusCreate,
    BackupStatusRecord,
    ComponentHealth,
    IntegrationCheckCreate,
    IntegrationCheckRecord,
    LatencySample,
    LatencySampleCreate,
    LatencySummary,
    MonitorDomain,
    OperationalAlert,
    ResourceMetricsCreate,
    ResourceMetricsRecord,
    SystemHealthReport,
)
from app.monitoring_service import monitoring_service

router = APIRouter(prefix="/api/v1/monitoring", tags=["monitoring"])


@router.get("/health", response_model=SystemHealthReport)
def get_system_health() -> SystemHealthReport:
    """Return aggregated operational health across all 9 monitoring domains."""
    return monitoring_service.get_system_health()


@router.get("/health/database", response_model=ComponentHealth)
def get_database_health() -> ComponentHealth:
    """Run and return the live database & storage health probe."""
    return monitoring_service.check_database_health()


@router.post("/api-errors", response_model=ApiErrorRecord, status_code=201)
def record_api_error(payload: ApiErrorCreate) -> ApiErrorRecord:
    return monitoring_service.record_api_error(payload)


@router.get("/api-errors", response_model=list[ApiErrorRecord])
def list_api_errors() -> list[ApiErrorRecord]:
    return monitoring_service.list_api_errors()


@router.post("/background-tasks", response_model=BackgroundTaskRecord, status_code=201)
def record_background_task(payload: BackgroundTaskUpdate) -> BackgroundTaskRecord:
    return monitoring_service.record_background_task(payload)


@router.get("/background-tasks", response_model=list[BackgroundTaskRecord])
def list_background_tasks() -> list[BackgroundTaskRecord]:
    return monitoring_service.list_background_tasks()


@router.post("/auth-failures", response_model=AuthFailureRecord, status_code=201)
def record_auth_failure(payload: AuthFailureCreate) -> AuthFailureRecord:
    return monitoring_service.record_auth_failure(payload)


@router.get("/auth-failures", response_model=list[AuthFailureRecord])
def list_auth_failures() -> list[AuthFailureRecord]:
    return monitoring_service.list_auth_failures()


@router.post("/backups", response_model=BackupStatusRecord, status_code=201)
def record_backup_status(payload: BackupStatusCreate) -> BackupStatusRecord:
    return monitoring_service.record_backup_status(payload)


@router.get("/backups", response_model=list[BackupStatusRecord])
def list_backups() -> list[BackupStatusRecord]:
    return monitoring_service.list_backups()


@router.post("/resources", response_model=ResourceMetricsRecord, status_code=201)
def record_resource_metrics(payload: ResourceMetricsCreate) -> ResourceMetricsRecord:
    return monitoring_service.record_resource_metrics(payload)


@router.get("/resources", response_model=list[ResourceMetricsRecord])
def list_resource_metrics() -> list[ResourceMetricsRecord]:
    return monitoring_service.list_resource_metrics()


@router.post("/integrations", response_model=IntegrationCheckRecord, status_code=201)
def record_integration_check(payload: IntegrationCheckCreate) -> IntegrationCheckRecord:
    return monitoring_service.record_integration_check(payload)


@router.get("/integrations", response_model=list[IntegrationCheckRecord])
def list_integrations() -> list[IntegrationCheckRecord]:
    return monitoring_service.list_integrations()


@router.post("/latency", response_model=LatencySample, status_code=201)
def record_latency_sample(payload: LatencySampleCreate) -> LatencySample:
    return monitoring_service.record_latency_sample(payload)


@router.get("/latency", response_model=LatencySummary)
def get_latency_summary() -> LatencySummary:
    return monitoring_service.get_latency_summary()


@router.get("/alerts", response_model=list[OperationalAlert])
def list_alerts(
    status: AlertStatus | None = Query(default=None),
    severity: AlertSeverity | None = Query(default=None),
    domain: MonitorDomain | None = Query(default=None),
) -> list[OperationalAlert]:
    return monitoring_service.list_alerts(
        status=status, severity=severity, domain=domain
    )


@router.post("/alerts", response_model=OperationalAlert, status_code=201)
def create_alert(payload: AlertCreate) -> OperationalAlert:
    return monitoring_service.create_alert(payload)


@router.post("/alerts/{alert_id}/acknowledge", response_model=OperationalAlert)
def acknowledge_alert(alert_id: str, payload: AlertAcknowledge) -> OperationalAlert:
    try:
        return monitoring_service.acknowledge_alert(alert_id, payload.actor)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/alerts/{alert_id}/resolve", response_model=OperationalAlert)
def resolve_alert(alert_id: str, payload: AlertResolve) -> OperationalAlert:
    try:
        return monitoring_service.resolve_alert(
            alert_id, payload.actor, payload.resolution_note
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
