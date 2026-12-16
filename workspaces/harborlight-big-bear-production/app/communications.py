"""Communications and consent domain service (PR 1.12 / Roadmap 6.9).

Enforces:
- Granular consent by recipient, channel, and purpose with source, timestamp, and revocation.
- Opt-out enforcement in every outbound pathway (draft, authorize, send, retry).
- Approved message templates and non-sending previews.
- Explicit human authorization (AI and viewer roles cannot send or authorize messages).
- Idempotency to prevent duplicate sends.
- Delivery state tracking, provider error / bounce handling, and safe retries.
- Separate test vs. production provider environments with designated test-recipient guardrails.
- Immutable audit trail for every consent and communication event.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple
from uuid import uuid4

from pydantic import BaseModel, Field


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CommError(Exception):
    """Domain error mapped to HTTP status codes by API routes."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class CommRole(str, Enum):
    VIEWER = "viewer"
    AI_ASSISTANT = "ai_assistant"
    STAFF = "staff"
    COORDINATOR = "coordinator"
    DIRECTOR = "director"
    ADMIN = "admin"


AUTHORIZED_HUMAN_ROLES = {
    CommRole.STAFF,
    CommRole.COORDINATOR,
    CommRole.DIRECTOR,
    CommRole.ADMIN,
}

TEMPLATE_APPROVER_ROLES = {
    CommRole.COORDINATOR,
    CommRole.DIRECTOR,
    CommRole.ADMIN,
}


class CommChannel(str, Enum):
    SMS = "sms"
    EMAIL = "email"
    VOICE = "voice"


class CommPurpose(str, Enum):
    APPOINTMENT_REMINDER = "appointment_reminder"
    DISTRIBUTION_UPDATE = "distribution_update"
    INTAKE_FOLLOW_UP = "intake_follow_up"
    EMERGENCY_NOTICE = "emergency_notice"
    GENERAL_OUTREACH = "general_outreach"


class ConsentStatus(str, Enum):
    GRANTED = "granted"
    REVOKED = "revoked"


class DeliveryEnvironment(str, Enum):
    TEST = "test"
    PRODUCTION = "production"


class DeliveryStatus(str, Enum):
    PENDING_AUTHORIZATION = "pending_authorization"
    AUTHORIZED = "authorized"
    SENT = "sent"
    FAILED = "failed"
    BOUNCED = "bounced"
    BLOCKED_OPT_OUT = "blocked_opt_out"


# --- Request / Response Models ---


class ConsentGrantRequest(BaseModel):
    recipient_id: str = Field(..., min_length=1, max_length=100)
    channel: CommChannel
    purpose: CommPurpose
    source: str = Field(..., min_length=1, max_length=100)
    recorded_by: str = Field(..., min_length=1, max_length=100)
    actor_role: CommRole = CommRole.STAFF
    notes: Optional[str] = Field(default=None, max_length=300)


class ConsentRevokeRequest(BaseModel):
    recipient_id: str = Field(..., min_length=1, max_length=100)
    channel: CommChannel
    purpose: Optional[CommPurpose] = None  # None = channel-wide opt-out
    reason: str = Field(default="recipient_opt_out", min_length=1, max_length=200)
    recorded_by: str = Field(..., min_length=1, max_length=100)
    actor_role: CommRole = CommRole.STAFF


class ConsentRecord(BaseModel):
    consent_id: str
    recipient_id: str
    channel: CommChannel
    purpose: CommPurpose
    status: ConsentStatus
    source: str
    recorded_by: str
    recorded_at: datetime
    revoked_at: Optional[datetime] = None
    revoked_by: Optional[str] = None
    revocation_reason: Optional[str] = None
    notes: Optional[str] = None


class TemplateCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    channel: CommChannel
    purpose: CommPurpose
    subject_template: str = Field(default="", max_length=200)
    body_template: str = Field(..., min_length=1, max_length=2000)
    created_by: str = Field(..., min_length=1, max_length=100)
    actor_role: CommRole = CommRole.STAFF


class TemplateApproveRequest(BaseModel):
    approved_by: str = Field(..., min_length=1, max_length=100)
    actor_role: CommRole = CommRole.DIRECTOR


class MessageTemplate(BaseModel):
    template_id: str
    name: str
    channel: CommChannel
    purpose: CommPurpose
    subject_template: str
    body_template: str
    approved: bool = False
    created_by: str
    created_at: datetime
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None


