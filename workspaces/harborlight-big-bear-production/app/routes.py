"""FastAPI routes for PR 1.4 — Household identity and intake workflows."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query, Request

from app.models import (
    AuditEvent,
    HouseholdCreate,
    HouseholdCreateResponse,
    HouseholdMergeRequest,
    HouseholdMergeResult,
    HouseholdRecord,
    HouseholdUpdate,
    IntakeCreate,
    IntakeRecord,
    IntakeUpdate,
    PrivacyNotice,
    PublicIntakeReceipt,
    PublicIntakeRequest,
)
from app.store import PRIVACY_NOTICE, DomainError, store


router = APIRouter(prefix="/api/v1", tags=["household-intake"])


def _handle_domain_error(exc: DomainError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "harborlight-big-bear-production", "pr": "PR 1.4"}


@router.get("/public/privacy-notice", response_model=PrivacyNotice)
def get_privacy_notice() -> PrivacyNotice:
    return PRIVACY_NOTICE


@router.post("/public/intake", response_model=PublicIntakeReceipt, status_code=201)
def submit_public_intake(
    payload: PublicIntakeRequest,
    request: Request,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_client_id: str | None = Header(default=None),
) -> PublicIntakeReceipt:
    client_host = request.client.host if request.client else "unknown"
    client_key = x_client_id or client_host
    try:
        return store.submit_public_intake(
            tenant_id=x_tenant_id,
            client_key=client_key,
            payload=payload,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/households", response_model=HouseholdCreateResponse, status_code=201)
def create_household(
    payload: HouseholdCreate,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> HouseholdCreateResponse:
    try:
        return store.create_household(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            payload=payload,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/households", response_model=list[HouseholdRecord])
def search_households(
    q: str | None = Query(default=None),
    zip_code: str | None = Query(default=None),
    include_merged: bool = Query(default=False),
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> list[HouseholdRecord]:
    try:
        return store.search_households(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            q=q,
            zip_code=zip_code,
            include_merged=include_merged,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/households/{household_id}", response_model=HouseholdRecord)
def get_household(
    household_id: str,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> HouseholdRecord:
    try:
        return store.get_household(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            household_id=household_id,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.patch("/households/{household_id}", response_model=HouseholdRecord)
def update_household(
    household_id: str,
    payload: HouseholdUpdate,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> HouseholdRecord:
    try:
        return store.update_household(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            household_id=household_id,
            payload=payload,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/households/merge", response_model=HouseholdMergeResult)
def merge_households(
    payload: HouseholdMergeRequest,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="coord-1"),
    x_actor_role: str = Header(default="public"),
) -> HouseholdMergeResult:
    try:
        return store.merge_households(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            payload=payload,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/households/{household_id}/export")
def export_household(
    household_id: str,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> dict:
    try:
        return store.export_household(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            household_id=household_id,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/intakes", response_model=IntakeRecord, status_code=201)
def create_staff_intake(
    payload: IntakeCreate,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> IntakeRecord:
    try:
        return store.create_staff_intake(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            payload=payload,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/intakes", response_model=list[IntakeRecord])
def list_intakes(
    status: str | None = Query(default=None),
    urgency: str | None = Query(default=None),
    source: str | None = Query(default=None),
    household_id: str | None = Query(default=None),
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> list[IntakeRecord]:
    try:
        return store.list_intakes(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            status=status,
            urgency=urgency,
            source=source,
            household_id=household_id,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/intakes/{intake_id}", response_model=IntakeRecord)
def get_intake(
    intake_id: str,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> IntakeRecord:
    try:
        return store.get_intake(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            intake_id=intake_id,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.patch("/intakes/{intake_id}", response_model=IntakeRecord)
def update_intake(
    intake_id: str,
    payload: IntakeUpdate,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> IntakeRecord:
    try:
        return store.update_intake(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            intake_id=intake_id,
            payload=payload,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/audit", response_model=list[AuditEvent])
def list_audit_events(
    limit: int = Query(default=50, ge=1, le=200),
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> list[AuditEvent]:
    try:
        return store.list_audit_events(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            limit=limit,
        )
    except DomainError as exc:
        raise _handle_domain_error(exc) from exc
