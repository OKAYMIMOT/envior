"""FastAPI Control Plane API & Stitch UI routes for UI-20 Agent/Task Detail & Intervention Queue."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from app.agent_observatory_routes import get_agent_observatory_service
from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from packages.common_models.agent_task_detail import (
    InterventionCategory,
    InterventionImpact,
    InterventionOption,
    InterventionStatus,
    ValidationResultRecord,
    ValidationStatus,
)
from packages.common_models.rbac import Permission, Role
from packages.foundry_ui.agent_task_detail import (
    L3_VERIFIED_CAPABILITIES,
    AgentTaskDetailService,
    InterventionAuthorizationError,
    InterventionExpiredError,
    InterventionStateError,
    render_agent_task_detail_html,
)

router = APIRouter(tags=["agent-task-detail"])

_DETAIL_SERVICE: AgentTaskDetailService | None = None

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def get_agent_task_detail_service() -> AgentTaskDetailService:
    """Return the active AgentTaskDetailService bound to the live AgentObservatoryService."""
    global _DETAIL_SERVICE
    observatory = get_agent_observatory_service()
    if _DETAIL_SERVICE is None or _DETAIL_SERVICE.observatory is not observatory:
        _DETAIL_SERVICE = AgentTaskDetailService(observatory)
    return _DETAIL_SERVICE


def reset_agent_task_detail_service() -> AgentTaskDetailService:
    """Reset the in-process AgentTaskDetailService (used in tests)."""
    global _DETAIL_SERVICE
    _DETAIL_SERVICE = AgentTaskDetailService(get_agent_observatory_service())
    return _DETAIL_SERVICE


class TaskMetadataUpdateRequest(BaseModel):
    agent_version: str | None = Field(default=None, min_length=1, max_length=64)
    task_objective: str | None = Field(default=None, max_length=2048)
    accepted_inputs: dict[str, Any] | None = None
    parent_workflow_id: str | None = Field(default=None, max_length=128)
    ended_at: datetime | None = None


class ValidationResultCreateRequest(BaseModel):
    check_id: str = Field(min_length=1, max_length=128)
    check_name: str = Field(min_length=1, max_length=255)
    status: ValidationStatus = ValidationStatus.PASSED
    summary: str = Field(default="", max_length=2048)
    evidence_ref: str | None = Field(default=None, max_length=512)


class InterventionCreateRequest(BaseModel):
    intervention_id: str = Field(min_length=1, max_length=128)
    category: InterventionCategory
    title: str = Field(min_length=1, max_length=255)
    reason: str = Field(min_length=1, max_length=2048)
    impact: InterventionImpact = InterventionImpact.MEDIUM
    impact_summary: str = Field(default="", max_length=1024)
    evidence: list[str] = Field(default_factory=list)
    options: list[InterventionOption] = Field(default_factory=list)
    consequences: str = Field(default="", max_length=2048)
    requester: str = Field(default="agent", min_length=1, max_length=128)
    assignment_id: str | None = Field(default=None, max_length=128)
    workflow_id: str | None = Field(default=None, max_length=128)
    required_permission: Permission | None = None
    expires_at: datetime | None = None


class InterventionResolveRequest(BaseModel):
    decision: InterventionStatus
    actor: str = Field(default="operator", min_length=1, max_length=128)
    chosen_option_id: str | None = Field(default=None, max_length=64)
    note: str = Field(default="", max_length=2048)


@router.get("/api/v1/ux/agent-detail/capabilities/l3")
def list_agent_detail_l3_capabilities(_role: ReadRole) -> dict[str, dict[str, str]]:
    """List the 8 L3-verified ENVIOR capabilities reused by UI-20."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/api/v1/ux/agent-detail/assignments/{assignment_id}")
