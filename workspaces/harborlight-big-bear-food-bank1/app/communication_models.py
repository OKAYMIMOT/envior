"""Pydantic models for PR QA-33 — Communication and Notification Improvements."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ChannelType(str, Enum):
    EMAIL = "email"
    SMS = "sms"
    INTERNAL = "internal"


class DeliveryStatus(str, Enum):
    QUEUED = "queued"
    SENT = "sent"
    DELIVERED = "delivered"
    FAILED = "failed"
    RETRYING = "retrying"
    SUPPRESSED = "suppressed"
    TEST_SENT = "test_sent"


class ProviderConfig(BaseModel):
    channel: ChannelType
    provider_name: str
    enabled: bool = True
    approved: bool = False
    test_mode: bool = True
    max_retries: int = Field(default=3, ge=0, le=10)
    sender_identity: str = ""
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProviderConfigUpdate(BaseModel):
    provider_name: str | None = None
    enabled: bool | None = None
    approved: bool | None = None
    test_mode: bool | None = None
    max_retries: int | None = Field(default=None, ge=0, le=10)
    sender_identity: str | None = None


class NotificationTemplate(BaseModel):
    template_id: str
    name: str
    channel: ChannelType
    subject_template: str = ""
    body_template: str
    required_variables: list[str] = Field(default_factory=list)
    approved: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TemplateCreate(BaseModel):
    template_id: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=120)
    channel: ChannelType
    subject_template: str = ""
    body_template: str = Field(..., min_length=1)
    required_variables: list[str] = Field(default_factory=list)
    approved: bool = True


class RecipientPreference(BaseModel):
    recipient_id: str
    email: str | None = None
    phone: str | None = None
    email_consent: bool = False
    sms_consent: bool = False
    internal_enabled: bool = True
    email_opted_out: bool = False
    sms_opted_out: bool = False
    preferred_channel: ChannelType = ChannelType.EMAIL
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PreferenceUpdate(BaseModel):
    email: str | None = None
    phone: str | None = None
    email_consent: bool | None = None
    sms_consent: bool | None = None
    internal_enabled: bool | None = None
    email_opted_out: bool | None = None
    sms_opted_out: bool | None = None
    preferred_channel: ChannelType | None = None


class OptOutRequest(BaseModel):
    recipient_id: str = Field(..., min_length=1)
    channel: ChannelType | None = None  # None means opt out of all external channels (email + sms)
    reason: str = "recipient_requested"


class SendCommunicationRequest(BaseModel):
    recipient_id: str = Field(..., min_length=1)
    channel: ChannelType
    template_id: str | None = None
    variables: dict[str, Any] = Field(default_factory=dict)
    subject: str = ""
    body: str = ""
    test_mode: bool | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DeliveryAttempt(BaseModel):
    attempt_number: int
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    provider_name: str
    success: bool
    provider_message_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class CommunicationRecord(BaseModel):
    message_id: str
    recipient_id: str
    recipient_address: str = ""
    channel: ChannelType
    template_id: str | None = None
    subject: str = ""
    body: str
    status: DeliveryStatus
    test_mode: bool = False
    provider_name: str = ""
    provider_message_id: str | None = None
    attempt_count: int = 0
    max_retries: int = 3
    last_error: str | None = None
    suppressed_reason: str | None = None
    acknowledged: bool = False
    acknowledged_at: datetime | None = None
    created_by_role: str = "staff"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    attempts: list[DeliveryAttempt] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CommunicationAuditEntry(BaseModel):
    audit_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    action: str
    actor_role: str
    recipient_id: str | None = None
    message_id: str | None = None
    channel: ChannelType | None = None
    detail: str
