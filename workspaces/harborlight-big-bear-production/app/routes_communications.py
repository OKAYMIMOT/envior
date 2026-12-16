"""FastAPI routes for Communications and Consent (PR 1.12 / Roadmap 6.9)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.communications import (
    CommAuditEntry,
    CommError,
    CommRole,
    ConsentGrantRequest,
    ConsentRecord,
    ConsentRevokeRequest,
    DeliveryStatus,
    MessageAuthorizeRequest,
    MessageDraftRequest,
    MessagePreviewRequest,
    MessagePreviewResponse,
    MessageRecord,
    MessageRetryRequest,
    MessageTemplate,
    TemplateApproveRequest,
    TemplateCreateRequest,
    communications_service,
)

router = APIRouter(prefix="/api/v1/communications", tags=["communications"])


@router.post("/consents", response_model=ConsentRecord, status_code=201)
def grant_consent(payload: ConsentGrantRequest) -> ConsentRecord:
    """Record explicit recipient consent for a channel and purpose."""
    try:
        return communications_service.grant_consent(payload)
    except CommError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/consents/revoke", response_model=List[ConsentRecord])
def revoke_consent(payload: ConsentRevokeRequest) -> List[ConsentRecord]:
    """Revoke consent for a specific purpose or opt out of an entire channel."""
    try:
        return communications_service.revoke_consent(payload)
    except CommError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/consents", response_model=List[ConsentRecord])
def list_consents(recipient_id: Optional[str] = Query(default=None)) -> List[ConsentRecord]:
    """List recorded consent states, optionally filtered by recipient."""
    return communications_service.list_consents(recipient_id=recipient_id)


@router.post("/templates", response_model=MessageTemplate, status_code=201)
def create_template(payload: TemplateCreateRequest) -> MessageTemplate:
    """Create a message template (unapproved until explicitly approved)."""
    try:
        return communications_service.create_template(payload)
    except CommError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/templates/{template_id}/approve", response_model=MessageTemplate)
def approve_template(template_id: str, payload: TemplateApproveRequest) -> MessageTemplate:
    """Approve a message template for outbound communications."""
    try:
        return communications_service.approve_template(template_id, payload)
    except CommError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/templates", response_model=List[MessageTemplate])
def list_templates(approved_only: bool = Query(default=False)) -> List[MessageTemplate]:
    """List message templates."""
    return communications_service.list_templates(approved_only=approved_only)


@router.post("/preview", response_model=MessagePreviewResponse)
def preview_message(payload: MessagePreviewRequest) -> MessagePreviewResponse:
    """Render a template preview and check recipient consent without sending."""
    try:
        return communications_service.preview_message(payload)
    except CommError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/messages", response_model=MessageRecord, status_code=201)
def draft_message(payload: MessageDraftRequest) -> MessageRecord:
    """Queue an outbound message pending human authorization (idempotent)."""
    try:
        return communications_service.draft_message(payload)
    except CommError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/messages/{message_id}/authorize", response_model=MessageRecord)
def authorize_message(message_id: str, payload: MessageAuthorizeRequest) -> MessageRecord:
    """Authorize (and optionally send) a queued message as a human staff member."""
    try:
        return communications_service.authorize_message(message_id, payload)
    except CommError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/messages/{message_id}/retry", response_model=MessageRecord)
def retry_message(message_id: str, payload: MessageRetryRequest) -> MessageRecord:
    """Safely retry a failed message after re-verifying consent and retry limits."""
    try:
        return communications_service.retry_message(message_id, payload)
    except CommError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/messages", response_model=List[MessageRecord])
def list_messages(
    status: Optional[DeliveryStatus] = Query(default=None),
    viewer_role: CommRole = Query(default=CommRole.VIEWER),
) -> List[MessageRecord]:
    """List outbound messages with destination masked for non-staff viewers."""
    return communications_service.list_messages(status=status, viewer_role=viewer_role)


@router.get("/audit", response_model=List[CommAuditEntry])
def list_audit() -> List[CommAuditEntry]:
    """Return the immutable communications and consent audit trail."""
    return communications_service.list_audit()


@router.get("/summary")
def get_summary() -> Dict[str, Any]:
    """Return operational summary counts for communications and consent."""
    return communications_service.summary_metrics()
