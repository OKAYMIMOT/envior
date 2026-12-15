"""FastAPI Control Plane API routes for UI-11 Preview."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse

from packages.common_models.ux_preview import (
    ConfigurePreviewRequest,
    PreviewActionRequest,
    PreviewExperienceMode,
    RecordRuntimeErrorRequest,
    UpdateDataModeRequest,
    UpdateViewportRequest,
)
from packages.foundry_ui.ux_preview import (
    L3_VERIFIED_CAPABILITIES,
    PreviewActionUnsupportedError,
    PreviewAuthorizationError,
    PreviewEngine,
    PreviewValidationError,
    render_preview_html,
)

router = APIRouter(
    prefix="/api/v1/ux/preview",
    tags=["ux-preview"],
)

_ENGINE = PreviewEngine()


def get_preview_engine() -> PreviewEngine:
    """Return the active in-process PreviewEngine."""
    return _ENGINE


def reset_preview_engine() -> None:
    """Reset the in-process PreviewEngine (used in tests)."""
    global _ENGINE
    _ENGINE = PreviewEngine()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-11 Preview."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/projects/{project_id}")
def get_project_preview(
    project_id: str,
    mode: PreviewExperienceMode = Query(default=PreviewExperienceMode.BUILDER),
    project_name: str | None = Query(default=None, max_length=240),
) -> dict[str, Any]:
    """Return the canonical Preview state projected for the requested mode."""
    preview = get_preview_engine().get_preview(
        project_id=project_id,
        mode=mode,
        project_name=project_name,
    )
    return preview.model_dump(mode="json")


@router.put("/projects/{project_id}")
def configure_project_preview(
    project_id: str,
    payload: ConfigurePreviewRequest,
) -> dict[str, Any]:
    """Configure or update a project's preview environment."""
    try:
        preview = get_preview_engine().configure_preview(project_id, payload)
    except PreviewAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except PreviewValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return preview.model_dump(mode="json")


@router.patch("/projects/{project_id}/viewport")
def update_project_preview_viewport(
    project_id: str,
    payload: UpdateViewportRequest,
) -> dict[str, Any]:
    """Update browser/device viewport controls for the project preview."""
    try:
        viewport = get_preview_engine().update_viewport(project_id, payload)
    except PreviewValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return viewport.model_dump(mode="json")


@router.patch("/projects/{project_id}/data-mode")
def update_project_preview_data_mode(
    project_id: str,
    payload: UpdateDataModeRequest,
) -> dict[str, Any]:
    """Switch preview data mode with server-enforced sensitive-data authorization."""
    try:
        preview = get_preview_engine().update_data_mode(project_id, payload)
    except PreviewAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return preview.model_dump(mode="json")


@router.post("/projects/{project_id}/actions")
def execute_project_preview_action(
    project_id: str,
    payload: PreviewActionRequest,
) -> dict[str, Any]:
    """Execute a supported refresh, restart, or health-recheck action."""
    try:
        preview = get_preview_engine().execute_action(project_id, payload)
    except PreviewActionUnsupportedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return preview.model_dump(mode="json")


@router.post("/projects/{project_id}/errors", status_code=201)
def record_project_preview_error(
    project_id: str,
    payload: RecordRuntimeErrorRequest,
) -> dict[str, Any]:
    """Record a runtime error observed in the preview environment."""
    err = get_preview_engine().record_runtime_error(project_id, payload)
    return err.model_dump(mode="json")


@router.get("/projects/{project_id}/ui", response_class=HTMLResponse)
def render_project_preview_ui(
    project_id: str,
    mode: PreviewExperienceMode = Query(default=PreviewExperienceMode.BUILDER),
) -> HTMLResponse:
    """Serve the dark-first Preview HTML view for Google Stitch Canvas."""
    preview = get_preview_engine().get_preview(project_id=project_id, mode=mode)
    return HTMLResponse(content=render_preview_html(preview))
