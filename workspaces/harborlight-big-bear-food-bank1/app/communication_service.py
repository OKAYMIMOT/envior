"""Service layer for PR QA-33 — Communication and Notification Improvements."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from app.communication_models import (
    ChannelType,
    CommunicationAuditEntry,
    CommunicationRecord,
    DeliveryAttempt,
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

SEND_ROLES = {"admin", "staff", "case_manager", "coordinator"}
INTERNAL_ONLY_ROLES = {"admin", "staff", "case_manager", "coordinator", "volunteer"}
ADMIN_ROLES = {"admin"}


class CommunicationPermissionError(PermissionError):
    """Raised when a caller's role is not permitted to perform a communication action."""


class CommunicationValidationError(ValueError):
    """Raised when a communication request fails validation or policy checks."""


class CommunicationNotFoundError(KeyError):
    """Raised when a requested communication entity is not found."""


@dataclass
class ProviderResult:
    success: bool
    provider_message_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class CommunicationProvider(Protocol):
    """Abstract provider interface for email, SMS, and internal delivery."""

    def send(
        self,
        *,
        channel: ChannelType,
        recipient_address: str,
        subject: str,
        body: str,
        sender_identity: str,
    ) -> ProviderResult: ...


class DefaultMockProvider:
    """Safe default mock provider that never makes external network calls."""

    def send(
        self,
        *,
        channel: ChannelType,
        recipient_address: str,
        subject: str,
        body: str,
        sender_identity: str,
    ) -> ProviderResult:
        return ProviderResult(
            success=True,
            provider_message_id=f"mock-{channel.value}-{uuid.uuid4().hex[:10]}",
        )


