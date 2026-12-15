"""FastAPI Control Plane API routes for UI-09 — Interactive Architecture Blueprint."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from packages.common_models.ux_blueprint import (
    BlueprintEdge,
    BlueprintExportFormat,
    BlueprintNode,
    BlueprintNodeType,
    BlueprintOverlayKind,
    BlueprintSourceType,
    BlueprintVerificationState,
)
from packages.foundry_ui.ux_blueprint import (
    BlueprintWorkspaceService,
    render_blueprint_html,
)

router = APIRouter(
    prefix="/api/v1/ux/blueprint",
    tags=["ux-blueprint"],
)

_SERVICE = BlueprintWorkspaceService()


def get_blueprint_service() -> BlueprintWorkspaceService:
    """Return the active in-process BlueprintWorkspaceService."""
    return _SERVICE


def reset_blueprint_service() -> None:
    """Reset the in-process BlueprintWorkspaceService (used in tests)."""
    global _SERVICE
    _SERVICE = BlueprintWorkspaceService()


class CreateBlueprintRequest(BaseModel):
    """Payload to create or replace a project Blueprint."""

    project_id: str = Field(..., min_length=1)
    project_name: str = Field(..., min_length=1)
    nodes: list[BlueprintNode] | None = None
    edges: list[BlueprintEdge] | None = None
    revision_notes: str = Field(default="Created Blueprint revision")


class UpsertNodeRequest(BaseModel):
    """Payload to add or update a Blueprint node."""

    node: BlueprintNode
    actor: str = Field(default="user", min_length=1)
    summary: str = Field(default="Updated Blueprint node", min_length=1)


class UpsertEdgeRequest(BaseModel):
    """Payload to add or update a Blueprint edge."""

    edge: BlueprintEdge
    actor: str = Field(default="user", min_length=1)
    summary: str = Field(default="Updated Blueprint edge", min_length=1)


class ToggleSubsystemRequest(BaseModel):
    """Payload to expand or collapse a Blueprint subsystem."""

    collapsed: bool = True


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, Any]]:
    """List the 8 L3-verified ENVIOR capabilities reused by UI-09 Blueprint."""
    return get_blueprint_service().list_l3_capabilities()


@router.get("")
def list_blueprints() -> list[dict[str, Any]]:
    """List active Project Blueprints."""
    return [doc.model_dump(mode="json") for doc in get_blueprint_service().list_blueprints()]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_blueprint(payload: CreateBlueprintRequest) -> dict[str, Any]:
    """Create or replace a project Blueprint as a new revision."""
    doc = get_blueprint_service().create_blueprint(
        project_id=payload.project_id,
        project_name=payload.project_name,
        nodes=payload.nodes,
        edges=payload.edges,
        revision_notes=payload.revision_notes,
    )
    return doc.model_dump(mode="json")


@router.get("/{project_id}")
def get_blueprint(
    project_id: str,
    query: str | None = Query(default=None, description="Search query across nodes."),
    node_type: BlueprintNodeType | None = Query(default=None),
    subsystem: str | None = Query(default=None),
    source_type: BlueprintSourceType | None = Query(default=None),
    verification_state: BlueprintVerificationState | None = Query(default=None),
) -> dict[str, Any]:
    """Return a project's Blueprint (with optional search and facet filters)."""
    doc = get_blueprint_service().filter_blueprint(
        project_id,
        query=query,
        node_type=node_type,
        subsystem=subsystem,
        source_type=source_type,
        verification_state=verification_state,
    )
    return doc.model_dump(mode="json")


@router.get("/{project_id}/table")
def get_blueprint_table(
    project_id: str,
    query: str | None = Query(default=None),
    node_type: BlueprintNodeType | None = Query(default=None),
    subsystem: str | None = Query(default=None),
    source_type: BlueprintSourceType | None = Query(default=None),
    verification_state: BlueprintVerificationState | None = Query(default=None),
) -> list[dict[str, Any]]:
    """Return the accessible list/table projection of a project's Blueprint."""
    rows = get_blueprint_service().to_table_rows(
        project_id,
        query=query,
        node_type=node_type,
        subsystem=subsystem,
        source_type=source_type,
        verification_state=verification_state,
    )
    return [row.model_dump(mode="json") for row in rows]


