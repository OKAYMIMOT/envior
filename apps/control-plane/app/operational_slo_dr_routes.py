"""FastAPI Control Plane routes for P9-07 Operational SLOs, Backup, and Disaster Recovery."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.operational_slo_dr import (
    L3_VERIFIED_CAPABILITIES,
    AlertAcknowledgeRequest,
    BackupSchedule,
    CapacityObservationCreate,
    IncidentCreateRequest,
    IncidentTimelineEventCreate,
    PostmortemCreateRequest,
    RestoreDrillRequest,
    SloDefinition,
    SloSampleCreate,
)
from workers.provisioning.operational_slo_dr import (
    OperationalSloDrManager,
    ResourceNotFoundError,
)

router = APIRouter(
    prefix="/api/v1/ops/slo-dr",
    tags=["operational-slo-dr"],
)

_MANAGER = OperationalSloDrManager()


def get_ops_slo_dr_manager() -> OperationalSloDrManager:
    """Return the active in-process OperationalSloDrManager."""
    return _MANAGER


def reset_ops_slo_dr_manager() -> None:
    """Reset the in-process manager (used in tests)."""
    global _MANAGER
    _MANAGER = OperationalSloDrManager()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P9-07."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/dashboard")
def get_operational_dashboard(
    horizon_months: int = Query(default=6, ge=1, le=60),
) -> dict[str, Any]:
    """Return the truthful live operational SLO, backup, DR, incident, and capacity dashboard."""
    return (
        get_ops_slo_dr_manager()
        .get_operational_dashboard(horizon_months=horizon_months)
        .model_dump(mode="json")
    )


# ------------------------------------------------------------------
# SLOs & Alerts
# ------------------------------------------------------------------


@router.get("/slos")
def list_slos() -> list[dict[str, Any]]:
    """List registered operational SLO definitions."""
    return [s.model_dump(mode="json") for s in get_ops_slo_dr_manager().list_slos()]


@router.post("/slos", status_code=status.HTTP_201_CREATED)
def register_slo(definition: SloDefinition) -> dict[str, Any]:
    """Register or update an operational SLO definition."""
    return get_ops_slo_dr_manager().register_slo(definition).model_dump(mode="json")


@router.post("/slos/samples", status_code=status.HTTP_201_CREATED)
def record_slo_sample(sample: SloSampleCreate) -> dict[str, Any]:
    """Record a real workflow execution sample and return updated SLO evaluation."""
    try:
        return get_ops_slo_dr_manager().record_slo_sample(sample).model_dump(mode="json")
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/slos/evaluations")
def evaluate_all_slos() -> list[dict[str, Any]]:
    """Evaluate all registered SLOs against recorded telemetry."""
    return [e.model_dump(mode="json") for e in get_ops_slo_dr_manager().evaluate_all_slos()]


@router.get("/alerts")
def list_alerts(active_only: bool = Query(default=False)) -> list[dict[str, Any]]:
    """List operational alerts."""
    return [
        a.model_dump(mode="json")
        for a in get_ops_slo_dr_manager().list_alerts(active_only=active_only)
    ]


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: str, request: AlertAcknowledgeRequest) -> dict[str, Any]:
    """Acknowledge an active operational alert."""
    try:
        return (
            get_ops_slo_dr_manager()
            .acknowledge_alert(alert_id, request.actor_id)
            .model_dump(mode="json")
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: str) -> dict[str, Any]:
    """Resolve an operational alert."""
    try:
        return get_ops_slo_dr_manager().resolve_alert(alert_id).model_dump(mode="json")
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


# ------------------------------------------------------------------
# Backups, Retention & Restore Drills
# ------------------------------------------------------------------


@router.get("/backups/schedules")
def list_backup_schedules() -> list[dict[str, Any]]:
    """List configured backup schedules."""
    return [s.model_dump(mode="json") for s in get_ops_slo_dr_manager().list_backup_schedules()]


@router.post("/backups/schedules", status_code=status.HTTP_201_CREATED)
def register_backup_schedule(schedule: BackupSchedule) -> dict[str, Any]:
    """Register or update a backup schedule."""
    return get_ops_slo_dr_manager().register_backup_schedule(schedule).model_dump(mode="json")


@router.post("/backups/schedules/{schedule_id}/run", status_code=status.HTTP_201_CREATED)
def execute_backup(schedule_id: str) -> dict[str, Any]:
    """Execute a hash-verified SQLite backup for a schedule."""
    try:
        return get_ops_slo_dr_manager().execute_backup(schedule_id).model_dump(mode="json")
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/backups/schedules/{schedule_id}/enforce-retention")
def enforce_retention(schedule_id: str) -> dict[str, Any]:
    """Enforce backup retention policy for a schedule."""
    try:
        return get_ops_slo_dr_manager().enforce_retention(schedule_id).model_dump(mode="json")
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/backups")
def list_backups(
    schedule_id: str | None = Query(default=None),
    include_pruned: bool = Query(default=False),
) -> list[dict[str, Any]]:
    """List recorded backups."""
    return [
        b.model_dump(mode="json")
        for b in get_ops_slo_dr_manager().list_backups(
            schedule_id=schedule_id, include_pruned=include_pruned
        )
    ]


@router.post("/restore-drills", status_code=status.HTTP_201_CREATED)
def run_restore_drill(request: RestoreDrillRequest) -> dict[str, Any]:
    """Run a measurable restore drill verifying checksum, integrity, RTO, and RPO."""
    try:
        return get_ops_slo_dr_manager().run_restore_drill(request).model_dump(mode="json")
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/restore-drills")
def list_restore_drills() -> list[dict[str, Any]]:
    """List all recorded restore drills."""
    return [d.model_dump(mode="json") for d in get_ops_slo_dr_manager().list_restore_drills()]


# ------------------------------------------------------------------
# Disaster Recovery Runbook
# ------------------------------------------------------------------


@router.get("/runbook")
def get_runbook() -> dict[str, Any]:
    """Return the versioned disaster recovery runbook."""
    return get_ops_slo_dr_manager().get_runbook().model_dump(mode="json")


@router.get("/runbook/{scenario_id}")
def get_runbook_scenario(scenario_id: str) -> dict[str, Any]:
    """Return a specific disaster recovery runbook scenario."""
    try:
        return get_ops_slo_dr_manager().get_runbook_scenario(scenario_id).model_dump(mode="json")
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


# ------------------------------------------------------------------
# Incidents & Postmortems
# ------------------------------------------------------------------


@router.post("/incidents", status_code=status.HTTP_201_CREATED)
def create_incident(request: IncidentCreateRequest) -> dict[str, Any]:
    """Open an operational incident."""
    return get_ops_slo_dr_manager().create_incident(request).model_dump(mode="json")


@router.get("/incidents")
def list_incidents(open_only: bool = Query(default=False)) -> list[dict[str, Any]]:
    """List operational incidents."""
    return [
        i.model_dump(mode="json")
        for i in get_ops_slo_dr_manager().list_incidents(open_only=open_only)
    ]


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: str) -> dict[str, Any]:
    """Retrieve a single incident with its full timeline and postmortem."""
    try:
        return get_ops_slo_dr_manager().get_incident(incident_id).model_dump(mode="json")
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/incidents/{incident_id}/events", status_code=status.HTTP_201_CREATED)
def append_incident_event(
    incident_id: str, request: IncidentTimelineEventCreate
) -> dict[str, Any]:
    """Append a timestamped event to an incident timeline."""
    try:
        return (
            get_ops_slo_dr_manager()
            .append_incident_event(incident_id, request)
            .model_dump(mode="json")
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/incidents/{incident_id}/postmortem", status_code=status.HTTP_201_CREATED)
def create_postmortem(incident_id: str, request: PostmortemCreateRequest) -> dict[str, Any]:
    """Attach a blameless postmortem to an incident."""
    try:
        return (
            get_ops_slo_dr_manager()
            .create_postmortem(incident_id, request)
            .model_dump(mode="json")
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


# ------------------------------------------------------------------
# Capacity & Cost Planning
# ------------------------------------------------------------------


@router.post("/capacity/observations", status_code=status.HTTP_201_CREATED)
def record_capacity_observation(
    observation: CapacityObservationCreate,
    horizon_months: int = Query(default=6, ge=1, le=60),
) -> dict[str, Any]:
    """Record a resource/cost observation and return the updated capacity plan."""
    return (
        get_ops_slo_dr_manager()
        .record_capacity_observation(observation, horizon_months=horizon_months)
        .model_dump(mode="json")
    )


@router.get("/capacity/projections/{service_name}")
def project_capacity(
    service_name: str,
    horizon_months: int = Query(default=6, ge=1, le=60),
) -> dict[str, Any]:
    """Return capacity and cost forecast for a service."""
    try:
        return (
            get_ops_slo_dr_manager()
            .project_capacity(service_name, horizon_months=horizon_months)
            .model_dump(mode="json")
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
