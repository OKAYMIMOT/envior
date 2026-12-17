"""FastAPI routes for PR 1.32 (PR 04) — Intake workflow completion."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query, Request

from app.intake_workflow import (
    IntakeCategory,
    IntakeSource,
    IntakeStatus,
    IntakeWorkflowError,
    LinkHouseholdRequest,
    MissingInfoRequest,
    PrivacyNoticeResponse,
    PublicDraftCreate,
    PublicDraftUpdate,
    PublicIntakeReceipt,
    PublicIntakeSubmit,
    StaffIntakeCreate,
    StaffIntakeRecord,
    UrgencyLevel,
    intake_workflow_service,
)


router = APIRouter(prefix="/api/v1/intake", tags=["intake-workflow-pr04"])


def _to_http(exc: IntakeWorkflowError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def _client_key(request: Request, x_client_ip: str | None) -> str:
    if x_client_ip and x_client_ip.strip():
        return x_client_ip.strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


@router.get("/public/privacy-notice", response_model=PrivacyNoticeResponse)
def get_public_privacy_notice() -> PrivacyNoticeResponse:
    return intake_workflow_service.get_privacy_notice()


@router.post("/public/drafts", response_model=PublicIntakeReceipt, status_code=201)
def create_public_draft(
    payload: PublicDraftCreate,
    request: Request,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_client_ip: str | None = Header(default=None),
) -> PublicIntakeReceipt:
    try:
        return intake_workflow_service.create_public_draft(
            tenant_id=x_tenant_id,
            client_key=_client_key(request, x_client_ip),
            payload=payload,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc


@router.patch("/public/drafts/{request_id}", response_model=PublicIntakeReceipt)
def update_public_draft(
    request_id: str,
    payload: PublicDraftUpdate,
    request: Request,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_resume_token: str | None = Header(default=None),
    x_client_ip: str | None = Header(default=None),
) -> PublicIntakeReceipt:
    try:
        return intake_workflow_service.update_public_draft(
            tenant_id=x_tenant_id,
            client_key=_client_key(request, x_client_ip),
            request_id=request_id,
            resume_token=x_resume_token,
            payload=payload,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc


@router.post("/public/submit", response_model=PublicIntakeReceipt, status_code=201)
def submit_public_intake(
    payload: PublicIntakeSubmit,
    request: Request,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_resume_token: str | None = Header(default=None),
    x_client_ip: str | None = Header(default=None),
) -> PublicIntakeReceipt:
    try:
        return intake_workflow_service.submit_public_intake(
            tenant_id=x_tenant_id,
            client_key=_client_key(request, x_client_ip),
            payload=payload,
            resume_token=x_resume_token,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc


@router.get("/public/status/{reference_code}", response_model=PublicIntakeReceipt)
def get_public_status(
    reference_code: str,
    request: Request,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_resume_token: str | None = Header(default=None),
    x_client_ip: str | None = Header(default=None),
) -> PublicIntakeReceipt:
    try:
        return intake_workflow_service.get_public_status(
            tenant_id=x_tenant_id,
            client_key=_client_key(request, x_client_ip),
            reference_code=reference_code,
            resume_token=x_resume_token,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc


@router.post("/staff/drafts", response_model=StaffIntakeRecord, status_code=201)
def create_staff_draft(
    payload: StaffIntakeCreate,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> StaffIntakeRecord:
    try:
        return intake_workflow_service.create_staff_intake(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            payload=payload,
            as_draft=True,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc


@router.post("/staff/submit", response_model=StaffIntakeRecord, status_code=201)
def submit_staff_intake(
    payload: StaffIntakeCreate,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> StaffIntakeRecord:
    try:
        return intake_workflow_service.create_staff_intake(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            payload=payload,
            as_draft=False,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc


@router.post("/staff/requests/{request_id}/request-info", response_model=StaffIntakeRecord)
def request_missing_info(
    request_id: str,
    payload: MissingInfoRequest,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> StaffIntakeRecord:
    try:
        return intake_workflow_service.request_missing_info(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            request_id=request_id,
            payload=payload,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc


@router.post("/staff/requests/{request_id}/link-household", response_model=StaffIntakeRecord)
def link_household(
    request_id: str,
    payload: LinkHouseholdRequest,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_id: str = Header(default="staff-1"),
    x_actor_role: str = Header(default="public"),
) -> StaffIntakeRecord:
    try:
        return intake_workflow_service.link_household(
            tenant_id=x_tenant_id,
            actor_id=x_actor_id,
            actor_role=x_actor_role,
            request_id=request_id,
            payload=payload,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc


@router.get("/staff/requests", response_model=list[StaffIntakeRecord])
def list_staff_requests(
    status: IntakeStatus | None = Query(default=None),
    urgency: UrgencyLevel | None = Query(default=None),
    source: IntakeSource | None = Query(default=None),
    category: IntakeCategory | None = Query(default=None),
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> list[StaffIntakeRecord]:
    try:
        return intake_workflow_service.list_staff_requests(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            status=status,
            urgency=urgency,
            source=source,
            category=category,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc


@router.get("/staff/requests/{request_id}", response_model=StaffIntakeRecord)
def get_staff_request(
    request_id: str,
    x_tenant_id: str = Header(default="big-bear-main"),
    x_actor_role: str = Header(default="public"),
) -> StaffIntakeRecord:
    try:
        return intake_workflow_service.get_staff_request(
            tenant_id=x_tenant_id,
            actor_role=x_actor_role,
            request_id=request_id,
        )
    except IntakeWorkflowError as exc:
        raise _to_http(exc) from exc
