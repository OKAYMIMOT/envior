"""Domain models for PR QA-25 — Household and Walk-In Intake Improvements."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, model_validator


class IntakeMethod(str, Enum):
    WALK_IN = "walk_in"
    APPOINTMENT = "appointment"
    PHONE = "phone"
    REFERRAL = "referral"
    ONLINE = "online"


class IntakeStatus(str, Enum):
    SUBMITTED = "submitted"
    PENDING_REVIEW = "pending_review"
    NEEDS_INFO = "needs_info"
    APPROVED = "approved"
    COMPLETED = "completed"
    DECLINED = "declined"


class ContactPreference(str, Enum):
    NONE = "none"
    PHONE = "phone"
    SMS = "sms"
    EMAIL = "email"
    IN_PERSON = "in_person"


class ConsentPreferences(BaseModel):
    """Minimal consent and contact preferences."""

    contact_consent: bool = False
    preferred_contact: ContactPreference = ContactPreference.IN_PERSON
    sms_opt_in: bool = False
    email_opt_in: bool = False
    data_sharing_consent: bool = False


class CorrectionEntry(BaseModel):
    """Audit entry for a household record correction."""

    field: str
    old_value: Any
    new_value: Any
    reason: str
    corrected_by: str
    corrected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HouseholdCreate(BaseModel):
    """Minimal-PII household creation payload.

    Identification or government documentation is intentionally NOT required.
    """

    primary_contact_name: str = Field(..., min_length=1, max_length=120)
    household_size: int = Field(..., ge=1, le=30)
    adults_count: Optional[int] = Field(default=None, ge=0, le=30)
    children_count: Optional[int] = Field(default=None, ge=0, le=30)
    seniors_count: Optional[int] = Field(default=None, ge=0, le=30)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=120)
    zip_code: Optional[str] = Field(default=None, max_length=20)
    preferred_language: str = Field(default="en", max_length=20)
    dietary_notes: Optional[str] = Field(default=None, max_length=300)
    consent: ConsentPreferences = Field(default_factory=ConsentPreferences)
    allow_duplicate: bool = False

    @model_validator(mode="after")
    def validate_member_counts(self) -> "HouseholdCreate":
        parts = [c for c in (self.adults_count, self.children_count, self.seniors_count) if c is not None]
        if parts and sum(parts) > self.household_size:
            raise ValueError("Sum of adults, children, and seniors cannot exceed household_size")
        return self


class HouseholdRecord(BaseModel):
    """Stored household record."""

    id: str
    primary_contact_name: str
    household_size: int
    adults_count: Optional[int] = None
    children_count: Optional[int] = None
    seniors_count: Optional[int] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    zip_code: Optional[str] = None
    preferred_language: str = "en"
    dietary_notes: Optional[str] = None
    consent: ConsentPreferences = Field(default_factory=ConsentPreferences)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    correction_history: list[CorrectionEntry] = Field(default_factory=list)


class HouseholdCorrectionRequest(BaseModel):
    """Payload to correct one or more fields on an existing household record."""

    primary_contact_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    household_size: Optional[int] = Field(default=None, ge=1, le=30)
    adults_count: Optional[int] = Field(default=None, ge=0, le=30)
    children_count: Optional[int] = Field(default=None, ge=0, le=30)
    seniors_count: Optional[int] = Field(default=None, ge=0, le=30)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=120)
    zip_code: Optional[str] = Field(default=None, max_length=20)
    preferred_language: Optional[str] = Field(default=None, max_length=20)
    dietary_notes: Optional[str] = Field(default=None, max_length=300)
    consent: Optional[ConsentPreferences] = None
    reason: str = Field(..., min_length=1, max_length=250)
    corrected_by: str = Field(..., min_length=1, max_length=80)


class DuplicateCheckRequest(BaseModel):
    """Payload to check for potential duplicate households."""

    primary_contact_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    zip_code: Optional[str] = None


class DuplicateMatch(BaseModel):
    """A potential duplicate household match."""

    household_id: str
    primary_contact_name: str
    household_size: int
    match_score: float
    match_reasons: list[str]


class DuplicateCheckResponse(BaseModel):
    """Result of duplicate detection."""

    has_duplicates: bool
    matches: list[DuplicateMatch]


class IntakeHistoryEvent(BaseModel):
    """Audit event in an intake request's lifecycle."""

    action: str
    actor: str
    status: IntakeStatus
    note: Optional[str] = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class IntakeRequestCreate(BaseModel):
    """Create an intake request for an existing household via any confirmed method."""

    household_id: str
    intake_method: IntakeMethod = IntakeMethod.WALK_IN
    household_size_at_intake: Optional[int] = Field(default=None, ge=1, le=30)
    notes: Optional[str] = Field(default=None, max_length=500)
    submitted_by: str = Field(default="staff", max_length=80)


class WalkInIntakeCreate(BaseModel):
    """Single-step walk-in intake workflow.

    Supports either an existing `household_id` or minimal new household fields
    without requiring identification or unnecessary documentation.
    """

    household_id: Optional[str] = None
    primary_contact_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    household_size: Optional[int] = Field(default=None, ge=1, le=30)
    adults_count: Optional[int] = Field(default=None, ge=0, le=30)
    children_count: Optional[int] = Field(default=None, ge=0, le=30)
    seniors_count: Optional[int] = Field(default=None, ge=0, le=30)
    phone: Optional[str] = Field(default=None, max_length=30)
    email: Optional[str] = Field(default=None, max_length=120)
    zip_code: Optional[str] = Field(default=None, max_length=20)
    preferred_language: str = Field(default="en", max_length=20)
    dietary_notes: Optional[str] = Field(default=None, max_length=300)
    consent: ConsentPreferences = Field(default_factory=ConsentPreferences)
    notes: Optional[str] = Field(default=None, max_length=500)
    submitted_by: str = Field(default="walk-in-desk", max_length=80)
    allow_duplicate: bool = False

    @model_validator(mode="after")
    def validate_target(self) -> "WalkInIntakeCreate":
        if not self.household_id:
            if not self.primary_contact_name or self.household_size is None:
                raise ValueError(
                    "Either household_id or both primary_contact_name and household_size are required"
                )
        return self


class IntakeRequestRecord(BaseModel):
    """Stored intake request record."""

    id: str
    household_id: str
    intake_method: IntakeMethod
    status: IntakeStatus
    household_size_at_intake: int
    notes: Optional[str] = None
    staff_reviewer: Optional[str] = None
    review_notes: Optional[str] = None
    missing_info_fields: list[str] = Field(default_factory=list)
    missing_info_note: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    history: list[IntakeHistoryEvent] = Field(default_factory=list)


class StaffReviewRequest(BaseModel):
    """Staff review decision on an intake request."""

    decision: IntakeStatus
    reviewer: str = Field(..., min_length=1, max_length=80)
    review_notes: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_decision(self) -> "StaffReviewRequest":
        allowed = {IntakeStatus.APPROVED, IntakeStatus.COMPLETED, IntakeStatus.DECLINED}
        if self.decision not in allowed:
            raise ValueError("Staff review decision must be approved, completed, or declined")
        return self


class MissingInfoRequest(BaseModel):
    """Request missing information from a household during intake review."""

    missing_fields: list[str] = Field(..., min_length=1)
    note: str = Field(..., min_length=1, max_length=500)
    requested_by: str = Field(..., min_length=1, max_length=80)


class ResolveMissingInfoRequest(BaseModel):
    """Mark missing information as provided and return request to review."""

    resolution_note: str = Field(..., min_length=1, max_length=500)
    resolved_by: str = Field(..., min_length=1, max_length=80)
