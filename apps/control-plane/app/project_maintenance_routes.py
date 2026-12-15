"""FastAPI Control Plane API routes for P9-04 Project Maintenance & Lifecycle Manager."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.project_maintenance import (
    L3_VERIFIED_CAPABILITIES,
    AlertAcknowledgeRequest,
    AlertStatus,
    ApplyTaskRequest,
    IsolatedTestRunRequest,
    LifecycleTransitionRequest,
    MaintenanceTaskStatus,
    PolicyUpdateRequest,
    ProjectMaintenanceScanRequest,
    RegisterProjectRequest,
    TaskApprovalRequest,
)
from workers.intelligence.project_maintenance import (
    ApprovalRequiredError,
    InvalidLifecycleTransitionError,
    IsolatedTestRequiredError,
    MaintenanceNotFoundError,
    MaintenancePermissionError,
    MaintenancePolicyError,
    ProjectMaintenanceManager,
)

router = APIRouter(
    prefix="/api/v1/maintenance",
    tags=["project-maintenance"],
)

_MANAGER = ProjectMaintenanceManager()


def get_maintenance_manager() -> ProjectMaintenanceManager:
    """Return the active in-process ProjectMaintenanceManager."""
    return _MANAGER


def reset_maintenance_manager() -> ProjectMaintenanceManager:
    """Reset the in-process ProjectMaintenanceManager (used in tests)."""
    global _MANAGER
    _MANAGER = ProjectMaintenanceManager()
    return _MANAGER


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P9-04."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def register_managed_project(request: RegisterProjectRequest) -> dict[str, Any]:
    """Enroll a delivered project into lifecycle maintenance."""
    try:
        state = get_maintenance_manager().register_project(request)
    except MaintenancePolicyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return state.model_dump(mode="json")


@router.get("/projects")
def list_managed_projects() -> list[dict[str, Any]]:
    """List all managed projects and their current health/lifecycle status."""
    return [p.model_dump(mode="json") for p in get_maintenance_manager().list_projects()]


@router.get("/projects/{project_id}")
def get_managed_project(project_id: str) -> dict[str, Any]:
    """Retrieve lifecycle and maintenance status for a managed project."""
    try:
        state = get_maintenance_manager().get_project(project_id)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return state.model_dump(mode="json")


@router.patch("/projects/{project_id}/policy")
def update_project_maintenance_policy(
    project_id: str, request: PolicyUpdateRequest
) -> dict[str, Any]:
    """Update owner-controlled maintenance cadence and permission policy."""
    try:
        policy = get_maintenance_manager().update_policy(project_id, request)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MaintenancePermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return policy.model_dump(mode="json")


@router.post("/projects/{project_id}/lifecycle")
def transition_project_lifecycle(
    project_id: str, request: LifecycleTransitionRequest
) -> dict[str, Any]:
    """Transition a delivered project between lifecycle states (owner only)."""
    try:
        state = get_maintenance_manager().transition_lifecycle(project_id, request)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MaintenancePermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except InvalidLifecycleTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return state.model_dump(mode="json")


@router.post("/projects/{project_id}/scan")
def run_project_maintenance_scan(
    project_id: str, request: ProjectMaintenanceScanRequest
) -> dict[str, Any]:
    """Run enabled maintenance checks (deps, advisories, docs, tests, deprecations, backups)."""
    if request.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Path project_id does not match request body project_id.",
        )
    try:
        report = get_maintenance_manager().run_maintenance_scan(request)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MaintenancePolicyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.get("/projects/{project_id}/tasks")
def list_project_maintenance_tasks(
    project_id: str,
    task_status: MaintenanceTaskStatus | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    """List maintenance tasks for a project."""
    try:
        tasks = get_maintenance_manager().list_tasks(project_id, status=task_status)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [t.model_dump(mode="json") for t in tasks]


@router.post("/projects/{project_id}/tasks/{task_id}/approve")
def approve_project_maintenance_task(
    project_id: str, task_id: str, request: TaskApprovalRequest
) -> dict[str, Any]:
    """Approve or reject a maintenance task (owner only)."""
    try:
        task = get_maintenance_manager().approve_task(project_id, task_id, request)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MaintenancePermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except MaintenancePolicyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return task.model_dump(mode="json")


@router.post("/projects/{project_id}/tasks/{task_id}/isolated-test")
def run_task_isolated_test(
    project_id: str, task_id: str, request: IsolatedTestRunRequest
) -> dict[str, Any]:
    """Execute isolated environment verification for a maintenance task."""
    try:
        result = get_maintenance_manager().run_isolated_test(project_id, task_id, request)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except IsolatedTestRequiredError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except MaintenancePolicyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.post("/projects/{project_id}/tasks/{task_id}/apply")
def apply_project_maintenance_task(
    project_id: str, task_id: str, request: ApplyTaskRequest
) -> dict[str, Any]:
    """Apply an approved and isolated-tested maintenance task."""
    try:
        task = get_maintenance_manager().apply_task(project_id, task_id, request)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (
        MaintenancePermissionError,
        ApprovalRequiredError,
        IsolatedTestRequiredError,
    ) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except MaintenancePolicyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return task.model_dump(mode="json")


@router.get("/projects/{project_id}/alerts")
def list_project_maintenance_alerts(
    project_id: str,
    alert_status: AlertStatus | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    """List maintenance alerts for a project."""
    try:
        alerts = get_maintenance_manager().list_alerts(project_id, status=alert_status)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [a.model_dump(mode="json") for a in alerts]


@router.post("/projects/{project_id}/alerts/{alert_id}/acknowledge")
def acknowledge_project_alert(
    project_id: str, alert_id: str, request: AlertAcknowledgeRequest
) -> dict[str, Any]:
    """Acknowledge or resolve a maintenance alert."""
    try:
        alert = get_maintenance_manager().acknowledge_alert(project_id, alert_id, request)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return alert.model_dump(mode="json")


@router.get("/projects/{project_id}/audit")
def get_project_maintenance_audit(project_id: str) -> dict[str, Any]:
    """Return tamper-evident maintenance audit history and chain verification status."""
    manager = get_maintenance_manager()
    try:
        entries = manager.get_audit_history(project_id)
        chain_valid = manager.verify_audit_chain(project_id)
    except MaintenanceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "project_id": project_id,
        "chain_valid": chain_valid,
        "count": len(entries),
        "entries": [e.model_dump(mode="json") for e in entries],
    }
