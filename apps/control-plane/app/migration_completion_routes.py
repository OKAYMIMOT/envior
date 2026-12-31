"""FastAPI Control Plane API & Stitch UI routes for UI-24 Migration Completion & Release Sign-Off."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.auth import require_permission
from packages.common_models.migration_completion import (
    CapabilityMaturityTag,
    DoDCriterionStatus,
    LegacyRouteLifecycleState,
    ParityStatus,
    SignOffDecision,
)
from packages.common_models.rbac import Permission, Role
from packages.common_models.ux_information_architecture import (
    RouteMigrationDisposition,
    TargetDestination,
)
from packages.foundry_ui.migration_completion import (
    L3_VERIFIED_CAPABILITIES,
    MigrationAuthorizationError,
    MigrationCompletionService,
    MigrationNotFoundError,
    MigrationParityGateError,
    MigrationStateError,
    render_migration_completion_html,
)

router = APIRouter(
    prefix="/api/v1/ux/migration-completion",
    tags=["migration-completion"],
)

_SERVICE: MigrationCompletionService | None = None

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def get_migration_completion_service() -> MigrationCompletionService:
    """Return the active in-process MigrationCompletionService."""
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = MigrationCompletionService()
    return _SERVICE


def reset_migration_completion_service() -> MigrationCompletionService:
    """Reset the in-process MigrationCompletionService (used in tests)."""
    global _SERVICE
    _SERVICE = MigrationCompletionService()
    return _SERVICE


class RouteParityUpdateRequest(BaseModel):
    status: ParityStatus
    evidence_ref: str | None = Field(default=None, max_length=512)
    actor: str = Field(default="operator", min_length=1, max_length=128)


class RouteLifecycleTransitionRequest(BaseModel):
    target_state: LegacyRouteLifecycleState
    actor: str = Field(default="operator", min_length=1, max_length=128)
    rationale: str = Field(default="", max_length=2048)


class DoDCriterionUpdateRequest(BaseModel):
    status: DoDCriterionStatus
    evidence_ref: str | None = Field(default=None, max_length=512)
    actor: str = Field(default="operator", min_length=1, max_length=128)
    notes: str = Field(default="", max_length=2048)


class ReleaseSignOffSubmitRequest(BaseModel):
    decision: SignOffDecision
    actor: str = Field(default="release-manager", min_length=1, max_length=128)
    rationale: str = Field(default="", max_length=2048)


@router.get("/capabilities/l3")
def list_migration_l3_capabilities(_role: ReadRole) -> dict[str, dict[str, str]]:
    """List the 8 L3-verified ENVIOR capabilities reused by UI-24."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/summary")
def get_migration_summary(_role: ReadRole) -> dict[str, Any]:
    """Return aggregate UI-24 migration completion KPIs, blockers, and release sign-off status."""
    return get_migration_completion_service().get_summary().model_dump(mode="json")