class MessagePreviewRequest(BaseModel):
    recipient_id: str = Field(..., min_length=1, max_length=100)
    template_id: str = Field(..., min_length=1, max_length=100)
    variables: Dict[str, str] = Field(default_factory=dict)


class MessagePreviewResponse(BaseModel):
    template_id: str
    channel: CommChannel
    purpose: CommPurpose
    subject: str
    body: str
    consent_valid: bool
    consent_reason: str


class MessageDraftRequest(BaseModel):
    recipient_id: str = Field(..., min_length=1, max_length=100)
    destination: str = Field(..., min_length=3, max_length=200)
    template_id: str = Field(..., min_length=1, max_length=100)
    variables: Dict[str, str] = Field(default_factory=dict)
    idempotency_key: str = Field(..., min_length=1, max_length=128)
    created_by: str = Field(..., min_length=1, max_length=100)
    actor_role: CommRole = CommRole.STAFF
    environment: DeliveryEnvironment = DeliveryEnvironment.TEST
    max_retries: int = Field(default=3, ge=1, le=5)


class MessageAuthorizeRequest(BaseModel):
    authorized_by: str = Field(..., min_length=1, max_length=100)
    actor_role: CommRole = CommRole.STAFF
    send_immediately: bool = True


class MessageRetryRequest(BaseModel):
    retried_by: str = Field(..., min_length=1, max_length=100)
    actor_role: CommRole = CommRole.STAFF


class MessageRecord(BaseModel):
    message_id: str
    idempotency_key: str
    recipient_id: str
    destination: str
    channel: CommChannel
    purpose: CommPurpose
    template_id: str
    subject: str
    body: str
    environment: DeliveryEnvironment
    status: DeliveryStatus
    created_by: str
    created_at: datetime
    authorized_by: Optional[str] = None
    authorized_at: Optional[datetime] = None
    attempt_count: int = 0
    max_retries: int = 3
    provider_message_id: Optional[str] = None
    last_error: Optional[str] = None
    sent_at: Optional[datetime] = None


class CommAuditEntry(BaseModel):
    audit_id: str
    timestamp: datetime
    event_type: str
    actor: str
    actor_role: CommRole
    recipient_id: Optional[str] = None
    message_id: Optional[str] = None
    detail: str


class ProviderResult(BaseModel):
    success: bool
    bounced: bool = False
    provider_message_id: Optional[str] = None
    error: Optional[str] = None


# Provider callback signature: (message, environment) -> ProviderResult
ProviderTransport = Callable[[MessageRecord, DeliveryEnvironment], ProviderResult]


def _default_provider_transport(
    message: MessageRecord,
    environment: DeliveryEnvironment,
) -> ProviderResult:
    """Deterministic safe local provider transport for test/dev execution.

    Special destination patterns allow testing bounce and transient failure paths
    without making external network calls.
    """
    dest_lower = message.destination.lower()
    if "bounce" in dest_lower:
        return ProviderResult(
            success=False,
            bounced=True,
            error="550 5.1.1 recipient address bounced",
        )
    if "fail" in dest_lower:
        return ProviderResult(
            success=False,
            bounced=False,
            error="503 provider temporary unavailable",
        )
    return ProviderResult(
        success=True,
        provider_message_id=f"{environment.value}-msg-{uuid4().hex[:10]}",
    )


def _is_designated_test_recipient(channel: CommChannel, destination: str) -> bool:
    """Verify destination is a non-sensitive test identity for test-environment sends."""
    dest = destination.strip().lower()
    if channel == CommChannel.EMAIL:
        return dest.endswith("@example.test") or dest.endswith("@test.harborlight.local")
    # SMS / VOICE: 555 test exchange (e.g. +15550100 .. +15550199 or 555-...)
    digits = "".join(ch for ch in dest if ch.isdigit())
    return "555" in digits


def _mask_destination(destination: str) -> str:
    if "@" in destination:
        local, domain = destination.split("@", 1)
        prefix = local[:2] if len(local) >= 2 else "*"
        return f"{prefix}***@{domain}"
    if len(destination) <= 4:
        return "****"
    return f"***{destination[-4:]}"


