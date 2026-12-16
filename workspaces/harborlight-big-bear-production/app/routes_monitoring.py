"""FastAPI API routes for PR 1.22 — 9.4 Monitoring and incident response."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.monitoring import (
    AlertCategory,
    AlertSeverity,
    AlertState,
    DependencyStatus,
    IncidentState,
    format_safe_error,
    monitoring_service,
    sanitize_correlation_id,
)

router = APIRouter(prefix="/api/v1/monitoring", tags=["monitoring"])


class DependencyUpdateRequest(BaseModel):
    status: DependencyStatus
    latency_ms: float = Field(default=0.0, ge=0.0)
    detail: str = ""
    critical: bool | None = None


class StructuredLogRequest(BaseModel):
    level: str = Field(default="INFO", min_length=3, max_length=16)
    event: str = Field(..., min_length=2, max_length=120)
    message: str = Field(..., min_length=1, max_length=1000)
    context: dict[str, Any] = Field(default_factory=dict)


class SafeErrorPreviewRequest(BaseModel):
    error_code: str = Field(..., min_length=2, max_length=64)
    public_message: str = Field(..., min_length=1, max_length=500)
    internal_detail: str | None = None


class AlertCreateRequest(BaseModel):
    category: AlertCategory
    severity: AlertSeverity
    title: str = Field(..., min_length=2, max_length=200)
    detail: str = Field(..., min_length=2, max_length=1000)
    source: str = Field(default="manual", min_length=2, max_length=100)


class SignalEvaluationRequest(BaseModel):
    app_error_rate_pct: float = Field(default=0.0, ge=0.0)
    db_pool_utilization_pct: float = Field(default=0.0, ge=0.0)
    backup_failed: bool = False
    failed_auth_attempts_5m: int = Field(default=0, ge=0)
    delivery_failure_rate_pct: float = Field(default=0.0, ge=0.0)


class AlertActionRequest(BaseModel):
    actor: str = Field(..., min_length=2, max_length=120)
    resolution_note: str = ""


class IncidentCreateRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    severity: AlertSeverity
    runbook_id: str = Field(..., min_length=3, max_length=100)
    commander: str = Field(..., min_length=2, max_length=120)
    summary: str = Field(..., min_length=3, max_length=1000)
    linked_alert_ids: list[str] = Field(default_factory=list)


class IncidentUpdateRequest(BaseModel):
    actor: str = Field(..., min_length=2, max_length=120)
    state: IncidentState | None = None
    breach_escalated: bool | None = None
    credentials_rotated: bool | None = None
    note: str = ""


class OwnershipUpdateRequest(BaseModel):
    primary_owner_name: str | None = None
    primary_owner_role: str | None = None
    backup_owner_name: str | None = None
    backup_owner_role: str | None = None
    security_escalation_contact: str | None = None
    support_channel: str | None = None
    support_hours: str | None = None
    sla_targets: dict[str, str] | None = None
    support_process_steps: list[str] | None = None


def _corr_from_request(request: Request) -> str:
    return sanitize_correlation_id(
        getattr(request.state, "correlation_id", None)
        or request.headers.get("X-Correlation-ID")
    )


@router.get("/health/live")
def liveness_probe() -> dict[str, Any]:
    return monitoring_service.liveness()


@router.get("/health/ready")
def readiness_probe() -> JSONResponse:
    is_ready, payload = monitoring_service.readiness()
    return JSONResponse(status_code=200 if is_ready else 503, content=payload)


@router.get("/dependencies")
def list_dependencies() -> dict[str, Any]:
    return {"dependencies": monitoring_service.list_dependencies()}


@router.put("/dependencies/{name}")
def update_dependency(name: str, body: DependencyUpdateRequest) -> dict[str, Any]:
    dep = monitoring_service.update_dependency(
        name=name,
        status=body.status,
        latency_ms=body.latency_ms,
        detail=body.detail,
        critical=body.critical,
    )
    return {"dependency": dep}


@router.post("/logs", status_code=201)
def record_log(body: StructuredLogRequest, request: Request) -> dict[str, Any]:
    entry = monitoring_service.record_log(
        level=body.level,
        event=body.event,
        message=body.message,
        correlation_id=_corr_from_request(request),
        context=body.context,
    )
    return {"log": entry}


@router.get("/logs")
def list_logs(
    level: str | None = Query(default=None),
    correlation_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    return {
        "logs": monitoring_service.list_logs(
            level=level,
            correlation_id=correlation_id,
            limit=limit,
        )
    }


@router.post("/errors/safe-report")
def safe_error_report(body: SafeErrorPreviewRequest, request: Request) -> dict[str, Any]:
    corr = _corr_from_request(request)
    if body.internal_detail:
        monitoring_service.record_log(
            level="ERROR",
            event="error.safe_report",
            message=body.internal_detail,
            correlation_id=corr,
            context={"error_code": body.error_code},
        )
    return format_safe_error(
        error_code=body.error_code,
        public_message=body.public_message,
        correlation_id=corr,
        internal_detail=body.internal_detail,
    )


@router.post("/alerts", status_code=201)
def create_alert(body: AlertCreateRequest, request: Request) -> dict[str, Any]:
    alert = monitoring_service.create_alert(
        category=body.category,
        severity=body.severity,
        title=body.title,
        detail=body.detail,
        source=body.source,
        correlation_id=_corr_from_request(request),
    )
    return {"alert": alert}


@router.post("/alerts/evaluate")
def evaluate_signals(body: SignalEvaluationRequest, request: Request) -> dict[str, Any]:
    triggered = monitoring_service.evaluate_signals(
        app_error_rate_pct=body.app_error_rate_pct,
        db_pool_utilization_pct=body.db_pool_utilization_pct,
        backup_failed=body.backup_failed,
        failed_auth_attempts_5m=body.failed_auth_attempts_5m,
        delivery_failure_rate_pct=body.delivery_failure_rate_pct,
        correlation_id=_corr_from_request(request),
    )
    return {"triggered_count": len(triggered), "alerts": triggered}


@router.get("/alerts")
def list_alerts(state: AlertState | None = Query(default=None)) -> dict[str, Any]:
    return {"alerts": monitoring_service.list_alerts(state=state)}


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: str, body: AlertActionRequest) -> dict[str, Any]:
    alert = monitoring_service.acknowledge_alert(alert_id=alert_id, actor=body.actor)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"alert": alert}


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: str, body: AlertActionRequest) -> dict[str, Any]:
    alert = monitoring_service.resolve_alert(
        alert_id=alert_id,
        actor=body.actor,
        resolution_note=body.resolution_note,
    )
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"alert": alert}


@router.get("/runbooks")
def list_runbooks() -> dict[str, Any]:
    return {"runbooks": monitoring_service.list_runbooks()}


@router.post("/incidents", status_code=201)
def create_incident(body: IncidentCreateRequest) -> dict[str, Any]:
    try:
        incident = monitoring_service.create_incident(
            title=body.title,
            severity=body.severity,
            runbook_id=body.runbook_id,
            commander=body.commander,
            summary=body.summary,
            linked_alert_ids=body.linked_alert_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"incident": incident}


@router.get("/incidents")
def list_incidents() -> dict[str, Any]:
    return {"incidents": monitoring_service.list_incidents()}


@router.patch("/incidents/{incident_id}")
def update_incident(incident_id: str, body: IncidentUpdateRequest) -> dict[str, Any]:
    incident = monitoring_service.update_incident(
        incident_id=incident_id,
        actor=body.actor,
        state=body.state,
        breach_escalated=body.breach_escalated,
        credentials_rotated=body.credentials_rotated,
        note=body.note,
    )
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    return {"incident": incident}


@router.get("/ownership")
def get_ownership() -> dict[str, Any]:
    return {"ownership": monitoring_service.get_ownership()}


@router.put("/ownership")
def update_ownership(body: OwnershipUpdateRequest) -> dict[str, Any]:
    updated = monitoring_service.update_ownership(**body.model_dump(exclude_none=True))
    return {"ownership": updated}
