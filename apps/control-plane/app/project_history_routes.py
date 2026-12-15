"""FastAPI Control Plane API routes for UI-13 Project History."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse

from packages.common_models.project_history import (
    HistoryActorKind,
    HistoryEventCategory,
    HistoryExperienceMode,
    HistoryFilterQuery,
    HistorySortOrder,
    RecordHistoryEventRequest,
)
from packages.foundry_ui.project_history import (
    L3_VERIFIED_CAPABILITIES,
    ProjectHistoryEngine,
    ProjectHistoryNotFoundError,
    ProjectHistoryValidationError,
    render_project_history_html,
)

router = APIRouter(
    prefix="/api/v1/ux/history",
    tags=["ux-project-history"],
)

_ENGINE = ProjectHistoryEngine()


def get_project_history_engine() -> ProjectHistoryEngine:
    """Return the active in-process ProjectHistoryEngine."""
    return _ENGINE


def reset_project_history_engine() -> None:
    """Reset the in-process ProjectHistoryEngine (used in tests)."""
    global _ENGINE
    _ENGINE = ProjectHistoryEngine()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-13 Project History."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/projects/{project_id}")
def get_project_history(
    project_id: str,
    mode: HistoryExperienceMode = Query(default=HistoryExperienceMode.BUILDER),
    project_name: str | None = Query(default=None, max_length=240),
    category: list[HistoryEventCategory] | None = Query(default=None),
    actor: str | None = Query(default=None, max_length=160),
    actor_kind: HistoryActorKind | None = Query(default=None),
    project_version: int | None = Query(default=None, ge=1),
    search: str | None = Query(default=None, max_length=200),
    from_timestamp: datetime | None = Query(default=None),
    to_timestamp: datetime | None = Query(default=None),
    reversible_only: bool = Query(default=False),
    order: HistorySortOrder = Query(default=HistorySortOrder.DESC),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """Return a chronological, filterable Project History projected for the requested mode."""
    filters = HistoryFilterQuery(
        categories=list(category or []),
        actor=actor,
        actor_kind=actor_kind,
        project_version=project_version,
        search=search,
        from_timestamp=from_timestamp,
        to_timestamp=to_timestamp,
        reversible_only=reversible_only,
        order=order,
        limit=limit,
        offset=offset,
    )
    summary = get_project_history_engine().query_history(
        project_id=project_id,
        mode=mode,
        filters=filters,
        project_name=project_name,
    )
    return summary.model_dump(mode="json")


@router.post("/projects/{project_id}/events", status_code=201)
def record_project_history_event(
    project_id: str,
    payload: RecordHistoryEventRequest,
    project_name: str | None = Query(default=None, max_length=240),
) -> dict[str, Any]:
    """Append a chronological, hash-chained Project History event."""
    try:
        event = get_project_history_engine().record_event(
            project_id,
            payload,
            project_name=project_name,
        )
    except ProjectHistoryValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return event.model_dump(mode="json")


@router.get("/projects/{project_id}/events/{event_id}")
def get_project_history_event(
    project_id: str,
    event_id: str,
) -> dict[str, Any]:
    """Fetch a single Project History event with its object link and source evidence."""
    try:
        event = get_project_history_engine().get_event(project_id, event_id)
    except ProjectHistoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return event.model_dump(mode="json")


@router.get("/projects/{project_id}/rollback-preview/{target_version}")
def get_project_rollback_preview(
    project_id: str,
    target_version: int,
) -> dict[str, Any]:
    """Compute a truthful rollback impact preview for a target project version."""
    if target_version < 1:
        raise HTTPException(status_code=400, detail="target_version must be >= 1.")
    try:
        preview = get_project_history_engine().preview_rollback(project_id, target_version)
    except ProjectHistoryValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return preview.model_dump(mode="json")


@router.get("/projects/{project_id}/ui", response_class=HTMLResponse)
def get_project_history_ui(
    project_id: str,
    mode: HistoryExperienceMode = Query(default=HistoryExperienceMode.BUILDER),
    project_name: str | None = Query(default=None, max_length=240),
    category: list[HistoryEventCategory] | None = Query(default=None),
    search: str | None = Query(default=None, max_length=200),
) -> HTMLResponse:
    """Serve the Stitch-aligned server-rendered HTML view for UI-13 Project History."""
    filters = HistoryFilterQuery(
        categories=list(category or []),
        search=search,
    )
    summary = get_project_history_engine().query_history(
        project_id=project_id,
        mode=mode,
        filters=filters,
        project_name=project_name,
    )
    return HTMLResponse(content=render_project_history_html(summary))
