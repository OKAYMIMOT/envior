"""FastAPI router for Reusable Platform Architecture (PR 1.3 — Phase 3).

Exposes live endpoints under `/api/v1/platform-architecture`:
- Snapshot & org provisioning (no code fork required)
- Global identity, multi-org memberships, invitations, revocation, workspace switching
- Versioned & audited organization configuration engine
- Module registry, per-org activation/deactivation, and server-side access enforcement
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from packages.platform_architecture import (
    AccessDeniedError,
    ConfigValidationError,
    ModuleDependencyError,
    get_platform_engine,
)

router = APIRouter(
    prefix="/api/v1/platform-architecture",
    tags=["platform-architecture"],
)


class OrgProvisionRequest(BaseModel):
    slug: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=160)
    contact_email: str = ""
    timezone_name: str = "UTC"
    actor_user_id: str = "system"


class UserRegisterRequest(BaseModel):
    email: str
    display_name: str


class MembershipCreateRequest(BaseModel):
    user_id: str
    org_id: str
    role: str


class InvitationCreateRequest(BaseModel):
    org_id: str
    email: str
    role: str
    invited_by: str = "system"


class InvitationAcceptRequest(BaseModel):
    user_id: str


class WorkspaceSwitchRequest(BaseModel):
    user_id: str
    target_org_id: str


class OrgConfigUpdateRequest(BaseModel):
    updates: dict[str, Any]
    actor_user_id: str = "system"


class ModuleToggleRequest(BaseModel):
    actor_user_id: str = "system"
    module_config: dict[str, Any] | None = None


class ModuleAccessCheckRequest(BaseModel):
    org_id: str
    user_id: str
    module_key: str
    required_permission: str | None = None


@router.get("/snapshot")
def get_platform_snapshot() -> dict[str, Any]:
    """Return a live summary of organizations, memberships, and registered modules."""
    return get_platform_engine().snapshot()


@router.post("/organizations", status_code=status.HTTP_201_CREATED)
def provision_organization(payload: OrgProvisionRequest) -> dict[str, Any]:
    """Provision a new organization with default config and core module enabled."""
    try:
        org = get_platform_engine().provision_organization(
            slug=payload.slug,
            name=payload.name,
            contact_email=payload.contact_email,
            timezone_name=payload.timezone_name,
            actor_user_id=payload.actor_user_id,
        )
        return asdict(org)
    except ConfigValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/organizations")
def list_organizations() -> list[dict[str, Any]]:
    return [asdict(o) for o in get_platform_engine().list_organizations()]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def register_user(payload: UserRegisterRequest) -> dict[str, Any]:
    try:
        user = get_platform_engine().register_user(
            email=payload.email, display_name=payload.display_name
        )
        return asdict(user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/users")
def list_users() -> list[dict[str, Any]]:
    return [asdict(u) for u in get_platform_engine().list_users()]


@router.post("/memberships", status_code=status.HTTP_201_CREATED)
def add_membership(payload: MembershipCreateRequest) -> dict[str, Any]:
    try:
        mem = get_platform_engine().add_membership(
            user_id=payload.user_id, org_id=payload.org_id, role=payload.role
        )
        return asdict(mem)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/memberships/revoke")
def revoke_membership(payload: WorkspaceSwitchRequest) -> dict[str, Any]:
    try:
        mem = get_platform_engine().revoke_membership(
            user_id=payload.user_id, org_id=payload.target_org_id
        )
        return asdict(mem)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
def invite_member(payload: InvitationCreateRequest) -> dict[str, Any]:
    try:
        inv = get_platform_engine().invite_member(
            org_id=payload.org_id,
            email=payload.email,
            role=payload.role,
            invited_by=payload.invited_by,
        )
        return asdict(inv)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/invitations/{invitation_id}/accept")
def accept_invitation(invitation_id: str, payload: InvitationAcceptRequest) -> dict[str, Any]:
    try:
        mem = get_platform_engine().accept_invitation(
            invitation_id=invitation_id, user_id=payload.user_id
        )
        return asdict(mem)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/workspaces/switch")
def switch_workspace(payload: WorkspaceSwitchRequest) -> dict[str, Any]:
    try:
        sess = get_platform_engine().switch_workspace(
            user_id=payload.user_id, target_org_id=payload.target_org_id
        )
        return asdict(sess)
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/organizations/{org_id}/config")
def get_org_config(org_id: str) -> dict[str, Any]:
    try:
        return asdict(get_platform_engine().get_org_config(org_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/organizations/{org_id}/config")
def update_org_config(org_id: str, payload: OrgConfigUpdateRequest) -> dict[str, Any]:
    try:
        ver = get_platform_engine().update_org_config(
            org_id=org_id, updates=payload.updates, actor_user_id=payload.actor_user_id
        )
        return asdict(ver)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConfigValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/organizations/{org_id}/config/audit")
def get_org_config_audit(org_id: str) -> list[dict[str, Any]]:
    try:
        return [asdict(e) for e in get_platform_engine().get_org_config_audit(org_id)]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/modules")
def list_modules() -> list[dict[str, Any]]:
    return [asdict(m) for m in get_platform_engine().list_modules()]


@router.get("/organizations/{org_id}/modules")
def get_org_modules(org_id: str) -> list[dict[str, Any]]:
    try:
        return [asdict(a) for a in get_platform_engine().get_org_modules(org_id)]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/organizations/{org_id}/modules/{module_key}/activate")
def activate_org_module(
    org_id: str, module_key: str, payload: ModuleToggleRequest
) -> dict[str, Any]:
    try:
        act = get_platform_engine().activate_module(
            org_id,
            module_key,
            actor_user_id=payload.actor_user_id,
            module_config=payload.module_config,
        )
        return asdict(act)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ModuleDependencyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/organizations/{org_id}/modules/{module_key}/deactivate")
def deactivate_org_module(
    org_id: str, module_key: str, payload: ModuleToggleRequest
) -> dict[str, Any]:
    try:
        act = get_platform_engine().deactivate_module(
            org_id, module_key, actor_user_id=payload.actor_user_id
        )
        return asdict(act)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ModuleDependencyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/modules/enforce")
def enforce_module_access(payload: ModuleAccessCheckRequest) -> dict[str, Any]:
    try:
        return get_platform_engine().enforce_module_access(
            org_id=payload.org_id,
            user_id=payload.user_id,
            module_key=payload.module_key,
            required_permission=payload.required_permission,
        )
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
