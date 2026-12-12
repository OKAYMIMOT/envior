"""Versioned API routes for Discovery Core workspace views (PR 1.15)."""

from __future__ import annotations

from fastapi import APIRouter, Query

from packages.discovery_core.workspace import WorkspaceService


def build_workspace_router(workspace_service: WorkspaceService) -> APIRouter:
    """Create the /api/v1/workspace router."""
    router = APIRouter(prefix="/workspace", tags=["workspace"])

    @router.get("/investigations")
    def get_investigations(tenant_id: str | None = Query(default=None)) -> dict:
        return workspace_service.get_investigation_view(tenant_id=tenant_id)

    @router.get("/review")
    def get_review(tenant_id: str | None = Query(default=None)) -> dict:
        return workspace_service.get_review_view(tenant_id=tenant_id)

    return router
