"""FastAPI Control Plane API & Stitch UI routes for UI-19 — Observatory."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from app.agent_observatory_routes import get_agent_observatory_service
from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from packages.common_models.observatory import (
    InterventionCategory,
    ObservatoryExperienceMode,
    ObservatoryTab,
    WorkflowTaskStatus,
    WorkflowViewMode,
)
from packages.common_models.rbac import Permission, Role
from packages.foundry_ui.agent_observatory import (
    AgentObservatoryService,
    AssignmentStatus,
    ObservatoryControlError,
)
from packages.foundry_ui.observatory import (
    L3_VERIFIED_CAPABILITIES,
    ObservatoryEngine,
    ObservatoryNotFoundError,
    render_observatory_html,
)

router = APIRouter(
    prefix="/api/v1/ux/observatory",
    tags=["ux-observatory"],
)

_ENGINE = ObservatoryEngine(base_service=get_agent_observatory_service())

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def get_observatory_engine() -> ObservatoryEngine:
    """Return the active ObservatoryEngine bound to the shared AgentObservatoryService."""
    return _ENGINE


def reset_observatory_engine(
    base_service: AgentObservatoryService | None = None,
) -> ObservatoryEngine:
    """Reset the in-process ObservatoryEngine (used in tests)."""
    global _ENGINE
    _ENGINE = ObservatoryEngine(base_service=base_service or AgentObservatoryService())
    return _ENGINE


class WorkflowRegisterRequest(BaseModel):
    workflow_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    project_id: str | None = Field(default=None, max_length=128)
    current_stage: str = Field(default="execution", max_length=128)
    correlation_id: str | None = Field(default=None, max_length=128)


class ObservatoryTaskCreateRequest(BaseModel):
    assignment_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    role: str = Field(min_length=1, max_length=128)
    task_title: str = Field(min_length=1, max_length=255)
    workflow_id: str = Field(min_length=1, max_length=128)
    project_id: str | None = Field(default=None, max_length=128)
    stage: str = Field(default="execution", max_length=128)
    current_task: str = Field(default="", max_length=255)
    dependencies: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    model_used: str | None = Field(default=None, max_length=128)
    tools_used: list[str] = Field(default_factory=list)
    status: AssignmentStatus = AssignmentStatus.ACTIVE
    input_refs: list[str] = Field(default_factory=list)
    output_refs: list[str] = Field(default_factory=list)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    elapsed_seconds: float = Field(default=0.0, ge=0.0)
    time_budget_seconds: float | None = Field(default=None, ge=0.0)
    cost_budget_usd: float | None = Field(default=None, ge=0.0)
    max_retries: int = Field(default=3, ge=0)
    supports_pause: bool = True
    supports_cancel: bool = True
    correlation_id: str | None = Field(default=None, max_length=128)


class WorkflowControlRequest(BaseModel):
    action: str = Field(pattern="^(pause|resume|cancel)$")
    actor: str = Field(default="operator", min_length=1, max_length=128)
    reason: str = Field(default="", max_length=512)


class RoutingPolicyRequest(BaseModel):
    model_name: str = Field(min_length=1, max_length=128)
    provider: str | None = Field(default=None, max_length=128)
    routing_policy: str = Field(default="policy_enforced", max_length=128)
    reason_category: str = Field(default="task_execution", max_length=128)
    budget_limit_usd: float | None = Field(default=None, ge=0.0)
    cache_hits: int = Field(default=0, ge=0)
    fallbacks: int = Field(default=0, ge=0)


class InterventionCreateRequest(BaseModel):
    intervention_id: str = Field(min_length=1, max_length=128)
    assignment_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    category: InterventionCategory = InterventionCategory.ARCHITECTURE_APPROVAL
    impact: str = Field(default="", max_length=1024)
    reason: str = Field(default="", max_length=1024)
    evidence_refs: list[str] = Field(default_factory=list)
    options: list[str] = Field(default_factory=lambda: ["approve", "reject"])
    consequences: str = Field(default="", max_length=1024)
    requester: str = Field(default="agent", min_length=1, max_length=128)
    expires_at: datetime | None = None


class InterventionResolveRequest(BaseModel):
    approved: bool
    resolved_by: str = Field(default="operator", min_length=1, max_length=128)
    resolution_note: str = Field(default="", max_length=1024)


@router.get("/capabilities/l3")
def list_l3_capabilities(_role: ReadRole) -> dict[str, dict[str, str]]:
    """List the 8 L3-verified ENVIOR capabilities reused by UI-19 Observatory."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/workspace")
