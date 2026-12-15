"""FastAPI Control Plane routes for PR IA-20 — Autonomy and Approval Manager."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from packages.common_models.autonomy_approval import (
    AgentPermissionPolicy,
    ApprovalHistoryEntry,
    ApprovalQueueItem,
    ApprovalQueueStatus,
    AuthorizationDecision,
    AutonomyMode,
    BudgetUsage,
    OperationApprovalRule,
    OperationRequest,
    ProjectAutonomySettings,
    ToolPermissionPolicy,
)
from workers.security.approval_gates import ApprovalBypassError, ApprovalExpiredError
from workers.security.autonomy_approval_manager import get_autonomy_approval_manager

router = APIRouter(prefix="/api/v1/autonomy", tags=["autonomy-approval"])


class ModeUpdateRequest(BaseModel):
    mode: AutonomyMode
    updated_by: str = "operator"


class ApprovalActionRequest(BaseModel):
    actor_id: str
    actor_role: str
    note: str = ""


@router.put("/projects/{project_id}/settings", response_model=ProjectAutonomySettings)
def put_project_settings(
    project_id: str, settings: ProjectAutonomySettings
) -> ProjectAutonomySettings:
    manager = get_autonomy_approval_manager()
    return manager.set_project_settings(settings.model_copy(update={"project_id": project_id}))


@router.get("/projects/{project_id}/settings", response_model=ProjectAutonomySettings)
def get_project_settings(project_id: str) -> ProjectAutonomySettings:
    return get_autonomy_approval_manager().get_project_settings(project_id)


@router.patch("/projects/{project_id}/mode", response_model=ProjectAutonomySettings)
def patch_project_mode(project_id: str, payload: ModeUpdateRequest) -> ProjectAutonomySettings:
    return get_autonomy_approval_manager().set_autonomy_mode(
        project_id=project_id,
        mode=payload.mode,
        updated_by=payload.updated_by,
    )


@router.get("/projects/{project_id}/budget", response_model=BudgetUsage)
def get_project_budget_usage(project_id: str) -> BudgetUsage:
    return get_autonomy_approval_manager().get_project_usage(project_id)


@router.put("/agents/permissions", response_model=AgentPermissionPolicy)
def put_agent_permission(policy: AgentPermissionPolicy) -> AgentPermissionPolicy:
    return get_autonomy_approval_manager().set_agent_policy(policy)


@router.put("/tools/permissions", response_model=ToolPermissionPolicy)
def put_tool_permission(policy: ToolPermissionPolicy) -> ToolPermissionPolicy:
    return get_autonomy_approval_manager().set_tool_policy(policy)


@router.post("/rules", response_model=OperationApprovalRule)
def post_approval_rule(rule: OperationApprovalRule) -> OperationApprovalRule:
    return get_autonomy_approval_manager().add_rule(rule)


@router.get("/rules", response_model=list[OperationApprovalRule])
def list_approval_rules(project_id: str | None = None) -> list[OperationApprovalRule]:
    return get_autonomy_approval_manager().list_rules(project_id=project_id)


@router.delete("/rules/{rule_id}")
def delete_approval_rule(rule_id: str) -> dict[str, bool]:
    deleted = get_autonomy_approval_manager().remove_rule(rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Rule '{rule_id}' not found.")
    return {"deleted": True}


@router.post("/evaluate", response_model=AuthorizationDecision)
def evaluate_operation(request: OperationRequest) -> AuthorizationDecision:
    return get_autonomy_approval_manager().evaluate_operation(request)


@router.get("/approvals/queue", response_model=list[ApprovalQueueItem])
def get_approval_queue(
    project_id: str | None = None,
    status: ApprovalQueueStatus | None = None,
) -> list[ApprovalQueueItem]:
    return get_autonomy_approval_manager().list_approval_queue(
        project_id=project_id,
        status=status,
    )


@router.post("/approvals/{request_id}/approve", response_model=ApprovalQueueItem)
def approve_queue_item(request_id: str, payload: ApprovalActionRequest) -> ApprovalQueueItem:
    manager = get_autonomy_approval_manager()
    try:
        return manager.approve_request(
            request_id=request_id,
            approver_id=payload.actor_id,
            approver_role=payload.actor_role,
            note=payload.note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ApprovalBypassError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ApprovalExpiredError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/approvals/{request_id}/reject", response_model=ApprovalQueueItem)
def reject_queue_item(request_id: str, payload: ApprovalActionRequest) -> ApprovalQueueItem:
    manager = get_autonomy_approval_manager()
    try:
        return manager.reject_request(
            request_id=request_id,
            reviewer_id=payload.actor_id,
            reviewer_role=payload.actor_role,
            reason=payload.note or "Rejected by reviewer",
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ApprovalBypassError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ApprovalExpiredError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/approvals/history", response_model=list[ApprovalHistoryEntry])
def get_approval_history(
    project_id: str | None = None,
    agent_id: str | None = None,
) -> list[ApprovalHistoryEntry]:
    return get_autonomy_approval_manager().get_approval_history(
        project_id=project_id,
        agent_id=agent_id,
    )
