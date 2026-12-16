"""API routes for PR 1.19 (9.1): Environment configuration, validation, readiness, platforms, and runbook."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.environment_install import (
    EnvironmentConfig,
    evaluate_readiness,
    get_operator_runbook,
    get_supported_platforms,
    redact_config_for_diagnostics,
    validate_environment_config,
)

router = APIRouter(prefix="/api/v1/environment", tags=["environment-install"])


class EnvironmentValidationRequest(BaseModel):
    env: str = Field(default="development")
    database_url: str = Field(default="sqlite:///./harborlight_dev.db")
    secret_key: str = Field(default="dev-secret-key")
    debug: bool = Field(default=True)
    tls_enabled: bool = Field(default=False)
    session_cookie_secure: bool = Field(default=False)
    session_cookie_httponly: bool = Field(default=True)
    session_cookie_samesite: str = Field(default="lax")
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    db_role_mode: str = Field(default="app_rw")
    object_storage_role_mode: str = Field(default="scoped_rw")
    demo_data_isolated: bool = Field(default=True)
    dependency_pin_policy: str = Field(default="pinned-lockfile")
    extra_secrets: dict[str, str] = Field(default_factory=dict)


@router.get("/profile")
def get_environment_profile() -> dict[str, Any]:
    """Return active environment profile with all secrets redacted."""
    cfg = EnvironmentConfig.from_env()
    validation = validate_environment_config(cfg)
    return {
        "env": cfg.env,
        "valid": validation.valid,
        "redacted_config": redact_config_for_diagnostics(cfg),
        "warnings": validation.warnings,
    }


@router.post("/validate")
def validate_environment(payload: EnvironmentValidationRequest) -> dict[str, Any]:
    """Validate a proposed environment configuration against startup and production guardrails."""
    cfg = EnvironmentConfig(
        env=payload.env.strip().lower(),
        database_url=payload.database_url.strip(),
        secret_key=payload.secret_key.strip(),
        debug=payload.debug,
        tls_enabled=payload.tls_enabled,
        session_cookie_secure=payload.session_cookie_secure,
        session_cookie_httponly=payload.session_cookie_httponly,
        session_cookie_samesite=payload.session_cookie_samesite.strip().lower(),
        allowed_hosts=tuple(h.strip() for h in payload.allowed_hosts if h.strip()),
        db_role_mode=payload.db_role_mode.strip().lower(),
        object_storage_role_mode=payload.object_storage_role_mode.strip().lower(),
        demo_data_isolated=payload.demo_data_isolated,
        dependency_pin_policy=payload.dependency_pin_policy.strip(),
        extra_secrets=dict(payload.extra_secrets),
    )
    return validate_environment_config(cfg).to_dict()


@router.get("/readiness")
def get_readiness() -> dict[str, Any]:
    """Return service readiness and startup validation posture without exposing secrets."""
    return evaluate_readiness()


@router.get("/platforms")
def get_platforms() -> dict[str, Any]:
    """Return supported OS, runtime, database, browser versions, and dependency policy."""
    return get_supported_platforms()


@router.get("/runbook")
def get_runbook() -> dict[str, Any]:
    """Return operator runbook for install, lifecycle, health checks, migrations, rollback, and support."""
    return get_operator_runbook()