def get_observatory_workspace(
    _role: ReadRole,
    tab: ObservatoryTab = Query(default=ObservatoryTab.LIVE_ACTIVITY),
    mode: ObservatoryExperienceMode = Query(default=ObservatoryExperienceMode.BUILDER),
    workflow_view: WorkflowViewMode = Query(default=WorkflowViewMode.GRAPH),
    project_id: str | None = Query(default=None, max_length=128),
    workflow_id: str | None = Query(default=None, max_length=128),
    task_status: WorkflowTaskStatus | None = Query(default=None, alias="status"),
) -> dict[str, Any]:
    """Return canonical UI-19 Observatory workspace state preserving project context."""
    state = get_observatory_engine().get_workspace_state(
        tab=tab,
        mode=mode,
        workflow_view=workflow_view,
        project_id=project_id,
        workflow_id=workflow_id,
        status_filter=task_status,
    )
    return state.model_dump(mode="json")


@router.post("/workflows/register", status_code=status.HTTP_201_CREATED)
def register_workflow(
    payload: WorkflowRegisterRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Register workflow metadata (project, stage, correlation ID)."""
    meta = get_observatory_engine().register_workflow(**payload.model_dump())
    return {
        "workflow_id": meta.workflow_id,
        "project_id": meta.project_id,
        "title": meta.title,
        "current_stage": meta.current_stage,
        "correlation_id": meta.correlation_id,
    }


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
def record_observatory_task(
    payload: ObservatoryTaskCreateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Record a real workflow task into Observatory backed by AgentObservatoryService."""
    node = get_observatory_engine().record_task(**payload.model_dump())
    return node.model_dump(mode="json")


@router.get("/workflows/{workflow_id}")
def get_workflow_run(workflow_id: str, _role: ReadRole) -> dict[str, Any]:
    """Return workflow dependency graph, active execution path, and tabular tasks."""
    try:
        wf = get_observatory_engine().get_workflow(workflow_id)
    except ObservatoryNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return wf.model_dump(mode="json")


@router.post("/workflows/{workflow_id}/control")
def control_workflow_run(
    workflow_id: str,
    payload: WorkflowControlRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Pause, resume, or cancel a workflow strictly where supported by tasks."""
    try:
        wf = get_observatory_engine().control_workflow(
            workflow_id,
            action=payload.action,
            actor=payload.actor,
            reason=payload.reason,
        )
    except ObservatoryNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ObservatoryControlError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return wf.model_dump(mode="json")


@router.post("/routing/policies", status_code=status.HTTP_201_CREATED)
def upsert_routing_policy(
    payload: RoutingPolicyRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Register or update model routing policy and budget threshold (secrets redacted)."""
    summary = get_observatory_engine().register_routing_policy(**payload.model_dump())
    return summary.model_dump(mode="json")


@router.post("/interventions", status_code=status.HTTP_201_CREATED)
def create_intervention(
    payload: InterventionCreateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Create a human intervention item in the centralized Observatory queue."""
    try:
        item = get_observatory_engine().create_intervention(**payload.model_dump())
    except ObservatoryNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return item.model_dump(mode="json")


@router.post("/interventions/{intervention_id}/resolve")
def resolve_intervention(
    intervention_id: str,
    payload: InterventionResolveRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Resolve an intervention item with server-enforced RBAC and audit trail."""
    try:
        item = get_observatory_engine().resolve_intervention(
            intervention_id,
            approved=payload.approved,
            resolved_by=payload.resolved_by,
            resolution_note=payload.resolution_note,
        )
    except ObservatoryNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return item.model_dump(mode="json")


@router.get("/ui", response_class=HTMLResponse)
def render_observatory_ui(
    tab: ObservatoryTab = Query(default=ObservatoryTab.LIVE_ACTIVITY),
    mode: ObservatoryExperienceMode = Query(default=ObservatoryExperienceMode.BUILDER),
    workflow_view: WorkflowViewMode = Query(default=WorkflowViewMode.GRAPH),
    project_id: str | None = Query(default=None, max_length=128),
    workflow_id: str | None = Query(default=None, max_length=128),
) -> HTMLResponse:
    """Render the dark-first Stitch-ready UI-19 Observatory HTML workspace."""
    state = get_observatory_engine().get_workspace_state(
        tab=tab,
        mode=mode,
        workflow_view=workflow_view,
        project_id=project_id,
        workflow_id=workflow_id,
    )
    return HTMLResponse(content=render_observatory_html(state))
