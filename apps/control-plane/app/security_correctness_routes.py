"""PR 1.10 — Security is part of correctness API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.security_correctness_engine import security_correctness_engine

router = APIRouter(
    prefix="/api/v1/security-correctness",
    tags=["security-correctness"],
)


class InvariantVerifyRequest(BaseModel):
    proposed_config: dict[str, bool] = Field(
        ...,
        description="Proposed security invariant flags (rls_enforced, auth_required, mfa_enforced, csrf_protected, rbac_enforced).",
    )
    actor: str = "system"
    org_id: str = "platform"


class CrossOrgGrantRequest(BaseModel):
    source_org_id: str
    target_org_id: str
    resource_type: str
    allowed_actions: list[str]
    granted_by: str = "org-admin"
    reason: str = "Explicit partner collaboration"
    ttl_minutes: int = 60


class TenantAccessEvaluateRequest(BaseModel):
    actor_org_id: str
    record_org_id: str
    resource_type: str
    action: str
    actor: str = "staff"
    grant_id: str | None = None


class RegisterSecretRequest(BaseModel):
    org_id: str
    provider: str
    label: str
    secret_value: str
    created_by: str = "admin"


class ScrubLogRequest(BaseModel):
    message: str | None = None
    payload: dict[str, Any] | None = None
    org_id: str = "platform"
    actor: str = "logger"


@router.get("/summary")
def get_security_correctness_summary() -> dict[str, Any]:
    return security_correctness_engine.summary()


@router.post("/invariants/verify")
def verify_security_invariants(req: InvariantVerifyRequest) -> dict[str, Any]:
    return security_correctness_engine.verify_invariants(
        proposed_config=req.proposed_config,
        actor=req.actor,
        org_id=req.org_id,
    )


@router.post("/grants")
def create_cross_org_grant(req: CrossOrgGrantRequest) -> dict[str, Any]:
    try:
        return security_correctness_engine.create_cross_org_grant(
            source_org_id=req.source_org_id,
            target_org_id=req.target_org_id,
            resource_type=req.resource_type,
            allowed_actions=req.allowed_actions,
            granted_by=req.granted_by,
            reason=req.reason,
            ttl_minutes=req.ttl_minutes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tenant-access/evaluate")
def evaluate_tenant_access(req: TenantAccessEvaluateRequest) -> dict[str, Any]:
    return security_correctness_engine.evaluate_tenant_access(
        actor_org_id=req.actor_org_id,
        record_org_id=req.record_org_id,
        resource_type=req.resource_type,
        action=req.action,
        actor=req.actor,
        grant_id=req.grant_id,
    )


@router.post("/secrets/register")
def register_external_secret(req: RegisterSecretRequest) -> dict[str, Any]:
    try:
        return security_correctness_engine.register_secret(
            org_id=req.org_id,
            provider=req.provider,
            label=req.label,
            secret_value=req.secret_value,
            created_by=req.created_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/logs/scrub")
def scrub_log_entry(req: ScrubLogRequest) -> dict[str, Any]:
    return security_correctness_engine.scrub_log(
        message=req.message,
        payload=req.payload,
        org_id=req.org_id,
        actor=req.actor,
    )


@router.get("/audit")
def list_security_correctness_audit(limit: int = 50) -> dict[str, Any]:
    events = security_correctness_engine.list_audit_events(limit=limit)
    return {"events": events, "count": len(events)}
