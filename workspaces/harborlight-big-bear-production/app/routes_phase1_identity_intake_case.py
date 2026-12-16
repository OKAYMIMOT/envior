"""FastAPI API routes for PR 1.30 — Phase 1: Identity, intake, and case management."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException

from app.phase1_identity_intake_case import (
    FieldPolicyValidationRequest,
    FieldPolicyValidationResult,
    IntakePromotionRequest,
    Phase1Error,
    PromotedCaseRecord,
    phase1_service,
)


router = APIRouter(prefix="/api/v1/phase1", tags=["phase1-identity-intake-case"])


def _to_http_error(exc: Phase1Error) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/overview")
def phase1_overview() -> dict[str, Any]:
    readiness = phase1_service.get_readiness_report()
    return {
        "pr": "PR 1.30",
        "phase": readiness["phase"],
        "ready": readiness["ready"],
        "promoted_case_count": readiness["promoted_case_count"],
        "audit_event_count": readiness["audit_event_count"],
        "field_policy_version": "phase1-privacy-min-v1",
    }


@router.get("/field-policy")
def get_field_policy() -> dict[str, Any]:
    return phase1_service.get_field_policy()


@router.post("/field-policy/validate", response_model=FieldPolicyValidationResult)
def validate_field_policy(
    payload: FieldPolicyValidationRequest,
) -> FieldPolicyValidationResult:
    return phase1_service.validate_field_policy(payload)


@router.get("/retention-policy")
def get_retention_policy() -> dict[str, Any]:
    return {
        "policy_version": "phase1-retention-v1",
        "rules": phase1_service.get_retention_policies(),
    }


@router.post("/promote-intake", response_model=PromotedCaseRecord, status_code=201)
def promote_intake_to_case(
    payload: IntakePromotionRequest,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="caseworker-1"),
    x_actor_role: str = Header(default="public"),
) -> PromotedCaseRecord:
    try:
        return phase1_service.promote_intake_to_case(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            payload=payload,
        )
    except Phase1Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/queues")
def get_phase1_queues(
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> dict[str, Any]:
    try:
        return phase1_service.get_queues(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
        )
    except Phase1Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/readiness")
def get_phase1_readiness() -> dict[str, Any]:
    return phase1_service.get_readiness_report()
