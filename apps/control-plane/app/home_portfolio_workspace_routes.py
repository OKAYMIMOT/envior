"""FastAPI Control Plane API routes for UI-05 Home / Portfolio & UI-06 Project Workspace Shell."""

from __future__ import annotations

from typing import Annotated, Any

from app.foundry_home_routes import get_foundry_command_center
from app.workspace_shell_routes import get_workspace_shell_engine
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Project
from packages.common_models.home_portfolio_workspace import (
    ProjectWorkspaceTab,
    ProjectWorkspaceTabUpdateRequest,
)
from packages.common_models.workspace_shell import WorkspaceShellUpdateRequest
from packages.foundry_ui.home_portfolio_workspace import (
    L3_VERIFIED_CAPABILITIES,
    HomePortfolioWorkspaceEngine,
)

router = APIRouter(tags=["ux-home-portfolio-workspace"])

_ENGINE = HomePortfolioWorkspaceEngine()


def get_home_portfolio_engine() -> HomePortfolioWorkspaceEngine:
    """Return the active in-process HomePortfolioWorkspaceEngine."""
    return _ENGINE


def reset_home_portfolio_engine() -> None:
    """Reset the in-process HomePortfolioWorkspaceEngine (used in tests)."""
    global _ENGINE
    _ENGINE = HomePortfolioWorkspaceEngine()


@router.get("/api/v1/ux/home-portfolio/capabilities/l3")
def list_home_portfolio_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-05 / UI-06."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/api/v1/ux/home-portfolio")
def get_home_portfolio(
    db: Annotated[Session, Depends(get_db)],
    status_filter: str | None = Query(default=None, alias="status", max_length=64),
    q: str | None = Query(default=None, max_length=120),
) -> dict[str, Any]:
    """Return the UI-05 Home / Portfolio overview backed by real DB + canonical project state."""
    try:
        db_projects = db.scalars(select(Project).order_by(Project.created_at.desc())).all()
    except SQLAlchemyError:
        db_projects = []
    snapshot = get_home_portfolio_engine().build_home_portfolio(
        command_center=get_foundry_command_center(),
        db_projects=db_projects,
        status_filter=status_filter,
        query=q,
    )
    return snapshot.model_dump(mode="json")


@router.get("/api/v1/ux/projects/{project_id}/workspace-shell")
def get_project_workspace_shell(
    project_id: str,
    db: Annotated[Session, Depends(get_db)],
    tab: ProjectWorkspaceTab | None = Query(default=None),
    mode: str = Query(default="guided", max_length=32),
) -> dict[str, Any]:
    """Return the UI-06 Project Workspace Shell snapshot for a project."""
    try:
        db_project = db.get(Project, project_id)
    except SQLAlchemyError:
        db_project = None
    snapshot = get_home_portfolio_engine().build_project_workspace_shell(
        project_id=project_id,
        active_tab=tab,
        experience_mode=mode,
        command_center=get_foundry_command_center(),
        db_project=db_project,
    )
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found in portfolio or canonical command center.",
        )
    return snapshot.model_dump(mode="json")


@router.patch("/api/v1/ux/projects/{project_id}/workspace-shell/tab")
def update_project_workspace_tab(
    project_id: str,
    payload: ProjectWorkspaceTabUpdateRequest,
    db: Annotated[Session, Depends(get_db)],
    workspace_id: str = Query(default="default", max_length=120),
) -> dict[str, Any]:
    """Switch the active Project Workspace tab while preserving active project context."""
    try:
        db_project = db.get(Project, project_id)
    except SQLAlchemyError:
        db_project = None
    engine = get_home_portfolio_engine()
    snapshot = engine.build_project_workspace_shell(
        project_id=project_id,
        active_tab=payload.active_tab,
        experience_mode=payload.experience_mode or "guided",
        command_center=get_foundry_command_center(),
        db_project=db_project,
    )
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found in portfolio or canonical command center.",
        )

    # Sync active project context into the persistent UI-04 Workspace Shell
    shell_update = WorkspaceShellUpdateRequest(
        active_project_id=project_id,
        active_section=f"project-{payload.active_tab.value}",
        experience_mode=payload.experience_mode,
    )
    get_workspace_shell_engine().update_state(workspace_id, shell_update)
    return snapshot.model_dump(mode="json")