def get_agent_task_detail(assignment_id: str, _role: ReadRole) -> dict[str, Any]:
    """Return full Section 9.2 Agent/Task Detail view for an assignment."""
    try:
        detail = get_agent_task_detail_service().get_agent_task_detail(assignment_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return detail.model_dump(mode="json")


@router.put("/api/v1/ux/agent-detail/assignments/{assignment_id}/metadata")
def update_agent_task_metadata(
    assignment_id: str,
    payload: TaskMetadataUpdateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Attach or update agent version, objective, accepted inputs, and parent workflow."""
    try:
        meta = get_agent_task_detail_service().enrich_task_metadata(
            assignment_id,
            agent_version=payload.agent_version,
            task_objective=payload.task_objective,
            accepted_inputs=payload.accepted_inputs,
            parent_workflow_id=payload.parent_workflow_id,
            ended_at=payload.ended_at,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return meta.model_dump(mode="json")


@router.post("/api/v1/ux/agent-detail/assignments/{assignment_id}/validations")
def add_validation_result(
    assignment_id: str,
    payload: ValidationResultCreateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Attach a structured validation check result to an agent assignment."""
    try:
        meta = get_agent_task_detail_service().record_validation_result(
            assignment_id,
            ValidationResultRecord(**payload.model_dump()),
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return meta.model_dump(mode="json")


@router.get("/api/v1/ux/agent-detail/interventions")
def list_interventions(
    _role: ReadRole,
    category: InterventionCategory | None = Query(default=None),
    status_filter: InterventionStatus | None = Query(default=None, alias="status"),
    assignment_id: str | None = Query(default=None),
    impact: InterventionImpact | None = Query(default=None),
) -> dict[str, Any]:
    """List centralized Section 9.5 Intervention Queue items."""
    summary = get_agent_task_detail_service().list_interventions(
        category=category,
        status=status_filter,
        assignment_id=assignment_id,
        impact=impact,
    )
    return summary.model_dump(mode="json")


@router.post(
    "/api/v1/ux/agent-detail/interventions",
    status_code=status.HTTP_201_CREATED,
)
def enqueue_intervention(
    payload: InterventionCreateRequest,
    role: WriteRole,
) -> dict[str, Any]:
    """Enqueue a human decision item in the centralized Intervention Queue."""
    item = get_agent_task_detail_service().enqueue_intervention(
        intervention_id=payload.intervention_id,
        category=payload.category,
        title=payload.title,
        reason=payload.reason,
        impact=payload.impact,
        impact_summary=payload.impact_summary,
        evidence=payload.evidence,
        options=payload.options,
        consequences=payload.consequences,
        requester=payload.requester,
        assignment_id=payload.assignment_id,
        workflow_id=payload.workflow_id,
        required_permission=payload.required_permission,
        expires_at=payload.expires_at,
        actor_role=role,
    )
    return item.model_dump(mode="json")


@router.get("/api/v1/ux/agent-detail/interventions/{intervention_id}")
def get_intervention(intervention_id: str, _role: ReadRole) -> dict[str, Any]:
    """Retrieve a single intervention item with its full audit trail."""
    item = get_agent_task_detail_service().get_intervention(intervention_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Intervention '{intervention_id}' not found.",
        )
    return item.model_dump(mode="json")


@router.post("/api/v1/ux/agent-detail/interventions/{intervention_id}/resolve")
def resolve_intervention(
    intervention_id: str,
    payload: InterventionResolveRequest,
    role: ReadRole,
) -> dict[str, Any]:
    """Resolve an intervention item with strict server-side RBAC authorization."""
    try:
        updated = get_agent_task_detail_service().resolve_intervention(
            intervention_id,
            decision=payload.decision,
            actor=payload.actor,
            actor_role=role,
            chosen_option_id=payload.chosen_option_id,
            note=payload.note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InterventionAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (InterventionExpiredError, InterventionStateError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return updated.model_dump(mode="json")


@router.get("/api/v1/ux/agent-detail/ui", response_class=HTMLResponse)
def agent_task_detail_ui(
    assignment_id: str | None = Query(default=None),
    category: InterventionCategory | None = Query(default=None),
    status_filter: InterventionStatus | None = Query(default=None, alias="status"),
) -> HTMLResponse:
    """Serve the Stitch-ready dark-first Agent/Task Detail & Intervention Queue UI."""
    service = get_agent_task_detail_service()
    snapshot = service.observatory.get_snapshot()
    assignment_ids = [a.assignment_id for a in snapshot.assignments]
    selected_id = assignment_id or (assignment_ids[0] if assignment_ids else None)

    detail = None
    if selected_id and service.observatory.get_assignment(selected_id) is not None:
        detail = service.get_agent_task_detail(selected_id)

    queue = service.list_interventions(category=category, status=status_filter)
    html = render_agent_task_detail_html(
        detail=detail,
        queue=queue,
        all_assignment_ids=assignment_ids,
        selected_category=category.value if category else None,
        selected_status=status_filter.value if status_filter else None,
    )
    return HTMLResponse(content=html)
