"""FastAPI routes for PR QA-32 Referral and Partner Management."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query

from app.referral_models import (
    ActorRole,
    CommunicationEntryCreate,
    ConsentUpdate,
    FollowUpUpdate,
    OutcomeCreate,
    PartnerCreate,
    PartnerDispatchResult,
    PartnerRecord,
    PartnerStatus,
    PartnerUpdate,
    ReferralCategory,
    ReferralCloseRequest,
    ReferralCreate,
    ReferralRecord,
    ReferralStatus,
    ReferralStatusUpdate,
    StaffAssignmentUpdate,
)
from app.referral_service import ReferralError, referral_service

router = APIRouter(prefix="/api/v1", tags=["referrals-and-partners"])


def _parse_role(x_actor_role: str | None) -> ActorRole:
    raw = (x_actor_role or ActorRole.STAFF.value).strip().lower()
    try:
        return ActorRole(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid X-Actor-Role '{raw}'. Allowed: {[r.value for r in ActorRole]}",
        ) from exc


def _actor_id(x_actor_id: str | None) -> str:
    return (x_actor_id or "staff-local").strip() or "staff-local"


def _handle_domain_error(exc: ReferralError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


# ------------------------------------------------------------------
# Categories & Partners
# ------------------------------------------------------------------
@router.get("/referrals/categories", response_model=list[str])
def list_referral_categories() -> list[str]:
    return referral_service.list_categories()


@router.get("/partners", response_model=list[PartnerRecord])
def list_partners(
    category: ReferralCategory | None = Query(default=None),
    status: PartnerStatus | None = Query(default=None),
    x_actor_role: str | None = Header(default=None),
) -> list[PartnerRecord]:
    try:
        return referral_service.list_partners(
            actor_role=_parse_role(x_actor_role), category=category, status=status
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/partners", response_model=PartnerRecord, status_code=201)
def create_partner(
    payload: PartnerCreate,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> PartnerRecord:
    try:
        return referral_service.create_partner(
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/partners/{partner_id}", response_model=PartnerRecord)
def get_partner(
    partner_id: str,
    x_actor_role: str | None = Header(default=None),
) -> PartnerRecord:
    try:
        return referral_service.get_partner(
            partner_id=partner_id, actor_role=_parse_role(x_actor_role)
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.patch("/partners/{partner_id}", response_model=PartnerRecord)
def update_partner(
    partner_id: str,
    payload: PartnerUpdate,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> PartnerRecord:
    try:
        return referral_service.update_partner(
            partner_id=partner_id,
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


# ------------------------------------------------------------------
# Referrals
# ------------------------------------------------------------------
@router.get("/referrals", response_model=list[ReferralRecord])
def list_referrals(
    status: ReferralStatus | None = Query(default=None),
    category: ReferralCategory | None = Query(default=None),
    partner_id: str | None = Query(default=None),
    assigned_staff_id: str | None = Query(default=None),
    overdue_follow_up: bool = Query(default=False),
    x_actor_role: str | None = Header(default=None),
) -> list[ReferralRecord]:
    try:
        return referral_service.list_referrals(
            actor_role=_parse_role(x_actor_role),
            status=status,
            category=category,
            partner_id=partner_id,
            assigned_staff_id=assigned_staff_id,
            overdue_follow_up=overdue_follow_up,
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/referrals", response_model=ReferralRecord, status_code=201)
def create_referral(
    payload: ReferralCreate,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> ReferralRecord:
    try:
        return referral_service.create_referral(
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/referrals/{referral_id}", response_model=ReferralRecord)
def get_referral(
    referral_id: str,
    x_actor_role: str | None = Header(default=None),
) -> ReferralRecord:
    try:
        return referral_service.get_referral(
            referral_id=referral_id, actor_role=_parse_role(x_actor_role)
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.patch("/referrals/{referral_id}/status", response_model=ReferralRecord)
def update_referral_status(
    referral_id: str,
    payload: ReferralStatusUpdate,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> ReferralRecord:
    try:
        return referral_service.update_status(
            referral_id=referral_id,
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.patch("/referrals/{referral_id}/follow-up", response_model=ReferralRecord)
def update_referral_follow_up(
    referral_id: str,
    payload: FollowUpUpdate,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> ReferralRecord:
    try:
        return referral_service.update_follow_up(
            referral_id=referral_id,
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.patch("/referrals/{referral_id}/assign", response_model=ReferralRecord)
def assign_referral_staff(
    referral_id: str,
    payload: StaffAssignmentUpdate,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> ReferralRecord:
    try:
        return referral_service.assign_staff(
            referral_id=referral_id,
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.patch("/referrals/{referral_id}/consent", response_model=ReferralRecord)
def update_referral_consent(
    referral_id: str,
    payload: ConsentUpdate,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> ReferralRecord:
    try:
        return referral_service.update_consent(
            referral_id=referral_id,
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/referrals/{referral_id}/communications", response_model=ReferralRecord)
def add_referral_communication(
    referral_id: str,
    payload: CommunicationEntryCreate,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> ReferralRecord:
    try:
        return referral_service.add_communication(
            referral_id=referral_id,
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/referrals/{referral_id}/outcome", response_model=ReferralRecord)
def record_referral_outcome(
    referral_id: str,
    payload: OutcomeCreate,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> ReferralRecord:
    try:
        return referral_service.record_outcome(
            referral_id=referral_id,
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/referrals/{referral_id}/close", response_model=ReferralRecord)
def close_referral(
    referral_id: str,
    payload: ReferralCloseRequest,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> ReferralRecord:
    try:
        return referral_service.close_referral(
            referral_id=referral_id,
            payload=payload,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/referrals/{referral_id}/dispatch", response_model=PartnerDispatchResult)
def dispatch_referral_to_partner(
    referral_id: str,
    x_actor_role: str | None = Header(default=None),
    x_actor_id: str | None = Header(default=None),
) -> PartnerDispatchResult:
    try:
        return referral_service.dispatch_to_partner(
            referral_id=referral_id,
            actor_id=_actor_id(x_actor_id),
            actor_role=_parse_role(x_actor_role),
        )
    except ReferralError as exc:
        raise _handle_domain_error(exc) from exc
