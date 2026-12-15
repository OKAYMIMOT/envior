"""FastAPI routes for PR 1.13 — Tenant Ownership & Forced RLS Enforcement."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.tenant_ownership_engine import get_tenant_ownership_engine

router = APIRouter(prefix="/api/v1/tenant-ownership", tags=["tenant-ownership"])


class RegisterRecordRequest(BaseModel):
    table_name: str = Field(..., min_length=1)
    owner_org_id: str = Field(..., min_length=1)
    resource_type: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    created_by: str = Field(..., min_length=1)
    record_id: str | None = None


class RegisterPolicyRequest(BaseModel):
    table_name: str = Field(..., min_length=1)
    tenant_column: str = Field(default="organization_id", min_length=1)
    rls_enabled: bool = True
    rls_forced: bool = True
    policy_name: str | None = None
    policy_expression: str | None = None
    owner_fk_enforced: bool = True


class EvaluateAccessRequest(BaseModel):
    actor_user_id: str = Field(..., min_length=1)
    session_org_id: str = Field(..., min_length=1)
    record_id: str = Field(..., min_length=1)
    action: str = Field(default="read")
    simulate_bypass_rls: bool = False


class CrossTenantGrantRequest(BaseModel):
    source_org_id: str = Field(..., min_length=1)
    target_org_id: str = Field(..., min_length=1)
    record_id: str = Field(..., min_length=1)
    allowed_actions: list[str] = Field(default_factory=lambda: ["read"])
    granted_by: str = Field(..., min_length=1)


@router.get("/summary")
def get_tenant_ownership_summary() -> dict[str, Any]:
    engine = get_tenant_ownership_engine()
    return engine.get_summary()


@router.post("/records")
def register_owned_record(payload: RegisterRecordRequest) -> dict[str, Any]:
    engine = get_tenant_ownership_engine()
    try:
        rec = engine.register_owned_record(
            table_name=payload.table_name,
            owner_org_id=payload.owner_org_id,
            resource_type=payload.resource_type,
            label=payload.label,
            created_by=payload.created_by,
            record_id=payload.record_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return rec.to_dict()


@router.post("/policies")
def register_table_policy(payload: RegisterPolicyRequest) -> dict[str, Any]:
    engine = get_tenant_ownership_engine()
    policy = engine.register_table_policy(
        table_name=payload.table_name,
        tenant_column=payload.tenant_column,
        rls_enabled=payload.rls_enabled,
        rls_forced=payload.rls_forced,
        policy_name=payload.policy_name,
        policy_expression=payload.policy_expression,
        owner_fk_enforced=payload.owner_fk_enforced,
    )
    return policy.to_dict()


@router.post("/evaluate")
def evaluate_tenant_access(payload: EvaluateAccessRequest) -> dict[str, Any]:
    engine = get_tenant_ownership_engine()
    try:
        decision = engine.evaluate_access(
            actor_user_id=payload.actor_user_id,
            session_org_id=payload.session_org_id,
            record_id=payload.record_id,
            action=payload.action,
            simulate_bypass_rls=payload.simulate_bypass_rls,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return decision.to_dict()


@router.post("/grants")
def create_cross_tenant_grant(payload: CrossTenantGrantRequest) -> dict[str, Any]:
    engine = get_tenant_ownership_engine()
    try:
        grant = engine.grant_cross_tenant_access(
            source_org_id=payload.source_org_id,
            target_org_id=payload.target_org_id,
            record_id=payload.record_id,
            allowed_actions=payload.allowed_actions,
            granted_by=payload.granted_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return grant.to_dict()


@router.post("/isolation-suite")
def run_isolation_suite() -> dict[str, Any]:
    engine = get_tenant_ownership_engine()
    return engine.run_isolation_test_suite()
