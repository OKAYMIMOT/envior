"""FastAPI Control Plane API routes for P6-05 Architecture Sandbox & Assembly Floor."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from packages.common_models.architecture_sandbox import DiagramEditRequest
from packages.common_models.project_contract import ProjectContract
from packages.foundry_ui.architecture_sandbox import (
    ArchitectureSandboxService,
    render_architecture_sandbox_html,
)

router = APIRouter(
    prefix="/api/v1/ux/architecture-sandbox",
    tags=["architecture-sandbox"],
)

_SERVICE = ArchitectureSandboxService()


def get_architecture_sandbox_service() -> ArchitectureSandboxService:
    """Return the active in-process ArchitectureSandboxService."""
    return _SERVICE


def reset_architecture_sandbox_service() -> None:
    """Reset the in-process ArchitectureSandboxService (used in tests)."""
    global _SERVICE
    _SERVICE = ArchitectureSandboxService()


class CreateSandboxSessionRequest(BaseModel):
    """Request payload to create an Architecture Sandbox & Assembly Floor session."""

    contract: ProjectContract | None = None
    project_id: str = Field(default="proj-sandbox", min_length=1)
    project_name: str = Field(default="Untitled Project", min_length=1)
    requirements: list[str] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)
    integrations: list[dict[str, Any]] = Field(default_factory=list)
    min_maturity: str = Field(default="L3")


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, Any]]:
    """List the 8 L3-verified ENVIOR capabilities reused on the Assembly Floor."""
    return get_architecture_sandbox_service().list_l3_capabilities()


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_sandbox_session(payload: CreateSandboxSessionRequest) -> dict[str, Any]:
    """Create a new Architecture Sandbox session from structured architecture alternatives."""
    try:
        session = get_architecture_sandbox_service().create_session(
            project_id=payload.project_id,
            project_name=payload.project_name,
            requirements=payload.requirements,
            constraints=payload.constraints,
            integrations=payload.integrations,
            contract=payload.contract,
            min_maturity=payload.min_maturity,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return session.model_dump(mode="json")


@router.get("/sessions")
def list_sandbox_sessions() -> list[dict[str, Any]]:
    """List active Architecture Sandbox sessions."""
    return [s.model_dump(mode="json") for s in get_architecture_sandbox_service().list_sessions()]


@router.get("/sessions/{sandbox_id}")
def get_sandbox_session(sandbox_id: str) -> dict[str, Any]:
    """Retrieve the complete Architecture Sandbox & Assembly Floor session state."""
    session = get_architecture_sandbox_service().get_session(sandbox_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sandbox session '{sandbox_id}' not found.",
        )
    return session.model_dump(mode="json")


@router.post("/sessions/{sandbox_id}/alternatives/{option_id}/select")
def select_architecture_alternative(sandbox_id: str, option_id: str) -> dict[str, Any]:
    """Switch the active architecture alternative and recompute derived diagrams/views."""
    try:
        session = get_architecture_sandbox_service().select_alternative(sandbox_id, option_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return session.model_dump(mode="json")


@router.get("/sessions/{sandbox_id}/views/dependencies")
def get_dependency_view(sandbox_id: str) -> dict[str, Any]:
    """Return the structured component dependency view derived from the active diagram."""
    session = get_architecture_sandbox_service().get_session(sandbox_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sandbox session '{sandbox_id}' not found.",
        )
    return session.dependency_view.model_dump(mode="json")


@router.get("/sessions/{sandbox_id}/views/data-flow")
def get_data_flow_view(sandbox_id: str) -> dict[str, Any]:
    """Return the structured data-flow and trust-boundary crossing view."""
    session = get_architecture_sandbox_service().get_session(sandbox_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sandbox session '{sandbox_id}' not found.",
        )
    return session.data_flow_view.model_dump(mode="json")


@router.get("/sessions/{sandbox_id}/warnings")
def get_compatibility_warnings(sandbox_id: str) -> list[dict[str, Any]]:
    """Return compatibility and boundary hygiene warnings for the active architecture."""
    session = get_architecture_sandbox_service().get_session(sandbox_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sandbox session '{sandbox_id}' not found.",
        )
    return [w.model_dump(mode="json") for w in session.compatibility_warnings]


@router.get("/sessions/{sandbox_id}/assembly")
def get_assembly_floor_view(sandbox_id: str) -> dict[str, Any]:
    """Return reuse/adapted/generated code breakdown and component-to-file links."""
    session = get_architecture_sandbox_service().get_session(sandbox_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sandbox session '{sandbox_id}' not found.",
        )
    return {
        "sandbox_id": session.sandbox_id,
        "active_option_id": session.active_option_id,
        "plan_revision": session.plan_revision,
        "code_breakdown": session.code_breakdown.model_dump(mode="json"),
        "file_links": [link.model_dump(mode="json") for link in session.file_links],
    }


@router.post("/sessions/{sandbox_id}/edits")
def apply_diagram_edit(sandbox_id: str, payload: DiagramEditRequest) -> dict[str, Any]:
    """Preview or commit an edit to the component diagram with full impact analysis."""
    try:
        preview = get_architecture_sandbox_service().apply_edit(sandbox_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return preview.model_dump(mode="json")


@router.get("/sessions/{sandbox_id}/ui", response_class=HTMLResponse)
def get_sandbox_ui(sandbox_id: str) -> HTMLResponse:
    """Render the Stitch-aligned HTML view for the Architecture Sandbox & Assembly Floor."""
    session = get_architecture_sandbox_service().get_session(sandbox_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sandbox session '{sandbox_id}' not found.",
        )
    return HTMLResponse(content=render_architecture_sandbox_html(session))
