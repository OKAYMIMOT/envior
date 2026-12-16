"""FastAPI routes for PR 1.31 (PR 03) — Household identity, privacy-minimized records, and duplicate handling."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query

from app.household_identity import (
    DEFAULT_RETENTION_DAYS,
    DuplicateCheckRequest,
    DuplicateWarning,
    HouseholdCorrectionRequest,
    HouseholdIdentityCreate,
    HouseholdIdentityCreateResponse,
    HouseholdIdentityPolicy,
    HouseholdIdentityRecord,
    IdentityAuditEvent,
    IdentityDomainError,
    MergeProposalCreate,
    MergeProposalRecord,
    MergeProposalReview,
    MergeProposalStatus,
    RetentionActionRequest,
    RetentionActionResult,
    household_identity_service,
)


router = APIRouter(prefix="/api/v1/household-identity", tags=["household-identity-pr03"])


def _to_http(exc: IdentityDomainError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/policy", response_model=HouseholdIdentityPolicy)
def get_identity_policy() -> HouseholdIdentityPolicy:
    return household_identity_service.get_policy()


@router.post("/duplicates/check", response_model=list[DuplicateWarning])
def check_duplicate_households(
    payload: DuplicateCheckRequest,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> list[DuplicateWarning]:
    try:
        return household_identity_service.check_duplicates(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            payload=payload,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.post("/households", response_model=HouseholdIdentityCreateResponse, status_code=201)
def create_household_identity(
    payload: HouseholdIdentityCreate,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> HouseholdIdentityCreateResponse:
    try:
        return household_identity_service.create_household(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            payload=payload,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.get("/households", response_model=list[HouseholdIdentityRecord])
def search_household_identities(
    q: str | None = Query(default=None),
    zip_code: str | None = Query(default=None),
    preferred_language: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> list[HouseholdIdentityRecord]:
    try:
        return household_identity_service.search_households(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            q=q,
            zip_code=zip_code,
            preferred_language=preferred_language,
            include_inactive=include_inactive,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.get("/households/{household_id}", response_model=HouseholdIdentityRecord)
def get_household_identity(
    household_id: str,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> HouseholdIdentityRecord:
    try:
        return household_identity_service.get_household(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            household_id=household_id,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.patch("/households/{household_id}/correct", response_model=HouseholdIdentityRecord)
def correct_household_identity(
    household_id: str,
    payload: HouseholdCorrectionRequest,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> HouseholdIdentityRecord:
    try:
        return household_identity_service.correct_household(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            household_id=household_id,
            payload=payload,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.post("/merges/propose", response_model=MergeProposalRecord, status_code=201)
def propose_household_merge(
    payload: MergeProposalCreate,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> MergeProposalRecord:
    try:
        return household_identity_service.propose_merge(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            payload=payload,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.get("/merges", response_model=list[MergeProposalRecord])
def list_household_merges(
    status: MergeProposalStatus | None = Query(default=None),
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> list[MergeProposalRecord]:
    try:
        return household_identity_service.list_merge_proposals(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            status=status,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.post("/merges/{proposal_id}/review", response_model=MergeProposalRecord)
def review_household_merge(
    proposal_id: str,
    payload: MergeProposalReview,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="coord-1"),
    x_actor_role: str = Header(default="public"),
) -> MergeProposalRecord:
    try:
        return household_identity_service.review_merge(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            proposal_id=proposal_id,
            payload=payload,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.get("/households/{household_id}/export")
def export_household_identity(
    household_id: str,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="coord-1"),
    x_actor_role: str = Header(default="public"),
) -> dict:
    try:
        return household_identity_service.export_household(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            household_id=household_id,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.post("/households/{household_id}/retention-action", response_model=RetentionActionResult)
def run_retention_action(
    household_id: str,
    payload: RetentionActionRequest,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="coord-1"),
    x_actor_role: str = Header(default="public"),
) -> RetentionActionResult:
    try:
        return household_identity_service.execute_retention_action(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            household_id=household_id,
            payload=payload,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.get("/retention/candidates", response_model=list[HouseholdIdentityRecord])
def list_retention_candidates(
    inactive_days: int = Query(default=DEFAULT_RETENTION_DAYS, ge=0, le=3650),
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> list[HouseholdIdentityRecord]:
    try:
        return household_identity_service.list_retention_candidates(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            inactive_days=inactive_days,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc


@router.get("/audit", response_model=list[IdentityAuditEvent])
def list_identity_audit_events(
    limit: int = Query(default=50, ge=1, le=200),
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> list[IdentityAuditEvent]:
    try:
        return household_identity_service.list_audit_events(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            limit=limit,
        )
    except IdentityDomainError as exc:
        raise _to_http(exc) from exc
