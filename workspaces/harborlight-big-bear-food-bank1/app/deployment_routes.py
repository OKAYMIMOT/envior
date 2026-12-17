"""FastAPI routes for PR QA-39 — Production Deployment Infrastructure."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query

from app.deployment_models import (
    DeploymentAuditEntry,
    EnvironmentConfig,
    EnvironmentConfigUpdate,
    EnvironmentTier,
    PreflightReport,
    ReleaseCreateRequest,
    ReleaseRecord,
    RollbackRequest,
    SecretMetadata,
    SecretRegisterRequest,
)
from app.deployment_service import get_deployment_service

router = APIRouter(prefix="/api/v1/deployment", tags=["deployment"])

ADMIN_ROLES = {"admin", "devops", "release_manager", "executive_director"}
READ_ROLES = {"admin", "devops", "release_manager", "executive_director", "staff", "readonly"}


def _require_role(x_user_role: str | None, allowed: set[str]) -> str:
    role = (x_user_role or "admin").strip().lower()
    if role not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized for this deployment operation.",
        )
    return role


@router.get("/environments", response_model=list[EnvironmentConfig])
def list_environments(x_user_role: str | None = Header(default="admin")) -> list[EnvironmentConfig]:
    _require_role(x_user_role, READ_ROLES)
    return get_deployment_service().list_environments()


@router.get("/environments/{env}", response_model=EnvironmentConfig)
def get_environment(
    env: EnvironmentTier,
    x_user_role: str | None = Header(default="admin"),
) -> EnvironmentConfig:
    _require_role(x_user_role, READ_ROLES)
    return get_deployment_service().get_environment(env)


@router.put("/environments/{env}", response_model=EnvironmentConfig)
def update_environment(
    env: EnvironmentTier,
    payload: EnvironmentConfigUpdate,
    x_user_role: str | None = Header(default="admin"),
) -> EnvironmentConfig:
    role = _require_role(x_user_role, ADMIN_ROLES)
    return get_deployment_service().update_environment(env, payload, actor=role)


@router.get("/releases", response_model=list[ReleaseRecord])
def list_releases(
    environment: EnvironmentTier | None = Query(default=None),
    x_user_role: str | None = Header(default="admin"),
) -> list[ReleaseRecord]:
    _require_role(x_user_role, READ_ROLES)
    return get_deployment_service().list_releases(environment=environment)


@router.post("/releases", response_model=ReleaseRecord, status_code=201)
def deploy_release(
    payload: ReleaseCreateRequest,
    x_user_role: str | None = Header(default="admin"),
) -> ReleaseRecord:
    role = _require_role(x_user_role, ADMIN_ROLES)
    return get_deployment_service().deploy_release(payload, actor=role)


@router.post("/releases/rollback", response_model=ReleaseRecord)
def rollback_release(
    payload: RollbackRequest,
    x_user_role: str | None = Header(default="admin"),
) -> ReleaseRecord:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_deployment_service().rollback_release(payload, actor=role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/secrets", response_model=list[SecretMetadata])
def list_secrets(x_user_role: str | None = Header(default="admin")) -> list[SecretMetadata]:
    _require_role(x_user_role, READ_ROLES)
    return get_deployment_service().list_secrets()


@router.post("/secrets", response_model=SecretMetadata, status_code=201)
def register_secret(
    payload: SecretRegisterRequest,
    x_user_role: str | None = Header(default="admin"),
) -> SecretMetadata:
    role = _require_role(x_user_role, ADMIN_ROLES)
    return get_deployment_service().register_secret(payload, actor=role)


@router.post("/secrets/{key_name}/rotate", response_model=SecretMetadata)
def rotate_secret(
    key_name: str,
    x_user_role: str | None = Header(default="admin"),
) -> SecretMetadata:
    role = _require_role(x_user_role, ADMIN_ROLES)
    try:
        return get_deployment_service().rotate_secret(key_name, actor=role)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/preflight", response_model=PreflightReport)
def run_preflight(
    environment: EnvironmentTier = Query(default=EnvironmentTier.PRODUCTION),
    x_user_role: str | None = Header(default="admin"),
) -> PreflightReport:
    _require_role(x_user_role, READ_ROLES)
    return get_deployment_service().run_preflight(environment=environment)


@router.get("/audit", response_model=list[DeploymentAuditEntry])
def list_audit_log(
    limit: int = Query(default=50, ge=1, le=200),
    x_user_role: str | None = Header(default="admin"),
) -> list[DeploymentAuditEntry]:
    _require_role(x_user_role, READ_ROLES)
    return get_deployment_service().list_audit_log(limit=limit)
