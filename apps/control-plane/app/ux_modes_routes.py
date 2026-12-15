"""FastAPI Control Plane API routes for P6-02 Guided, Builder, and Expert modes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from packages.common_models.experience_modes import (
    BackendConnectivityUpdateRequest,
    ModeSwitchRequest,
    WorkflowContextUpdateRequest,
)
from packages.common_models.project_state import ProjectLifecycleState
from packages.common_models.rbac import Role
from packages.common_models.ux_information_architecture import ExperienceMode
from packages.foundry_ui.experience_modes import (
    GUIDED_CONSEQUENTIAL_CHOICES,
    GUIDED_RECOMMENDED_DEFAULTS,
    ExperienceModeEngine,
)
from packages.foundry_ui.ux_information_architecture import L3_VERIFIED_CAPABILITIES

router = APIRouter(
    prefix="/api/v1/ux/modes",
    tags=["ux-experience-modes"],
)

_ENGINE = ExperienceModeEngine()


def get_ux_modes_engine() -> ExperienceModeEngine:
    """Return the active in-process ExperienceModeEngine."""
    return _ENGINE


def reset_ux_modes_engine() -> None:
    """Reset the in-process ExperienceModeEngine (used in tests)."""
    global _ENGINE
    _ENGINE = ExperienceModeEngine()


@router.get("")
def list_experience_modes() -> dict[str, Any]:
    """List Guided, Builder, and Expert mode profiles, defaults, and L3 capabilities."""
    engine = get_ux_modes_engine()
    return {
        "modes": [p.model_dump(mode="json") for p in engine.list_profiles()],
        "guided_defaults": [d.model_dump(mode="json") for d in GUIDED_RECOMMENDED_DEFAULTS],
        "consequential_choices": [
            c.model_dump(mode="json") for c in GUIDED_CONSEQUENTIAL_CHOICES
        ],
        "l3_reused_capabilities": L3_VERIFIED_CAPABILITIES,
    }


@router.get("/audit")
def get_experience_modes_audit() -> dict[str, Any]:
    """Run and return the automated P6-02 acceptance audit report."""
    return get_ux_modes_engine().run_acceptance_audit().model_dump(mode="json")


@router.get("/sessions/{project_id}")
def get_mode_session_projection(
    project_id: str,
    role: Role | None = Query(default=None, description="Optional RBAC role override."),
    is_project_member: bool | None = Query(
        default=None,
        description="Optional project membership flag for RBAC evaluation.",
    ),
    mode: ExperienceMode | None = Query(
        default=None,
        description="Optional experience mode (guided, builder, expert).",
    ),
) -> dict[str, Any]:
    """Return the shared project session projected into its active experience mode."""
    projection = get_ux_modes_engine().get_projection(
        project_id,
        role=role,
        is_project_member=is_project_member,
        mode_override=mode,
    )
    return projection.model_dump(mode="json")


@router.post("/sessions/{project_id}/switch")
def switch_experience_mode(
    project_id: str,
    payload: ModeSwitchRequest,
) -> dict[str, Any]:
    """Switch between Guided, Builder, and Expert modes without losing context."""
    engine = get_ux_modes_engine()
    engine.switch_mode(project_id, payload.target_mode)
    return engine.get_projection(project_id).model_dump(mode="json")


@router.patch("/sessions/{project_id}/context")
def update_workflow_context(
    project_id: str,
    payload: WorkflowContextUpdateRequest,
) -> dict[str, Any]:
    """Update user input and workflow context shared across all experience modes."""
    engine = get_ux_modes_engine()
    engine.update_context(project_id, payload)
    return engine.get_projection(project_id).model_dump(mode="json")


@router.patch("/sessions/{project_id}/project-state")
def update_shared_project_state(
    project_id: str,
    lifecycle_state: ProjectLifecycleState | None = Query(default=None),
    role: Role | None = Query(default=None),
    is_project_member: bool | None = Query(default=None),
) -> dict[str, Any]:
    """Update shared canonical project lifecycle state or RBAC permissions."""
    engine = get_ux_modes_engine()
    engine.update_project_state(
        project_id,
        project_lifecycle_state=lifecycle_state,
        role=role,
        is_project_member=is_project_member,
    )
    return engine.get_projection(project_id).model_dump(mode="json")


@router.post("/connectivity")
def update_backend_connectivity(
    payload: BackendConnectivityUpdateRequest,
) -> dict[str, Any]:
    """Update live backend connectivity so disconnected features are truthfully gated."""
    status_map = get_ux_modes_engine().set_backend_connectivity(
        payload.endpoint,
        payload.status,
    )
    return {
        "endpoint": payload.endpoint,
        "status": payload.status.value,
        "backend_status": {k: v.value for k, v in status_map.items()},
    }