class CommunicationService:
    """Manages templates, provider configs, consent/opt-out, delivery, retries, and audit logs."""

    def __init__(self, providers: dict[ChannelType, CommunicationProvider] | None = None) -> None:
        default_provider = DefaultMockProvider()
        self._providers: dict[ChannelType, CommunicationProvider] = {
            ChannelType.EMAIL: default_provider,
            ChannelType.SMS: default_provider,
            ChannelType.INTERNAL: default_provider,
        }
        if providers:
            self._providers.update(providers)

        self._configs: dict[ChannelType, ProviderConfig] = {
            ChannelType.EMAIL: ProviderConfig(
                channel=ChannelType.EMAIL,
                provider_name="harborlight-smtp-relay",
                enabled=True,
                approved=True,
                test_mode=True,
                max_retries=3,
                sender_identity="noreply@bigbearfoodbank.org",
            ),
            ChannelType.SMS: ProviderConfig(
                channel=ChannelType.SMS,
                provider_name="harborlight-sms-gateway",
                enabled=False,
                approved=False,
                test_mode=True,
                max_retries=2,
                sender_identity="+19095550100",
            ),
            ChannelType.INTERNAL: ProviderConfig(
                channel=ChannelType.INTERNAL,
                provider_name="harborlight-internal-inbox",
                enabled=True,
                approved=True,
                test_mode=False,
                max_retries=1,
                sender_identity="harborlight-system",
            ),
        }

        self._templates: dict[str, NotificationTemplate] = {}
        self._preferences: dict[str, RecipientPreference] = {}
        self._records: dict[str, CommunicationRecord] = {}
        self._audit_log: list[CommunicationAuditEntry] = []
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        defaults = [
            NotificationTemplate(
                template_id="distribution_reminder",
                name="Distribution Event Reminder",
                channel=ChannelType.EMAIL,
                subject_template="Big Bear Food Bank: Upcoming Distribution on {date}",
                body_template="Hello {name}, food distribution is scheduled for {date} at {location}.",
                required_variables=["name", "date", "location"],
                approved=True,
            ),
            NotificationTemplate(
                template_id="sms_pickup_alert",
                name="SMS Pickup Alert",
                channel=ChannelType.SMS,
                subject_template="",
                body_template="Big Bear Food Bank: Your food box is ready for pickup on {date}. Reply STOP to opt out.",
                required_variables=["date"],
                approved=True,
            ),
            NotificationTemplate(
                template_id="staff_operational_alert",
                name="Internal Staff Operational Alert",
                channel=ChannelType.INTERNAL,
                subject_template="[Ops Alert] {topic}",
                body_template="Attention {staff_name}: {message}",
                required_variables=["topic", "staff_name", "message"],
                approved=True,
            ),
        ]
        for tpl in defaults:
            self._templates[tpl.template_id] = tpl

    def set_provider(self, channel: ChannelType, provider: CommunicationProvider) -> None:
        """Replace the underlying provider for a channel (primarily for testing/DI)."""
        self._providers[channel] = provider

    def _audit(
        self,
        *,
        action: str,
        actor_role: str,
        detail: str,
        recipient_id: str | None = None,
        message_id: str | None = None,
        channel: ChannelType | None = None,
    ) -> CommunicationAuditEntry:
        entry = CommunicationAuditEntry(
            audit_id=f"aud-{uuid.uuid4().hex[:12]}",
            action=action,
            actor_role=actor_role,
            recipient_id=recipient_id,
            message_id=message_id,
            channel=channel,
            detail=detail,
        )
        self._audit_log.append(entry)
        return entry

    # --- Provider Configuration ---

    def list_provider_configs(self) -> list[ProviderConfig]:
        return list(self._configs.values())

    def get_provider_config(self, channel: ChannelType) -> ProviderConfig:
        return self._configs[channel]

    def update_provider_config(
        self,
        channel: ChannelType,
        update: ProviderConfigUpdate,
        *,
        actor_role: str = "admin",
    ) -> ProviderConfig:
        if actor_role not in ADMIN_ROLES:
            self._audit(
                action="provider_config_denied",
                actor_role=actor_role,
                channel=channel,
                detail=f"Role '{actor_role}' denied updating provider config for {channel.value}",
            )
            raise CommunicationPermissionError("Only admin role may update provider configuration.")

        current = self._configs[channel]
        updated_data = current.model_dump()
        for field_name, value in update.model_dump(exclude_none=True).items():
            updated_data[field_name] = value
        updated_data["updated_at"] = datetime.now(timezone.utc)
        new_cfg = ProviderConfig(**updated_data)
        self._configs[channel] = new_cfg
        self._audit(
            action="provider_config_updated",
            actor_role=actor_role,
            channel=channel,
            detail=(
                f"Updated {channel.value} provider={new_cfg.provider_name} "
                f"enabled={new_cfg.enabled} approved={new_cfg.approved} test_mode={new_cfg.test_mode}"
            ),
        )
        return new_cfg

    # --- Templates ---

    def list_templates(self, channel: ChannelType | None = None) -> list[NotificationTemplate]:
        templates = list(self._templates.values())
        if channel is not None:
            templates = [t for t in templates if t.channel == channel]
        return templates

    def create_template(
        self,
        payload: TemplateCreate,
        *,
        actor_role: str = "staff",
    ) -> NotificationTemplate:
        if actor_role not in SEND_ROLES:
            raise CommunicationPermissionError(f"Role '{actor_role}' cannot create notification templates.")
        if payload.template_id in self._templates:
            raise CommunicationValidationError(f"Template '{payload.template_id}' already exists.")
        tpl = NotificationTemplate(**payload.model_dump())
        self._templates[tpl.template_id] = tpl
        self._audit(
            action="template_created",
            actor_role=actor_role,
            channel=tpl.channel,
            detail=f"Created template '{tpl.template_id}' ({tpl.name})",
        )
        return tpl

    def _render_template(
        self,
        template: NotificationTemplate,
        variables: dict[str, object],
    ) -> tuple[str, str]:
        missing = [v for v in template.required_variables if v not in variables]
        if missing:
            raise CommunicationValidationError(
                f"Missing required template variables for '{template.template_id}': {', '.join(missing)}"
            )
        try:
            subject = template.subject_template.format(**variables) if template.subject_template else ""
            body = template.body_template.format(**variables)
        except KeyError as exc:
            raise CommunicationValidationError(f"Missing template placeholder variable: {exc}") from exc
        return subject, body

    # --- Consent, Preferences & Opt-Out ---

    def get_preferences(self, recipient_id: str) -> RecipientPreference:
        if recipient_id not in self._preferences:
            self._preferences[recipient_id] = RecipientPreference(recipient_id=recipient_id)
        return self._preferences[recipient_id]

    def update_preferences(
        self,
        recipient_id: str,
        update: PreferenceUpdate,
        *,
        actor_role: str = "staff",
    ) -> RecipientPreference:
        if actor_role not in SEND_ROLES:
            raise CommunicationPermissionError(f"Role '{actor_role}' cannot update recipient preferences.")
        current = self.get_preferences(recipient_id)
        data = current.model_dump()
        for field_name, value in update.model_dump(exclude_none=True).items():
            data[field_name] = value
        data["updated_at"] = datetime.now(timezone.utc)
        pref = RecipientPreference(**data)
        self._preferences[recipient_id] = pref
        self._audit(
            action="preferences_updated",
            actor_role=actor_role,
            recipient_id=recipient_id,
            detail=(
                f"email_consent={pref.email_consent}, sms_consent={pref.sms_consent}, "
                f"email_opted_out={pref.email_opted_out}, sms_opted_out={pref.sms_opted_out}"
            ),
        )
        return pref

    def opt_out(self, request: OptOutRequest, *, actor_role: str = "staff") -> RecipientPreference:
        pref = self.get_preferences(request.recipient_id)
        data = pref.model_dump()
        if request.channel is None or request.channel == ChannelType.EMAIL:
            data["email_opted_out"] = True
            data["email_consent"] = False
        if request.channel is None or request.channel == ChannelType.SMS:
            data["sms_opted_out"] = True
            data["sms_consent"] = False
        if request.channel == ChannelType.INTERNAL:
            data["internal_enabled"] = False
        data["updated_at"] = datetime.now(timezone.utc)
        updated = RecipientPreference(**data)
        self._preferences[request.recipient_id] = updated
        self._audit(
            action="recipient_opted_out",
            actor_role=actor_role,
            recipient_id=request.recipient_id,
            channel=request.channel,
            detail=f"Opt-out recorded for channel={request.channel.value if request.channel else 'all_external'} reason={request.reason}",
        )
        return updated

    # --- Sending, Delivery Tracking, Failure Handling & Retries ---

    def send_communication(
        self,
        request: SendCommunicationRequest,
        *,
        actor_role: str = "staff",
    ) -> CommunicationRecord:
        # 1. Permission check
        allowed_roles = INTERNAL_ONLY_ROLES if request.channel == ChannelType.INTERNAL else SEND_ROLES
        if actor_role not in allowed_roles:
            self._audit(
                action="send_denied",
                actor_role=actor_role,
                recipient_id=request.recipient_id,
                channel=request.channel,
                detail=f"Role '{actor_role}' not permitted to send {request.channel.value} communications",
            )
            raise CommunicationPermissionError(
                f"Role '{actor_role}' is not authorized to send {request.channel.value} communications."
            )

        # 2. Provider config & approval check
        cfg = self._configs[request.channel]
        if not cfg.approved:
            raise CommunicationValidationError(
                f"Channel '{request.channel.value}' is not approved in provider configuration."
            )
        if not cfg.enabled:
            raise CommunicationValidationError(
                f"Channel '{request.channel.value}' is currently disabled in provider configuration."
            )

        # 3. Template rendering or direct content
        subject = request.subject
        body = request.body
        if request.template_id:
            if request.template_id not in self._templates:
                raise CommunicationNotFoundError(f"Template '{request.template_id}' not found.")
            tpl = self._templates[request.template_id]
            if tpl.channel != request.channel:
                raise CommunicationValidationError(
                    f"Template '{tpl.template_id}' is for channel '{tpl.channel.value}', not '{request.channel.value}'."
                )
            if not tpl.approved:
                raise CommunicationValidationError(f"Template '{tpl.template_id}' is not approved.")
            subject, body = self._render_template(tpl, request.variables)
        elif not body.strip():
            raise CommunicationValidationError("Either template_id or non-empty body is required.")

        # 4. Consent, opt-out, and address checks
        pref = self.get_preferences(request.recipient_id)
        suppressed_reason: str | None = None
        recipient_address = request.recipient_id

        if request.channel == ChannelType.EMAIL:
            recipient_address = pref.email or ""
            if pref.email_opted_out:
                suppressed_reason = "recipient_opted_out_email"
            elif not pref.email_consent:
                suppressed_reason = "missing_email_consent"
            elif not recipient_address:
                raise CommunicationValidationError(f"Recipient '{request.recipient_id}' has no email address configured.")
        elif request.channel == ChannelType.SMS:
            recipient_address = pref.phone or ""
            if pref.sms_opted_out:
                suppressed_reason = "recipient_opted_out_sms"
            elif not pref.sms_consent:
                suppressed_reason = "missing_sms_consent"
            elif not recipient_address:
                raise CommunicationValidationError(f"Recipient '{request.recipient_id}' has no phone number configured.")
        elif request.channel == ChannelType.INTERNAL:
            if not pref.internal_enabled:
                suppressed_reason = "internal_notifications_disabled"

        effective_test_mode = cfg.test_mode if request.test_mode is None else request.test_mode
        message_id = f"msg-{uuid.uuid4().hex[:12]}"

        if suppressed_reason is not None:
            record = CommunicationRecord(
                message_id=message_id,
                recipient_id=request.recipient_id,
                recipient_address=recipient_address,
                channel=request.channel,
                template_id=request.template_id,
                subject=subject,
                body=body,
                status=DeliveryStatus.SUPPRESSED,
                test_mode=effective_test_mode,
                provider_name=cfg.provider_name,
                max_retries=cfg.max_retries,
                suppressed_reason=suppressed_reason,
                created_by_role=actor_role,
                metadata=request.metadata,
            )
            self._records[message_id] = record
            self._audit(
                action="message_suppressed",
                actor_role=actor_role,
                recipient_id=request.recipient_id,
                message_id=message_id,
                channel=request.channel,
                detail=f"Suppressed {request.channel.value} message: {suppressed_reason}",
            )
            return record

        # 5. Test mode short-circuit (no external provider call)
        if effective_test_mode and request.channel != ChannelType.INTERNAL:
            attempt = DeliveryAttempt(
                attempt_number=1,
                provider_name=f"{cfg.provider_name}[test_mode]",
                success=True,
                provider_message_id=f"test-{uuid.uuid4().hex[:10]}",
            )
            record = CommunicationRecord(
                message_id=message_id,
                recipient_id=request.recipient_id,
                recipient_address=recipient_address,
                channel=request.channel,
                template_id=request.template_id,
                subject=subject,
                body=body,
                status=DeliveryStatus.TEST_SENT,
                test_mode=True,
                provider_name=cfg.provider_name,
                provider_message_id=attempt.provider_message_id,
                attempt_count=1,
                max_retries=cfg.max_retries,
                created_by_role=actor_role,
                attempts=[attempt],
                metadata=request.metadata,
            )
            self._records[message_id] = record
            self._audit(
                action="message_test_sent",
                actor_role=actor_role,
                recipient_id=request.recipient_id,
                message_id=message_id,
                channel=request.channel,
                detail=f"Test-mode send recorded for {request.channel.value}",
            )
            return record

        # 6. Live / provider delivery attempt
        record = CommunicationRecord(
            message_id=message_id,
            recipient_id=request.recipient_id,
            recipient_address=recipient_address,
            channel=request.channel,
            template_id=request.template_id,
            subject=subject,
            body=body,
            status=DeliveryStatus.QUEUED,
            test_mode=False,
            provider_name=cfg.provider_name,
            max_retries=cfg.max_retries,
            created_by_role=actor_role,
            metadata=request.metadata,
        )
        self._records[message_id] = record
        return self._execute_delivery_attempt(record, cfg, actor_role=actor_role)

    def _execute_delivery_attempt(
        self,
        record: CommunicationRecord,
        cfg: ProviderConfig,
        *,
        actor_role: str,
    ) -> CommunicationRecord:
        provider = self._providers[record.channel]
        attempt_num = record.attempt_count + 1
        try:
            result = provider.send(
                channel=record.channel,
                recipient_address=record.recipient_address,
                subject=record.subject,
                body=record.body,
                sender_identity=cfg.sender_identity,
            )
        except Exception as exc:  # noqa: BLE001
            result = ProviderResult(
                success=False,
                error_code="PROVIDER_EXCEPTION",
                error_message=str(exc),
            )

        attempt = DeliveryAttempt(
            attempt_number=attempt_num,
            provider_name=cfg.provider_name,
            success=result.success,
            provider_message_id=result.provider_message_id,
            error_code=result.error_code,
            error_message=result.error_message,
        )
        record.attempts.append(attempt)
        record.attempt_count = attempt_num
        record.updated_at = datetime.now(timezone.utc)

        if result.success:
            record.status = (
                DeliveryStatus.DELIVERED
                if record.channel == ChannelType.INTERNAL
                else DeliveryStatus.SENT
            )
            record.provider_message_id = result.provider_message_id
            record.last_error = None
            self._audit(
                action="message_sent",
                actor_role=actor_role,
                recipient_id=record.recipient_id,
                message_id=record.message_id,
                channel=record.channel,
                detail=f"Attempt {attempt_num} succeeded via {cfg.provider_name} (id={result.provider_message_id})",
            )
        else:
            record.status = DeliveryStatus.FAILED
            record.last_error = f"{result.error_code or 'ERROR'}: {result.error_message or 'Unknown provider failure'}"
            self._audit(
                action="message_failed",
                actor_role=actor_role,
                recipient_id=record.recipient_id,
                message_id=record.message_id,
                channel=record.channel,
                detail=f"Attempt {attempt_num} failed: {record.last_error}",
            )
        return record

    def retry_message(self, message_id: str, *, actor_role: str = "staff") -> CommunicationRecord:
        if actor_role not in SEND_ROLES:
            raise CommunicationPermissionError(f"Role '{actor_role}' is not authorized to retry communications.")
        if message_id not in self._records:
            raise CommunicationNotFoundError(f"Message '{message_id}' not found.")

        record = self._records[message_id]
        if record.status != DeliveryStatus.FAILED:
            raise CommunicationValidationError(
                f"Only failed messages can be retried (current status: {record.status.value})."
            )
        # Initial send is attempt 1; retries allowed up to 1 + max_retries total attempts
        if record.attempt_count >= 1 + record.max_retries:
            raise CommunicationValidationError(
                f"Maximum retries ({record.max_retries}) exhausted for message '{message_id}'."
            )

        cfg = self._configs[record.channel]
        record.status = DeliveryStatus.RETRYING
        return self._execute_delivery_attempt(record, cfg, actor_role=actor_role)

    def acknowledge_internal_notification(
        self,
        message_id: str,
        *,
        actor_role: str = "staff",
    ) -> CommunicationRecord:
        if message_id not in self._records:
            raise CommunicationNotFoundError(f"Message '{message_id}' not found.")
        record = self._records[message_id]
        if record.channel != ChannelType.INTERNAL:
            raise CommunicationValidationError("Only internal notifications can be acknowledged.")
        record.acknowledged = True
        record.acknowledged_at = datetime.now(timezone.utc)
        record.updated_at = record.acknowledged_at
        self._audit(
            action="internal_acknowledged",
            actor_role=actor_role,
            recipient_id=record.recipient_id,
            message_id=message_id,
            channel=record.channel,
            detail=f"Internal notification acknowledged by role={actor_role}",
        )
        return record

    # --- History & Audit ---

    def get_message(self, message_id: str) -> CommunicationRecord:
        if message_id not in self._records:
            raise CommunicationNotFoundError(f"Message '{message_id}' not found.")
        return self._records[message_id]

    def list_history(
        self,
        *,
        recipient_id: str | None = None,
        channel: ChannelType | None = None,
        status: DeliveryStatus | None = None,
    ) -> list[CommunicationRecord]:
        items = list(self._records.values())
        if recipient_id is not None:
            items = [r for r in items if r.recipient_id == recipient_id]
        if channel is not None:
            items = [r for r in items if r.channel == channel]
        if status is not None:
            items = [r for r in items if r.status == status]
        items.sort(key=lambda r: r.created_at, reverse=True)
        return items

    def list_audit_log(self, *, message_id: str | None = None) -> list[CommunicationAuditEntry]:
        entries = list(self._audit_log)
        if message_id is not None:
            entries = [e for e in entries if e.message_id == message_id]
        entries.sort(key=lambda e: e.timestamp, reverse=True)
        return entries


_default_service = CommunicationService()


def get_communication_service() -> CommunicationService:
    return _default_service


def reset_communication_service(
    providers: dict[ChannelType, CommunicationProvider] | None = None,
) -> CommunicationService:
    global _default_service
    _default_service = CommunicationService(providers=providers)
    return _default_service
