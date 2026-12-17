"""Pydantic models and enums for PR QA-32 Referral and Partner Management."""

from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ActorRole(str, Enum):
    ADMIN = "admin"
    CASE_MANAGER = "case_manager"
    STAFF = "staff"
    INTAKE_WORKER = "intake_worker"
    VOLUNTEER = "volunteer"
    READONLY = "readonly"


class PartnerStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"


class ReferralCategory(str, Enum):
    HOUSING = "housing"
    MEDICAL = "medical"
    MENTAL_HEALTH = "mental_health"
    LEGAL_AID = "legal_aid"
    UTILITY_ASSISTANCE = "utility_assistance"
    EMPLOYMENT = "employment"
    SENIOR_SERVICES = "senior_services"
    CHILD_CARE = "child_care"
    TRANSPORTATION = "transportation"
    EMERGENCY_SHELTER = "emergency_shelter"
    NUTRITION_WIC_SNAP = "nutrition_wic_snap"
    OTHER = "other"


class ReferralStatus(str, Enum):
    DRAFT = "draft"
    PENDING_CONSENT = "pending_consent"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    IN_PROGRESS = "in_progress"
    FOLLOW_UP_SCHEDULED = "follow_up_scheduled"
    COMPLETED = "completed"
    DECLINED = "declined"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class ReferralUrgency(str, Enum):
    LOW = "low"
    STANDARD = "standard"
    HIGH = "high"
    URGENT = "urgent"


class CommunicationDirection(str, Enum):
    OUTBOUND = "outbound"
    INBOUND = "inbound"
    INTERNAL = "internal"


class CommunicationChannel(str, Enum):
    PHONE = "phone"
    EMAIL = "email"
    PORTAL = "portal"
    IN_PERSON = "in_person"
    WEBHOOK = "webhook"
    NOTE = "note"


class OutcomeStatus(str, Enum):
    ASSISTANCE_PROVIDED = "assistance_provided"
    WAITLISTED = "waitlisted"
    INELIGIBLE = "ineligible"
    CLIENT_WITHDREW = "client_withdrew"
    NO_CONTACT = "no_contact"
    PARTNER_UNAVAILABLE = "partner_unavailable"
    REFERRED_ELSEWHERE = "referred_elsewhere"


ALLOWED_SHARE_FIELDS = frozenset(
    {
        "household_id",
        "client_name",
        "contact_phone",
        "contact_email",
        "household_size",
        "category",
        "urgency",
        "summary_notes",
    }
)


class PartnerCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    categories: list[ReferralCategory] = Field(..., min_length=1)
    contact_name: str = Field(..., min_length=2, max_length=120)
    contact_email: str = Field(..., min_length=3, max_length=150)
    contact_phone: str = Field(default="", max_length=40)
    address: str = Field(default="", max_length=250)
    service_area: str = Field(default="Big Bear Valley", max_length=120)
    integration_endpoint: str | None = Field(default=None, max_length=300)
    accepts_electronic_referrals: bool = False
    notes: str = Field(default="", max_length=1000)


class PartnerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    categories: list[ReferralCategory] | None = Field(default=None, min_length=1)
    contact_name: str | None = Field(default=None, min_length=2, max_length=120)
    contact_email: str | None = Field(default=None, min_length=3, max_length=150)
    contact_phone: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=250)
    service_area: str | None = Field(default=None, max_length=120)
    integration_endpoint: str | None = Field(default=None, max_length=300)
    accepts_electronic_referrals: bool | None = None
    status: PartnerStatus | None = None
    notes: str | None = Field(default=None, max_length=1000)


class PartnerRecord(BaseModel):
    id: str
    name: str
    categories: list[ReferralCategory]
    contact_name: str
    contact_email: str
    contact_phone: str = ""
    address: str = ""
    service_area: str = "Big Bear Valley"
    integration_endpoint: str | None = None
    accepts_electronic_referrals: bool = False
    status: PartnerStatus = PartnerStatus.ACTIVE
    notes: str = ""
    created_at: datetime
    updated_at: datetime