@router.get("/routes")
def list_legacy_route_dispositions(
    _role: ReadRole,
    destination: TargetDestination | None = Query(default=None),
    surface_type: str | None = Query(default=None, pattern="^(dashboard_hash|server_ui)$"),
    lifecycle_state: LegacyRouteLifecycleState | None = Query(default=None),
    disposition: RouteMigrationDisposition | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List all 23 legacy routes with their disposition, parity status, and Unleash feature flag."""
    records = get_migration_completion_service().list_route_dispositions(
        destination=destination,
        surface_type=surface_type,
        lifecycle_state=lifecycle_state,
        disposition=disposition,
    )
    return [r.model_dump(mode="json") for r in records]


@router.get("/routes/{route_id}")
def get_legacy_route_disposition(route_id: str, _role: ReadRole) -> dict[str, Any]:
    """Retrieve disposition and parity metadata for a single legacy route."""
    try:
        record = get_migration_completion_service().get_route_disposition(route_id)
    except MigrationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/routes/{route_id}/parity")
def record_legacy_route_parity(
    route_id: str,
    payload: RouteParityUpdateRequest,
    role: WriteRole,
) -> dict[str, Any]:
    """Record independent parity verification evidence for a legacy route."""
    try:
        updated = get_migration_completion_service().record_route_parity(
            route_id,
            status=payload.status,
            evidence_ref=payload.evidence_ref,
            actor=payload.actor,
            role=role,
        )
    except MigrationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MigrationParityGateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return updated.model_dump(mode="json")


@router.post("/routes/{route_id}/lifecycle")
def transition_legacy_route_lifecycle(
    route_id: str,
    payload: RouteLifecycleTransitionRequest,
    role: WriteRole,
) -> dict[str, Any]:
    """Transition a legacy route's reversible lifecycle state with parity & RBAC enforcement."""
    try:
        updated = get_migration_completion_service().transition_route_lifecycle(
            route_id,
            target_state=payload.target_state,
            actor=payload.actor,
            role=role,
            rationale=payload.rationale,
        )
    except MigrationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MigrationAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except MigrationParityGateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return updated.model_dump(mode="json")


@router.get("/resolve")
def resolve_legacy_deep_link(
    request: Request,
    _role: ReadRole,
    legacy_route: str = Query(..., min_length=1),
) -> dict[str, Any]:
    """Resolve a legacy hash or /ui route into its canonical destination, preserving deep-link params."""
    forwarded_params = {k: v for k, v in request.query_params.items() if k != "legacy_route"}
    try:
        result = get_migration_completion_service().resolve_deep_link(
            legacy_route,
            query_params=forwarded_params,
        )
    except MigrationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.get("/dod")
def list_definition_of_done(_role: ReadRole) -> list[dict[str, Any]]:
    """List all 15 Master Spec §19 Definition of Done verification criteria."""
    return [
        d.model_dump(mode="json") for d in get_migration_completion_service().list_dod_criteria()
    ]


@router.post("/dod/{dod_id}")
def update_definition_of_done(
    dod_id: str,
    payload: DoDCriterionUpdateRequest,
    role: WriteRole,
) -> dict[str, Any]:
    """Update a Master Spec §19 Definition of Done criterion with independent evidence."""
    try:
        updated = get_migration_completion_service().update_dod_criterion(
            dod_id,
            status=payload.status,
            evidence_ref=payload.evidence_ref,
            actor=payload.actor,
            role=role,
            notes=payload.notes,
        )
    except MigrationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MigrationParityGateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return updated.model_dump(mode="json")


@router.get("/capability-matrix")
def list_capability_matrix(
    _role: ReadRole,
    maturity: CapabilityMaturityTag | None = Query(default=None),
) -> list[dict[str, Any]]:
    """Return the honest UI-01..UI-24 capability matrix."""
    entries = get_migration_completion_service().list_capability_matrix(status=maturity)
    return [c.model_dump(mode="json") for c in entries]


@router.get("/signoff")
def get_release_signoff(_role: ReadRole) -> dict[str, Any]:
    """Retrieve current UI-24 release sign-off state, blockers, and immutable audit trail."""
    return get_migration_completion_service().get_signoff_state().model_dump(mode="json")


@router.post("/signoff")
def submit_release_signoff(
    payload: ReleaseSignOffSubmitRequest,
    role: WriteRole,
) -> dict[str, Any]:
    """Submit a UI-24 release sign-off decision (APPROVED, REJECTED, or ROLLED_BACK)."""
    try:
        state = get_migration_completion_service().submit_release_signoff(
            decision=payload.decision,
            actor=payload.actor,
            role=role,
            rationale=payload.rationale,
        )
    except MigrationAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except MigrationParityGateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except MigrationStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return state.model_dump(mode="json")


@router.get("/ui", response_class=HTMLResponse)
def get_migration_completion_ui(
    _role: ReadRole,
    experience_mode: str = Query(default="builder", pattern="^(guided|builder|expert)$"),
    project_id: str | None = Query(default=None, max_length=128),
) -> HTMLResponse:
    """Render the Stitch-ready WCAG 2.2 AA UI-24 Migration Completion & Release Sign-Off view."""
    html = render_migration_completion_html(
        get_migration_completion_service(),
        experience_mode=experience_mode,
        project_id=project_id,
    )
    return HTMLResponse(content=html)
