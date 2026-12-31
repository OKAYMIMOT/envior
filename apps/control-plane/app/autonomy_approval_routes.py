"""FastAPI Control Plane routes for PR IA-20 — Autonomy and Approval Manager."""

from __future__ import annotations

import contextlib
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.durable_state import (
    delete_subsystem_snapshot,
    load_subsystem_snapshot,
    save_subsystem_snapshot,
)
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
_AUTONOMY_SUBSYSTEM_KEY = "autonomy_approval"
_AUTONOMY_HYDRATED_MGR_ID: int | None = None


def _get_hydrated_manager() -> Any:
    global _AUTONOMY_HYDRATED_MGR_ID
    mgr = get_autonomy_approval_manager()
    if id(mgr) != _AUTONOMY_HYDRATED_MGR_ID:
        _AUTONOMY_HYDRATED_MGR_ID = id(mgr)
        if not mgr._project_settings and not mgr._rules and not mgr._queue and not mgr._history:
            restore_autonomy_approval_snapshot(mgr)
    return mgr


def _checkpoint_autonomy_state() -> None:
    with contextlib.suppress(Exception):
        mgr = get_autonomy_approval_manager()
        payload = {
            "project_settings": {
                k: v.model_dump(mode="json") for k, v in mgr._project_settings.items()
            },
            "rules": [r.model_dump(mode="json") for r in mgr.list_rules()],
            "queue": [q.model_dump(mode="json") for q in mgr.list_approval_queue()],
            "history": [h.model_dump(mode="json") for h in mgr.get_approval_history()],
        }
        save_subsystem_snapshot(_AUTONOMY_SUBSYSTEM_KEY, payload)


def restore_autonomy_approval_snapshot(mgr: Any | None = None) -> dict[str, object] | None:
    """Hydrate AutonomyApprovalManager from durable RDS/SQLite checkpoint."""
    snap = load_subsystem_snapshot(_AUTONOMY_SUBSYSTEM_KEY)
    if not snap:
        return None
    target = mgr if mgr is not None else get_autonomy_approval_manager()
    with contextlib.suppress(Exception):
        raw_settings = snap.get("project_settings")
        if isinstance(raw_settings, dict):
            for pid, raw_s in raw_settings.items():
                target._project_settings[str(pid)] = ProjectAutonomySettings.model_validate(raw_s)
        raw_rules = snap.get("rules")
        if isinstance(raw_rules, list):
            for raw_r in raw_rules:
                r = OperationApprovalRule.model_validate(raw_r)
                target._rules[r.rule_id] = r
        raw_queue = snap.get("queue")
        if isinstance(raw_queue, list):
            for raw_q in raw_queue:
                q = ApprovalQueueItem.model_validate(raw_q)
                target._queue[q.request_id] = q
        raw_hist = snap.get("history")
        if isinstance(raw_hist, list) and not target._history:
            target._history = [ApprovalHistoryEntry.model_validate(h) for h in raw_hist]
    return snap


def reset_autonomy_approval_durable_state() -> None:
    """Clear persisted autonomy approval snapshot (used in isolated tests)."""
    global _AUTONOMY_HYDRATED_MGR_ID
    _AUTONOMY_HYDRATED_MGR_ID = None
    with contextlib.suppress(Exception):
        delete_subsystem_snapshot(_AUTONOMY_SUBSYSTEM_KEY)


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
    manager = _get_hydrated_manager()
    res = manager.set_project_settings(settings.model_copy(update={"project_id": project_id}))
    _checkpoint_autonomy_state()
    return res


@router.get("/projects/{project_id}/settings", response_model=ProjectAutonomySettings)
def get_project_settings(project_id: str) -> ProjectAutonomySettings:
    return _get_hydrated_manager().get_project_settings(project_id)


@router.patch("/projects/{project_id}/mode", response_model=ProjectAutonomySettings)
def patch_project_mode(project_id: str, payload: ModeUpdateRequest) -> ProjectAutonomySettings:
    res = _get_hydrated_manager().set_autonomy_mode(
        project_id=project_id,
        mode=payload.mode,
        updated_by=payload.updated_by,
    )
    _checkpoint_autonomy_state()
    return res


@router.get("/projects/{project_id}/budget", response_model=BudgetUsage)
def get_project_budget_usage(project_id: str) -> BudgetUsage:
    return _get_hydrated_manager().get_project_usage(project_id)


@router.put("/agents/permissions", response_model=AgentPermissionPolicy)
def put_agent_permission(policy: AgentPermissionPolicy) -> AgentPermissionPolicy:
    return get_autonomy_approval_manager().set_agent_policy(policy)


@router.put("/tools/permissions", response_model=ToolPermissionPolicy)
def put_tool_permission(policy: ToolPermissionPolicy) -> ToolPermissionPolicy:
    return get_autonomy_approval_manager().set_tool_policy(policy)


@router.post("/rules", response_model=OperationApprovalRule)
def post_approval_rule(rule: OperationApprovalRule) -> OperationApprovalRule:
    res = _get_hydrated_manager().add_rule(rule)
    _checkpoint_autonomy_state()
    return res


@router.get("/rules", response_model=list[OperationApprovalRule])
def list_approval_rules(project_id: str | None = None) -> list[OperationApprovalRule]:
    return _get_hydrated_manager().list_rules(project_id=project_id)


@router.delete("/rules/{rule_id}")
def delete_approval_rule(rule_id: str) -> dict[str, bool]:
    deleted = _get_hydrated_manager().remove_rule(rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Rule '{rule_id}' not found.")
    _checkpoint_autonomy_state()
    return {"deleted": True}


@router.post("/evaluate", response_model=AuthorizationDecision)
def evaluate_operation(request: OperationRequest) -> AuthorizationDecision:
    res = _get_hydrated_manager().evaluate_operation(request)
    _checkpoint_autonomy_state()
    return res


@router.get("/approvals/queue", response_model=list[ApprovalQueueItem])
def get_approval_queue(
    project_id: str | None = None,
    status: ApprovalQueueStatus | None = None,
) -> list[ApprovalQueueItem]:
    return _get_hydrated_manager().list_approval_queue(
        project_id=project_id,
        status=status,
    )


@router.post("/approvals/{request_id}/approve", response_model=ApprovalQueueItem)
def approve_queue_item(request_id: str, payload: ApprovalActionRequest) -> ApprovalQueueItem:
    manager = _get_hydrated_manager()
    try:
        res = manager.approve_request(
            request_id=request_id,
            approver_id=payload.actor_id,
            approver_role=payload.actor_role,
            note=payload.note,
        )
        _checkpoint_autonomy_state()
        return res
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ApprovalBypassError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ApprovalExpiredError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/approvals/{request_id}/reject", response_model=ApprovalQueueItem)
def reject_queue_item(request_id: str, payload: ApprovalActionRequest) -> ApprovalQueueItem:
    manager = _get_hydrated_manager()
    try:
        res = manager.reject_request(
            request_id=request_id,
            reviewer_id=payload.actor_id,
            reviewer_role=payload.actor_role,
            reason=payload.note or "Rejected by reviewer",
        )
        _checkpoint_autonomy_state()
        return res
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
    return _get_hydrated_manager().get_approval_history(
        project_id=project_id,
        agent_id=agent_id,
    )
