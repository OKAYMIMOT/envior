"""Pydantic models for PR 1.4 — Household identity and intake workflows."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


ContactChannel = Literal["phone", "sms", "email", "in_person", "none"]
IntakeSource = Literal["public", "staff"]
IntakeStatus = Literal["draft", "received", "missing_info", "in_review", "assigned", "closed"]
UrgencyLevel = Literal["low", "normal", "high", "urgent"]
HouseholdStatus = Literal["active", "merged", "archived"]


class ContactPreferences(BaseModel):
    preferred_channel: ContactChannel = "in_person"
    allow_sms: bool = False
    allow_email: bool = False
    allow_phone: bool = False
    best_time: str | None = Field(default=None, max_length=80)


class AccessibilityNeeds(BaseModel):
    preferred_language: str = Field(default="en", min_length=2, max_length=20)
    interpreter_needed: bool = False
    mobility_assistance: bool = False
    dietary_notes: str | None = Field(default=None, max_length=240)


class HouseholdCreate(BaseModel):
    primary_name: str = Field(..., min_length=2, max_length=120)
    household_size: int = Field(default=1, ge=1, le=25)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    contact_preferences: ContactPreferences = Field(default_factory=ContactPreferences)
    accessibility: AccessibilityNeeds = Field(default_factory=AccessibilityNeeds)


class HouseholdUpdate(BaseModel):
    primary_name: str | None = Field(default=None, min_length=2, max_length=120)
    household_size: int | None = Field(default=None, ge=1, le=25)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    contact_preferences: ContactPreferences | None = None
    accessibility: AccessibilityNeeds | None = None
    correction_reason: str = Field(..., min_length=3, max_length=240)


class HouseholdRecord(BaseModel):
    id: str
    tenant_id: str
    primary_name: str
    household_size: int
    zip_code: str | None = None
    phone: str | None = None
    email: str | None = None
    contact_preferences: ContactPreferences
    accessibility: AccessibilityNeeds
    status: HouseholdStatus = "active"
    merged_into_id: str | None = None
    created_at: datetime
    updated_at: datetime


class DuplicateCandidate(BaseModel):
    household_id: str
    primary_name: str
    match_reasons: list[str]


class HouseholdCreateResponse(BaseModel):
    household: HouseholdRecord
    duplicate_warnings: list[DuplicateCandidate] = Field(default_factory=list)


class HouseholdMergeRequest(BaseModel):
    source_household_id: str
    target_household_id: str
    reason: str = Field(..., min_length=5, max_length=300)
    confirm: bool = False


class HouseholdMergeResult(BaseModel):
    merged_source_id: str
    target_household_id: str
    relinked_intake_count: int
    audit_event_id: str


class IntakeCreate(BaseModel):
    household_id: str | None = None
    category: str = Field(default="food_assistance", min_length=2, max_length=80)
    urgency: UrgencyLevel = "normal"
    notes: str | None = Field(default=None, max_length=1000)
    missing_fields: list[str] = Field(default_factory=list)
    save_as_draft: bool = False
    assigned_to: str | None = Field(default=None, max_length=80)


class IntakeUpdate(BaseModel):
    household_id: str | None = None
    category: str | None = Field(default=None, min_length=2, max_length=80)
    urgency: UrgencyLevel | None = None
    status: IntakeStatus | None = None
    notes: str | None = Field(default=None, max_length=1000)
    missing_fields: list[str] | None = None
    assigned_to: str | None = Field(default=None, max_length=80)
    reason: str | None = Field(default=None, max_length=240)


class PublicIntakeRequest(BaseModel):
    contact_name: str = Field(..., min_length=2, max_length=120)
    household_size: int = Field(default=1, ge=1, le=25)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    preferred_language: str = Field(default="en", min_length=2, max_length=20)
    category: str = Field(default="food_assistance", min_length=2, max_length=80)
    urgency: UrgencyLevel = "normal"
    notes: str | None = Field(default=None, max_length=1000)
    privacy_acknowledged: bool = False
    website: str = Field(default="", description="Honeypot field; must remain empty.")


class PublicIntakeReceipt(BaseModel):
    reference_code: str
    status: Literal["received"] = "received"
    message: str
    received_at: datetime


class IntakeRecord(BaseModel):
    id: str
    reference_code: str
    tenant_id: str
    household_id: str | None = None
    source: IntakeSource
    status: IntakeStatus
    category: str
    urgency: UrgencyLevel
    notes: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    assigned_to: str | None = None
    public_contact_name: str | None = None
    public_contact_hint: str | None = None
    created_at: datetime
    updated_at: datetime


class PrivacyNotice(BaseModel):
    version: str
    title: str
    summary: str
    data_minimization: str
    retention_policy: str
    ai_advisory_notice: str


class AuditEvent(BaseModel):
    id: str
    tenant_id: str
    actor_id: str
    actor_role: str
    action: str
    target_type: str
    target_id: str
    details: dict[str, str | int | bool | None] = Field(default_factory=dict)
    timestamp: datetime
