"""FastAPI routes for organization configuration management, validation, and auditing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.config_store import CONFIG_SECTIONS, OrganizationConfigStore
from app.org_config import (
    ConfigAuditEntry,
    OrganizationConfig,
    ValidationResult,
    validate_organization_config,
)

ALLOWED_ADMIN_ROLES = {"admin", "org_admin", "super_admin"}


class AdminActor(BaseModel):
    actor_id: str
    actor_role: str


class SectionUpdateRequest(BaseModel):
    value: Any
    reason: str = Field(default="")


class FullConfigUpdateRequest(BaseModel):
    config: OrganizationConfig
    reason: str = Field(default="")


class ConfigUpdateResponse(BaseModel):
    config: OrganizationConfig
    validation: ValidationResult
    audit_entry: ConfigAuditEntry


def get_config_store(request: Request) -> OrganizationConfigStore:
    store = getattr(request.app.state, "org_config_store", None)
    if store is None:
        store = OrganizationConfigStore()
        request.app.state.org_config_store = store
    return store


def require_authorized_admin(
    x_admin_role: str | None = Header(default=None, alias="X-Admin-Role"),
    x_actor_id: str | None = Header(default=None, alias="X-Actor-Id"),
) -> AdminActor:
    """Enforce that only authorized administrators can mutate organization settings."""
    role = (x_admin_role or "").strip().lower()
    actor = (x_actor_id or "").strip()
    if role not in ALLOWED_ADMIN_ROLES or not actor:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Authorized administrator credentials required "
                "(provide X-Admin-Role in {admin, org_admin, super_admin} and X-Actor-Id)."
            ),
        )
    return AdminActor(actor_id=actor, actor_role=role)


router = APIRouter(prefix="/api/v1/organization", tags=["organization-configuration"])


@router.get("/config", response_model=OrganizationConfig)
def read_organization_config(
    store: OrganizationConfigStore = Depends(get_config_store),
) -> OrganizationConfig:
    """Return the current organization configuration."""
    return store.get_config()


@router.put("/config", response_model=ConfigUpdateResponse)
def replace_organization_config(
    payload: FullConfigUpdateRequest,
    actor: AdminActor = Depends(require_authorized_admin),
    store: OrganizationConfigStore = Depends(get_config_store),
) -> ConfigUpdateResponse:
    """Validate and replace the full organization configuration (admin only)."""
    updated, validation, audit_entry = store.update_config(
        payload.config,
        actor_id=actor.actor_id,
        actor_role=actor.actor_role,
        reason=payload.reason,
    )
    if not validation.valid or audit_entry is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Organization configuration validation failed.",
                "validation": validation.model_dump(),
            },
        )
    return ConfigUpdateResponse(
        config=updated,
        validation=validation,
        audit_entry=audit_entry,
    )


@router.patch("/config/{section}", response_model=ConfigUpdateResponse)
def update_organization_section(
    section: str,
    payload: SectionUpdateRequest,
    actor: AdminActor = Depends(require_authorized_admin),
    store: OrganizationConfigStore = Depends(get_config_store),
) -> ConfigUpdateResponse:
    """Update a single configuration section (profile, branding, contact, etc.)."""
    if section not in CONFIG_SECTIONS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown configuration section '{section}'. Valid sections: {list(CONFIG_SECTIONS)}",
        )
    try:
        updated, validation, audit_entry = store.patch_section(
            section,
            payload.value,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
            reason=payload.reason,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid payload for section '{section}': {exc}",
        ) from exc

    if not validation.valid or audit_entry is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": f"Validation failed after updating section '{section}'.",
                "validation": validation.model_dump(),
            },
        )
    return ConfigUpdateResponse(
        config=updated,
        validation=validation,
        audit_entry=audit_entry,
    )


@router.post("/validate", response_model=ValidationResult)
def validate_configuration_payload(config: OrganizationConfig) -> ValidationResult:
    """Validate a candidate organization configuration without saving it."""
    return validate_organization_config(config)


@router.get("/audit", response_model=list[ConfigAuditEntry])
def list_configuration_audit_log(
    limit: int = Query(default=50, ge=1, le=500),
    actor: AdminActor = Depends(require_authorized_admin),
    store: OrganizationConfigStore = Depends(get_config_store),
) -> list[ConfigAuditEntry]:
    """Return the immutable configuration change audit log (admin only)."""
    _ = actor
    return store.get_audit_log(limit=limit)


ORG_ADMIN_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Organization Configuration</title>
</head>
<body>
  <h1>Harborlight — Organization Configuration</h1>
  <p>Manage organization profile, branding, contact, hours, locations, schedules, categories, storage, language, and policies via <code>/api/v1/organization/config</code>.</p>
</body>
</html>
"""


@router.get("/ui", response_class=HTMLResponse)
def organization_admin_ui() -> HTMLResponse:
    """Serve the Organization Configuration Admin UI."""
    return HTMLResponse(content=ORG_ADMIN_UI_HTML)


def create_org_app(data_dir: Path | str | None = None) -> FastAPI:
    """Create a standalone FastAPI app for organization configuration testing."""
    app = FastAPI(title="Harborlight — Organization Configuration API", version="0.24.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.org_config_store = OrganizationConfigStore(data_dir=data_dir)
    app.include_router(router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