class ConsentControl(BaseModel):
    consent_obtained: bool = False
    consented_by: str | None = Field(default=None, max_length=120)
    consent_recorded_at: datetime | None = None
    consent_revoked: bool = False
    revoked_at: datetime | None = None
    allowed_share_fields: list[str] = Field(
        default_factory=lambda: ["household_id", "category", "urgency"]
    )
    external_sharing_permitted: bool = False


class ConsentUpdate(BaseModel):
    consent_obtained: bool
    consented_by: str | None = Field(default=None, max_length=120)
    allowed_share_fields: list[str] | None = None
    external_sharing_permitted: bool | None = None
    revoke: bool = False


class CommunicationEntryCreate(BaseModel):
    direction: CommunicationDirection
    channel: CommunicationChannel
    summary: str = Field(..., min_length=2, max_length=1000)
    partner_contact: str | None = Field(default=None, max_length=120)
    contains_external_disclosure: bool = False


class CommunicationEntry(BaseModel):
    id: str
    timestamp: datetime
    actor_id: str
    actor_role: str
    direction: CommunicationDirection
    channel: CommunicationChannel
    summary: str
    partner_contact: str | None = None
    contains_external_disclosure: bool = False
    delivery_status: str = "logged"


class OutcomeRecord(BaseModel):
    status: OutcomeStatus
    summary: str = Field(..., min_length=2, max_length=1000)
    services_received: list[str] = Field(default_factory=list)
    recorded_by: str
    recorded_at: datetime


class OutcomeCreate(BaseModel):
    status: OutcomeStatus
    summary: str = Field(..., min_length=2, max_length=1000)
    services_received: list[str] = Field(default_factory=list)


class ReferralAuditEntry(BaseModel):
    timestamp: datetime
    actor_id: str
    actor_role: str
    action: str
    details: dict[str, Any] = Field(default_factory=dict)


class ReferralCreate(BaseModel):
    household_id: str = Field(..., min_length=1, max_length=80)
    client_name: str = Field(..., min_length=1, max_length=120)
    contact_phone: str = Field(default="", max_length=40)
    contact_email: str = Field(default="", max_length=150)
    household_size: int = Field(default=1, ge=1, le=30)
    partner_id: str = Field(..., min_length=1, max_length=80)
    category: ReferralCategory
    urgency: ReferralUrgency = ReferralUrgency.STANDARD
    summary_notes: str = Field(default="", max_length=1500)
    follow_up_date: date | None = None
    assigned_staff_id: str | None = Field(default=None, max_length=80)
    consent: ConsentControl = Field(default_factory=ConsentControl)


class ReferralStatusUpdate(BaseModel):
    status: ReferralStatus
    note: str = Field(default="", max_length=500)


class FollowUpUpdate(BaseModel):
    follow_up_date: date
    note: str = Field(default="", max_length=500)


class StaffAssignmentUpdate(BaseModel):
    assigned_staff_id: str = Field(..., min_length=1, max_length=80)
    note: str = Field(default="", max_length=500)


class ReferralCloseRequest(BaseModel):
    closure_reason: str = Field(..., min_length=2, max_length=500)
    outcome: OutcomeCreate | None = None


class PartnerDispatchResult(BaseModel):
    referral_id: str
    partner_id: str
    dispatched: bool
    status_code: int | None = None
    error: str | None = None
    shared_payload: dict[str, Any] = Field(default_factory=dict)
    attempted_at: datetime
    retry_recommended: bool = False


class ReferralRecord(BaseModel):
    id: str
    household_id: str
    client_name: str
    contact_phone: str = ""
    contact_email: str = ""
    household_size: int = 1
    partner_id: str
    partner_name: str
    category: ReferralCategory
    urgency: ReferralUrgency
    status: ReferralStatus
    summary_notes: str = ""
    follow_up_date: date | None = None
    assigned_staff_id: str | None = None
    consent: ConsentControl
    communications: list[CommunicationEntry] = Field(default_factory=list)
    outcome: OutcomeRecord | None = None
    closed_at: datetime | None = None
    closure_reason: str | None = None
    last_dispatch_error: str | None = None
    dispatch_attempts: int = 0
    created_by: str
    created_at: datetime
    updated_at: datetime
    audit_log: list[ReferralAuditEntry] = Field(default_factory=list)