@router.put("/{project_id}/nodes")
def upsert_blueprint_node(project_id: str, payload: UpsertNodeRequest) -> dict[str, Any]:
    """Add or update a Blueprint node and advance the Blueprint revision."""
    doc = get_blueprint_service().upsert_node(
        project_id,
        payload.node,
        actor=payload.actor,
        summary=payload.summary,
    )
    return doc.model_dump(mode="json")


@router.delete("/{project_id}/nodes/{node_id}")
def remove_blueprint_node(project_id: str, node_id: str) -> dict[str, Any]:
    """Remove a Blueprint node and its incident edges."""
    try:
        doc = get_blueprint_service().remove_node(project_id, node_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return doc.model_dump(mode="json")


@router.put("/{project_id}/edges")
def upsert_blueprint_edge(project_id: str, payload: UpsertEdgeRequest) -> dict[str, Any]:
    """Add or update a Blueprint edge."""
    try:
        doc = get_blueprint_service().upsert_edge(
            project_id,
            payload.edge,
            actor=payload.actor,
            summary=payload.summary,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return doc.model_dump(mode="json")


@router.post("/{project_id}/subsystems/{subsystem_id}")
def toggle_blueprint_subsystem(
    project_id: str,
    subsystem_id: str,
    payload: ToggleSubsystemRequest,
) -> dict[str, Any]:
    """Expand or collapse a subsystem group in the Blueprint."""
    try:
        doc = get_blueprint_service().toggle_subsystem(
            project_id,
            subsystem_id,
            collapsed=payload.collapsed,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return doc.model_dump(mode="json")


@router.get("/{project_id}/nodes/{node_id}/dependencies")
def get_node_dependencies(project_id: str, node_id: str) -> dict[str, Any]:
    """Return upstream and downstream dependency highlights for a Blueprint node."""
    try:
        highlight = get_blueprint_service().get_dependency_highlight(project_id, node_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return highlight.model_dump(mode="json")


@router.get("/{project_id}/overlays/{overlay}")
def get_blueprint_overlay(project_id: str, overlay: BlueprintOverlayKind) -> dict[str, Any]:
    """Compute a security, requirement coverage, provenance, or risk/verification overlay."""
    report = get_blueprint_service().compute_overlay(project_id, overlay)
    return report.model_dump(mode="json")


@router.get("/{project_id}/revisions")
def list_blueprint_revisions(project_id: str) -> list[dict[str, Any]]:
    """List revision snapshots for a project's Blueprint."""
    return get_blueprint_service().list_revisions(project_id)


@router.get("/{project_id}/diff")
def diff_blueprint_revisions(
    project_id: str,
    from_revision: int = Query(..., ge=1),
    to_revision: int = Query(..., ge=1),
) -> dict[str, Any]:
    """Compare two Blueprint revisions and return added/removed/modified nodes and edges."""
    try:
        diff = get_blueprint_service().compare_revisions(project_id, from_revision, to_revision)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return diff.model_dump(mode="json")


@router.get("/{project_id}/export")
def export_blueprint(
    project_id: str,
    format: BlueprintExportFormat = Query(default=BlueprintExportFormat.MERMAID),
) -> dict[str, Any]:
    """Export a project's Blueprint to Mermaid, JSON, or C4 Structurizr DSL."""
    result = get_blueprint_service().export_blueprint(project_id, format)
    return result.model_dump(mode="json")


@router.get("/{project_id}/ui", response_class=HTMLResponse, include_in_schema=False)
def render_blueprint_ui(project_id: str) -> HTMLResponse:
    """Serve the interactive dark-first HTML Blueprint workspace for a project."""
    doc = get_blueprint_service().get_or_create_blueprint(project_id)
    return HTMLResponse(content=render_blueprint_html(doc))
