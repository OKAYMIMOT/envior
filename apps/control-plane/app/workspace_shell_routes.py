"""FastAPI Control Plane API routes for UI-04 Persistent Workspace Shell."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditEvent
from packages.common_models.workspace_shell import (
    ActivityFeedEntry,
    ActivityTab,
    InspectorResolveRequest,
    WorkspaceShellUpdateRequest,
)
from packages.foundry_ui.workspace_shell import (
    L3_VERIFIED_CAPABILITIES,
    WorkspaceShellEngine,
)

router = APIRouter(
    prefix="/api/v1/ux/workspace-shell",
    tags=["ux-workspace-shell"],
)

_ENGINE = WorkspaceShellEngine()


def get_workspace_shell_engine() -> WorkspaceShellEngine:
    """Return the active in-process WorkspaceShellEngine."""
    return _ENGINE


def reset_workspace_shell_engine() -> None:
    """Reset the in-process WorkspaceShellEngine (used in tests)."""
    global _ENGINE
    _ENGINE = WorkspaceShellEngine()


def _classify_audit_tab(action: str) -> ActivityTab:
    lowered = action.lower()
    if any(k in lowered for k in ("task", "job", "run", "test", "simulation", "provision")):
        return ActivityTab.TASKS
    if any(k in lowered for k in ("log", "error", "fail", "trace")):
        return ActivityTab.LOGS
    if any(k in lowered for k in ("create", "update", "delete", "transition", "change", "mode")):
        return ActivityTab.CHANGES
    if any(k in lowered for k in ("notify", "alert", "approval", "notice")):
        return ActivityTab.NOTIFICATIONS
    return ActivityTab.ACTIVITY


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-04 Persistent Workspace Shell."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/state")
def get_shell_state(
    workspace_id: str = Query(default="default", max_length=120),
) -> dict[str, Any]:
    """Return the persisted 4-region shell layout and context state."""
    return get_workspace_shell_engine().get_state(workspace_id).model_dump(mode="json")


@router.patch("/state")
def patch_shell_state(
    payload: WorkspaceShellUpdateRequest,
    workspace_id: str = Query(default="default", max_length=120),
) -> dict[str, Any]:
    """Update panel collapse/open state, project context, inspector selection, or activity tab."""
    return (
        get_workspace_shell_engine()
        .update_state(workspace_id, payload)
        .model_dump(mode="json")
    )


@router.post("/inspector/resolve")
def resolve_inspector_context(payload: InspectorResolveRequest) -> dict[str, Any]:
    """Resolve a typed, evidence-honest Context Inspector view for an entity."""
    resolved = get_workspace_shell_engine().resolve_inspector(
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
        title=payload.title,
        attributes=payload.attributes,
    )
    return resolved.model_dump(mode="json")


@router.get("/activity")
def list_shell_activity(
    db: Annotated[Session, Depends(get_db)],
    tab: ActivityTab | None = Query(default=None),
    project_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Return real, non-fabricated activity feed entries from control-plane audit records."""
    connection_state = "connected"
    try:
        rows = db.scalars(
            select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(200)
        ).all()
    except SQLAlchemyError:
        rows = []
        connection_state = "degraded"

    entries: list[ActivityFeedEntry] = []
    for row in rows:
        entry_tab = _classify_audit_tab(row.action or "")
        entries.append(
            ActivityFeedEntry(
                id=row.id,
                tab=entry_tab,
                timestamp=row.created_at.isoformat() if row.created_at else "",
                status="RECORDED",
                actor=row.actor or "system",
                project_id=row.resource_id if row.resource_type == "project" else None,
                summary=f"{row.action} ({row.resource_type}: {row.resource_id})",
                source_ref="#/observability",
                is_stale=False,
            )
        )

    filtered = get_workspace_shell_engine().filter_activity_entries(
        entries=entries,
        tab=tab,
        project_id=project_id,
        limit=limit,
    )
    return {
        "tab": tab.value if tab else "all",
        "project_id": project_id,
        "count": len(filtered),
        "simulated": False,
        "connection_state": connection_state,
        "items": [item.model_dump(mode="json") for item in filtered],
    }
