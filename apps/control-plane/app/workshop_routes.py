"""FastAPI Control Plane API routes for UI-10 Workshop."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse

from packages.common_models.workshop import (
    ApprovalDecisionRequest,
    CreateWorkshopTaskRequest,
    TaskControlRequest,
    TriggerBuildTestRequest,
    UpdateWorkshopBudgetRequest,
    WorkshopExperienceMode,
)
from packages.foundry_ui.workshop import (
    L3_VERIFIED_CAPABILITIES,
    WorkshopEngine,
    WorkshopNotFoundError,
    WorkshopValidationError,
    render_workshop_html,
)

router = APIRouter(
    prefix="/api/v1/ux/workshop",
    tags=["ux-workshop"],
)

_ENGINE = WorkshopEngine()


def get_workshop_engine() -> WorkshopEngine:
    """Return the active in-process WorkshopEngine."""
    return _ENGINE


def reset_workshop_engine() -> None:
    """Reset the in-process WorkshopEngine (used in tests)."""
    global _ENGINE
    _ENGINE = WorkshopEngine()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-10 Workshop."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/projects/{project_id}")
def get_project_workshop(
    project_id: str,
    mode: WorkshopExperienceMode = Query(default=WorkshopExperienceMode.BUILDER),
    project_name: str | None = Query(default=None, max_length=240),
) -> dict[str, Any]:
    """Return the canonical Workshop state projected for the requested mode."""
    ws = get_workshop_engine().get_workspace(
        project_id=project_id,
        mode=mode,
        project_name=project_name,
    )
    return ws.model_dump(mode="json")


@router.post("/projects/{project_id}/tasks", status_code=201)
def create_workshop_task(
    project_id: str,
    payload: CreateWorkshopTaskRequest,
) -> dict[str, Any]:
    """Create a requirement-linked task in the project Workshop."""
    try:
        task = get_workshop_engine().add_task(project_id, payload)
    except WorkshopValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return task.model_dump(mode="json")


@router.post("/projects/{project_id}/tasks/{task_id}/control")
def control_workshop_task(
    project_id: str,
    task_id: str,
    payload: TaskControlRequest,
) -> dict[str, Any]:
    """Invoke start, pause, resume, cancel, or rerun on a Workshop task."""
    try:
        task = get_workshop_engine().control_task(project_id, task_id, payload)
    except WorkshopNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkshopValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return task.model_dump(mode="json")


@router.post("/projects/{project_id}/approvals/{approval_id}/decision")
def decide_workshop_approval(
    project_id: str,
    approval_id: str,
    payload: ApprovalDecisionRequest,
) -> dict[str, Any]:
    """Approve or reject a queued human approval item in Workshop."""
    try:
        item = get_workshop_engine().decide_approval(project_id, approval_id, payload)
    except WorkshopNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkshopValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return item.model_dump(mode="json")


@router.post("/projects/{project_id}/runs", status_code=201)
def trigger_workshop_build_or_test_run(
    project_id: str,
    payload: TriggerBuildTestRequest,
) -> dict[str, Any]:
    """Record or trigger a build/test run with truthful status reporting."""
    record = get_workshop_engine().trigger_build_test_run(project_id, payload)
    return record.model_dump(mode="json")


@router.get("/projects/{project_id}/tasks/{task_id}/diff")
def get_workshop_task_diff(project_id: str, task_id: str) -> dict[str, Any]:
    """Return affected files and code diff availability for a Workshop task."""
    try:
        return get_workshop_engine().get_task_diff(project_id, task_id)
    except WorkshopNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/projects/{project_id}/budget")
def update_workshop_budget(
    project_id: str,
    payload: UpdateWorkshopBudgetRequest,
) -> dict[str, Any]:
    """Update the project Workshop budget limit and return recalculated totals."""
    summary = get_workshop_engine().update_budget(project_id, payload.budget_limit_usd)
    return summary.model_dump(mode="json")


@router.get("/projects/{project_id}/ui", response_class=HTMLResponse)
def render_project_workshop_ui(
    project_id: str,
    mode: WorkshopExperienceMode = Query(default=WorkshopExperienceMode.BUILDER),
) -> HTMLResponse:
    """Serve the dark-first Workshop HTML view for Google Stitch Canvas."""
    ws = get_workshop_engine().get_workspace(project_id=project_id, mode=mode)
    return HTMLResponse(content=render_workshop_html(ws))
