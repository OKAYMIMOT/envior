"""FastAPI routes for PR QA-33 — Communication and Notification Improvements."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query

from app.communication_models import (
    ChannelType,
    CommunicationAuditEntry,
    CommunicationRecord,
    DeliveryStatus,
    NotificationTemplate,
    OptOutRequest,
    PreferenceUpdate,
    ProviderConfig,
    ProviderConfigUpdate,
    RecipientPreference,
    SendCommunicationRequest,
    TemplateCreate,
)
from app.communication_service import (
    CommunicationNotFoundError,
    CommunicationPermissionError,
    CommunicationValidationError,
    get_communication_service,
)

router = APIRouter(prefix="/api/v1/communications", tags=["communications"])


@router.get("/providers", response_model=list[ProviderConfig])
def list_providers() -> list[ProviderConfig]:
    return get_communication_service().list_provider_configs()


@router.put("/providers/{channel}", response_model=ProviderConfig)
def update_provider(
    channel: ChannelType,
    payload: ProviderConfigUpdate,
    x_role: str = Header(default="admin", alias="X-Role"),
) -> ProviderConfig:
    try:
        return get_communication_service().update_provider_config(
            channel, payload, actor_role=x_role
        )
    except CommunicationPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/templates", response_model=list[NotificationTemplate])
def list_templates(
    channel: ChannelType | None = Query(default=None),
) -> list[NotificationTemplate]:
    return get_communication_service().list_templates(channel=channel)


@router.post("/templates", response_model=NotificationTemplate, status_code=201)
def create_template(
    payload: TemplateCreate,
    x_role: str = Header(default="staff", alias="X-Role"),
) -> NotificationTemplate:
    try:
        return get_communication_service().create_template(payload, actor_role=x_role)
    except CommunicationPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CommunicationValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/preferences/{recipient_id}", response_model=RecipientPreference)
def get_preferences(recipient_id: str) -> RecipientPreference:
    return get_communication_service().get_preferences(recipient_id)


@router.put("/preferences/{recipient_id}", response_model=RecipientPreference)
def update_preferences(
    recipient_id: str,
    payload: PreferenceUpdate,
    x_role: str = Header(default="staff", alias="X-Role"),
) -> RecipientPreference:
    try:
        return get_communication_service().update_preferences(
            recipient_id, payload, actor_role=x_role
        )
    except CommunicationPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/opt-out", response_model=RecipientPreference)
def opt_out_recipient(
    payload: OptOutRequest,
    x_role: str = Header(default="staff", alias="X-Role"),
) -> RecipientPreference:
    return get_communication_service().opt_out(payload, actor_role=x_role)


@router.post("/send", response_model=CommunicationRecord, status_code=201)
def send_communication(
    payload: SendCommunicationRequest,
    x_role: str = Header(default="staff", alias="X-Role"),
) -> CommunicationRecord:
    try:
        return get_communication_service().send_communication(payload, actor_role=x_role)
    except CommunicationPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CommunicationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CommunicationValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{message_id}/retry", response_model=CommunicationRecord)
def retry_communication(
    message_id: str,
    x_role: str = Header(default="staff", alias="X-Role"),
) -> CommunicationRecord:
    try:
        return get_communication_service().retry_message(message_id, actor_role=x_role)
    except CommunicationPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CommunicationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CommunicationValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{message_id}/acknowledge", response_model=CommunicationRecord)
def acknowledge_notification(
    message_id: str,
    x_role: str = Header(default="staff", alias="X-Role"),
) -> CommunicationRecord:
    try:
        return get_communication_service().acknowledge_internal_notification(
            message_id, actor_role=x_role
        )
    except CommunicationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CommunicationValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/history", response_model=list[CommunicationRecord])
def list_history(
    recipient_id: str | None = Query(default=None),
    channel: ChannelType | None = Query(default=None),
    status: DeliveryStatus | None = Query(default=None),
) -> list[CommunicationRecord]:
    return get_communication_service().list_history(
        recipient_id=recipient_id,
        channel=channel,
        status=status,
    )


@router.get("/audit", response_model=list[CommunicationAuditEntry])
def list_audit_log(
    message_id: str | None = Query(default=None),
) -> list[CommunicationAuditEntry]:
    return get_communication_service().list_audit_log(message_id=message_id)


@router.get("/{message_id}", response_model=CommunicationRecord)
def get_message(message_id: str) -> CommunicationRecord:
    try:
        return get_communication_service().get_message(message_id)
    except CommunicationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