class CommunicationsService:
    """In-memory consent-gated communications engine with audit trail."""

    def __init__(
        self,
        provider_transport: Optional[ProviderTransport] = None,
        production_credentials_configured: bool = False,
    ) -> None:
        self._provider: ProviderTransport = provider_transport or _default_provider_transport
        self.production_credentials_configured = production_credentials_configured
        # (recipient_id, channel, purpose) -> ConsentRecord
        self._consents: Dict[Tuple[str, CommChannel, CommPurpose], ConsentRecord] = {}
        # (recipient_id, channel) -> opt-out reason
        self._channel_opt_outs: Dict[Tuple[str, CommChannel], str] = {}
        self._templates: Dict[str, MessageTemplate] = {}
        self._messages: Dict[str, MessageRecord] = {}
        self._idempotency_index: Dict[str, str] = {}
        self._audit: List[CommAuditEntry] = []

    def reset(self, production_credentials_configured: bool = False) -> None:
        self._consents.clear()
        self._channel_opt_outs.clear()
        self._templates.clear()
        self._messages.clear()
        self._idempotency_index.clear()
        self._audit.clear()
        self.production_credentials_configured = production_credentials_configured
        self._provider = _default_provider_transport

    def set_provider_transport(self, transport: ProviderTransport) -> None:
        self._provider = transport

    def _log(
        self,
        event_type: str,
        actor: str,
        actor_role: CommRole,
        detail: str,
        recipient_id: Optional[str] = None,
        message_id: Optional[str] = None,
    ) -> None:
        self._audit.append(
            CommAuditEntry(
                audit_id=f"aud-{uuid4().hex[:10]}",
                timestamp=_utc_now(),
                event_type=event_type,
                actor=actor,
                actor_role=actor_role,
                recipient_id=recipient_id,
                message_id=message_id,
                detail=detail,
            )
        )

    # --- Consent & Opt-Out ---

    def grant_consent(self, payload: ConsentGrantRequest) -> ConsentRecord:
        if payload.actor_role not in AUTHORIZED_HUMAN_ROLES:
            raise CommError("Only authorized human staff may record consent.", status_code=403)

        key = (payload.recipient_id, payload.channel, payload.purpose)
        # Re-granting clears a prior channel-wide opt-out for this explicit opt-in
        self._channel_opt_outs.pop((payload.recipient_id, payload.channel), None)

        record = ConsentRecord(
            consent_id=f"cns-{uuid4().hex[:10]}",
            recipient_id=payload.recipient_id,
            channel=payload.channel,
            purpose=payload.purpose,
            status=ConsentStatus.GRANTED,
            source=payload.source,
            recorded_by=payload.recorded_by,
            recorded_at=_utc_now(),
            notes=payload.notes,
        )
        self._consents[key] = record
        self._log(
            event_type="consent_granted",
            actor=payload.recorded_by,
            actor_role=payload.actor_role,
            recipient_id=payload.recipient_id,
            detail=f"Granted {payload.channel.value}/{payload.purpose.value} via {payload.source}",
        )
        return record

    def revoke_consent(self, payload: ConsentRevokeRequest) -> List[ConsentRecord]:
        now = _utc_now()
        updated: List[ConsentRecord] = []

        if payload.purpose is None:
            # Channel-wide opt-out
            self._channel_opt_outs[(payload.recipient_id, payload.channel)] = payload.reason
            for (rid, ch, _), rec in list(self._consents.items()):
                if rid == payload.recipient_id and ch == payload.channel:
                    rec.status = ConsentStatus.REVOKED
                    rec.revoked_at = now
                    rec.revoked_by = payload.recorded_by
                    rec.revocation_reason = payload.reason
                    updated.append(rec)
            self._log(
                event_type="channel_opt_out",
                actor=payload.recorded_by,
                actor_role=payload.actor_role,
                recipient_id=payload.recipient_id,
                detail=f"Channel-wide opt-out on {payload.channel.value}: {payload.reason}",
            )
            return updated

        key = (payload.recipient_id, payload.channel, payload.purpose)
        rec = self._consents.get(key)
        if rec is None:
            # Record an explicit revoked consent entry so opt-out is persisted
            rec = ConsentRecord(
                consent_id=f"cns-{uuid4().hex[:10]}",
                recipient_id=payload.recipient_id,
                channel=payload.channel,
                purpose=payload.purpose,
                status=ConsentStatus.REVOKED,
                source="revocation",
                recorded_by=payload.recorded_by,
                recorded_at=now,
                revoked_at=now,
                revoked_by=payload.recorded_by,
                revocation_reason=payload.reason,
            )
            self._consents[key] = rec
        else:
            rec.status = ConsentStatus.REVOKED
            rec.revoked_at = now
            rec.revoked_by = payload.recorded_by
            rec.revocation_reason = payload.reason

        updated.append(rec)
        self._log(
            event_type="consent_revoked",
            actor=payload.recorded_by,
            actor_role=payload.actor_role,
            recipient_id=payload.recipient_id,
            detail=f"Revoked {payload.channel.value}/{payload.purpose.value}: {payload.reason}",
        )
        return updated

    def check_consent(
        self,
        recipient_id: str,
        channel: CommChannel,
        purpose: CommPurpose,
    ) -> Tuple[bool, str]:
        if (recipient_id, channel) in self._channel_opt_outs:
            return False, f"Recipient opted out of {channel.value} channel"
        rec = self._consents.get((recipient_id, channel, purpose))
        if rec is None:
            return False, f"No consent on file for {channel.value}/{purpose.value}"
        if rec.status != ConsentStatus.GRANTED:
            return False, f"Consent revoked for {channel.value}/{purpose.value}"
        return True, "Valid consent on file"

    def list_consents(self, recipient_id: Optional[str] = None) -> List[ConsentRecord]:
        records = list(self._consents.values())
        if recipient_id:
            records = [r for r in records if r.recipient_id == recipient_id]
        return records

    # --- Templates & Previews ---

    def create_template(self, payload: TemplateCreateRequest) -> MessageTemplate:
        if payload.actor_role not in AUTHORIZED_HUMAN_ROLES:
            raise CommError("Only authorized human staff may create templates.", status_code=403)
        tpl = MessageTemplate(
            template_id=f"tpl-{uuid4().hex[:10]}",
            name=payload.name,
            channel=payload.channel,
            purpose=payload.purpose,
            subject_template=payload.subject_template,
            body_template=payload.body_template,
            approved=False,
            created_by=payload.created_by,
            created_at=_utc_now(),
        )
        self._templates[tpl.template_id] = tpl
        self._log(
            event_type="template_created",
            actor=payload.created_by,
            actor_role=payload.actor_role,
            detail=f"Created template {tpl.template_id} ({tpl.name})",
        )
        return tpl

    def approve_template(
        self,
        template_id: str,
        payload: TemplateApproveRequest,
    ) -> MessageTemplate:
        if payload.actor_role not in TEMPLATE_APPROVER_ROLES:
            raise CommError(
                "Only coordinator, director, or admin roles may approve templates.",
                status_code=403,
            )
        tpl = self._templates.get(template_id)
        if tpl is None:
            raise CommError(f"Template '{template_id}' not found.", status_code=404)
        tpl.approved = True
        tpl.approved_by = payload.approved_by
        tpl.approved_at = _utc_now()
        self._log(
            event_type="template_approved",
            actor=payload.approved_by,
            actor_role=payload.actor_role,
            detail=f"Approved template {tpl.template_id} ({tpl.name})",
        )
        return tpl

    def list_templates(self, approved_only: bool = False) -> List[MessageTemplate]:
        templates = list(self._templates.values())
        if approved_only:
            templates = [t for t in templates if t.approved]
        return templates

    def _render_template(
        self,
        tpl: MessageTemplate,
        variables: Dict[str, str],
    ) -> Tuple[str, str]:
        try:
            subject = tpl.subject_template.format(**variables) if tpl.subject_template else ""
            body = tpl.body_template.format(**variables)
        except KeyError as exc:
            raise CommError(f"Missing template variable: {exc.args[0]}", status_code=400) from exc
        return subject, body

    def preview_message(self, payload: MessagePreviewRequest) -> MessagePreviewResponse:
        tpl = self._templates.get(payload.template_id)
        if tpl is None:
            raise CommError(f"Template '{payload.template_id}' not found.", status_code=404)
        subject, body = self._render_template(tpl, payload.variables)
        valid, reason = self.check_consent(payload.recipient_id, tpl.channel, tpl.purpose)
        return MessagePreviewResponse(
            template_id=tpl.template_id,
            channel=tpl.channel,
            purpose=tpl.purpose,
            subject=subject,
            body=body,
            consent_valid=valid,
            consent_reason=reason,
        )

    # --- Message Drafting, Human Authorization, Delivery & Retries ---

    def draft_message(self, payload: MessageDraftRequest) -> MessageRecord:
        # Idempotency check first
        existing_id = self._idempotency_index.get(payload.idempotency_key)
        if existing_id is not None:
            return self._messages[existing_id]

        tpl = self._templates.get(payload.template_id)
        if tpl is None:
            raise CommError(f"Template '{payload.template_id}' not found.", status_code=404)
        if not tpl.approved:
            raise CommError(
                f"Template '{payload.template_id}' is not approved for outbound messaging.",
                status_code=400,
            )

        consent_ok, consent_reason = self.check_consent(
            payload.recipient_id,
            tpl.channel,
            tpl.purpose,
        )
        if not consent_ok:
            self._log(
                event_type="send_blocked_no_consent",
                actor=payload.created_by,
                actor_role=payload.actor_role,
                recipient_id=payload.recipient_id,
                detail=f"Blocked draft: {consent_reason}",
            )
            raise CommError(f"Cannot queue message: {consent_reason}", status_code=403)

        if payload.environment == DeliveryEnvironment.TEST:
            if not _is_designated_test_recipient(tpl.channel, payload.destination):
                raise CommError(
                    "Test environment only allows designated test recipients (@example.test or 555 numbers).",
                    status_code=400,
                )
        elif payload.environment == DeliveryEnvironment.PRODUCTION:
            if not self.production_credentials_configured:
                raise CommError(
                    "Production messaging credentials are not configured.",
                    status_code=503,
                )

        subject, body = self._render_template(tpl, payload.variables)
        msg = MessageRecord(
            message_id=f"msg-{uuid4().hex[:10]}",
            idempotency_key=payload.idempotency_key,
            recipient_id=payload.recipient_id,
            destination=payload.destination,
            channel=tpl.channel,
            purpose=tpl.purpose,
            template_id=tpl.template_id,
            subject=subject,
            body=body,
            environment=payload.environment,
            status=DeliveryStatus.PENDING_AUTHORIZATION,
            created_by=payload.created_by,
            created_at=_utc_now(),
            max_retries=payload.max_retries,
        )
        self._messages[msg.message_id] = msg
        self._idempotency_index[payload.idempotency_key] = msg.message_id
        self._log(
            event_type="message_drafted",
            actor=payload.created_by,
            actor_role=payload.actor_role,
            recipient_id=msg.recipient_id,
            message_id=msg.message_id,
            detail=f"Drafted {msg.channel.value}/{msg.purpose.value} ({msg.environment.value})",
        )
        return msg

    def authorize_message(
        self,
        message_id: str,
        payload: MessageAuthorizeRequest,
    ) -> MessageRecord:
        if payload.actor_role not in AUTHORIZED_HUMAN_ROLES:
            self._log(
                event_type="unauthorized_send_attempt",
                actor=payload.authorized_by,
                actor_role=payload.actor_role,
                message_id=message_id,
                detail="Blocked non-human or unauthorized role from authorizing message",
            )
            raise CommError(
                "Human staff authorization is required; AI and viewer roles cannot authorize sends.",
                status_code=403,
            )

        msg = self._messages.get(message_id)
        if msg is None:
            raise CommError(f"Message '{message_id}' not found.", status_code=404)

        if msg.status == DeliveryStatus.SENT:
            # Idempotent return if already sent
            return msg
        if msg.status != DeliveryStatus.PENDING_AUTHORIZATION:
            raise CommError(
                f"Message '{message_id}' cannot be authorized from state '{msg.status.value}'.",
                status_code=409,
            )

        # Re-verify consent at authorization time
        consent_ok, consent_reason = self.check_consent(msg.recipient_id, msg.channel, msg.purpose)
        if not consent_ok:
            msg.status = DeliveryStatus.BLOCKED_OPT_OUT
            msg.last_error = consent_reason
            self._log(
                event_type="send_blocked_opt_out",
                actor=payload.authorized_by,
                actor_role=payload.actor_role,
                recipient_id=msg.recipient_id,
                message_id=msg.message_id,
                detail=consent_reason,
            )
            raise CommError(f"Send blocked: {consent_reason}", status_code=403)

        msg.authorized_by = payload.authorized_by
        msg.authorized_at = _utc_now()
        msg.status = DeliveryStatus.AUTHORIZED
        self._log(
            event_type="message_authorized",
            actor=payload.authorized_by,
            actor_role=payload.actor_role,
            recipient_id=msg.recipient_id,
            message_id=msg.message_id,
            detail=f"Authorized by {payload.authorized_by}",
        )

        if payload.send_immediately:
            return self._attempt_delivery(msg, actor=payload.authorized_by, actor_role=payload.actor_role)
        return msg

    def retry_message(self, message_id: str, payload: MessageRetryRequest) -> MessageRecord:
        if payload.actor_role not in AUTHORIZED_HUMAN_ROLES:
            raise CommError("Only authorized human staff may retry delivery.", status_code=403)

        msg = self._messages.get(message_id)
        if msg is None:
            raise CommError(f"Message '{message_id}' not found.", status_code=404)

        if msg.status != DeliveryStatus.FAILED:
            raise CommError(
                f"Only failed messages can be retried (current status: '{msg.status.value}').",
                status_code=409,
            )
        if msg.attempt_count >= msg.max_retries:
            raise CommError(
                f"Maximum retry limit ({msg.max_retries}) reached for message '{message_id}'.",
                status_code=409,
            )

        # Re-verify consent before every retry
        consent_ok, consent_reason = self.check_consent(msg.recipient_id, msg.channel, msg.purpose)
        if not consent_ok:
            msg.status = DeliveryStatus.BLOCKED_OPT_OUT
            msg.last_error = consent_reason
            self._log(
                event_type="retry_blocked_opt_out",
                actor=payload.retried_by,
                actor_role=payload.actor_role,
                recipient_id=msg.recipient_id,
                message_id=msg.message_id,
                detail=consent_reason,
            )
            raise CommError(f"Retry blocked: {consent_reason}", status_code=403)

        return self._attempt_delivery(msg, actor=payload.retried_by, actor_role=payload.actor_role)

    def _attempt_delivery(
        self,
        msg: MessageRecord,
        actor: str,
        actor_role: CommRole,
    ) -> MessageRecord:
        msg.attempt_count += 1
        result = self._provider(msg, msg.environment)
        if result.success:
            msg.status = DeliveryStatus.SENT
            msg.provider_message_id = result.provider_message_id
            msg.last_error = None
            msg.sent_at = _utc_now()
            self._log(
                event_type="message_sent",
                actor=actor,
                actor_role=actor_role,
                recipient_id=msg.recipient_id,
                message_id=msg.message_id,
                detail=f"Delivered via {msg.environment.value} ({result.provider_message_id})",
            )
        elif result.bounced:
            msg.status = DeliveryStatus.BOUNCED
            msg.last_error = result.error or "Recipient bounced"
            self._log(
                event_type="message_bounced",
                actor=actor,
                actor_role=actor_role,
                recipient_id=msg.recipient_id,
                message_id=msg.message_id,
                detail=msg.last_error,
            )
        else:
            msg.status = DeliveryStatus.FAILED
            msg.last_error = result.error or "Provider delivery failure"
            self._log(
                event_type="message_failed",
                actor=actor,
                actor_role=actor_role,
                recipient_id=msg.recipient_id,
                message_id=msg.message_id,
                detail=f"Attempt {msg.attempt_count}/{msg.max_retries}: {msg.last_error}",
            )
        return msg

    def list_messages(
        self,
        status: Optional[DeliveryStatus] = None,
        viewer_role: CommRole = CommRole.VIEWER,
    ) -> List[MessageRecord]:
        items = list(self._messages.values())
        if status is not None:
            items = [m for m in items if m.status == status]
        if viewer_role not in AUTHORIZED_HUMAN_ROLES:
            return [m.model_copy(update={"destination": _mask_destination(m.destination)}) for m in items]
        return items

    def list_audit(self) -> List[CommAuditEntry]:
        return list(self._audit)

    def summary_metrics(self) -> Dict[str, Any]:
        consents = list(self._consents.values())
        messages = list(self._messages.values())
        return {
            "active_consents": sum(1 for c in consents if c.status == ConsentStatus.GRANTED),
            "revoked_consents": sum(1 for c in consents if c.status == ConsentStatus.REVOKED),
            "channel_opt_outs": len(self._channel_opt_outs),
            "approved_templates": sum(1 for t in self._templates.values() if t.approved),
            "pending_authorization": sum(
                1 for m in messages if m.status == DeliveryStatus.PENDING_AUTHORIZATION
            ),
            "sent_messages": sum(1 for m in messages if m.status == DeliveryStatus.SENT),
            "failed_or_bounced": sum(
                1 for m in messages if m.status in (DeliveryStatus.FAILED, DeliveryStatus.BOUNCED)
            ),
            "blocked_opt_out": sum(
                1 for m in messages if m.status == DeliveryStatus.BLOCKED_OPT_OUT
            ),
        }


communications_service = CommunicationsService()
