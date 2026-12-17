"""PR 1.32 (PR 04) — Intake workflow completion.

Implements:
- Complete staff and public intake workflows.
- Server validation, draft/resume, missing-information state, source,
  timestamp, category, and urgency indicators.
- Public privacy notice, anti-spam honeypot, sliding-window rate limiting,
  and safe generic errors.
- Strict prevention of household enumeration on all public endpoints.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import hmac
import secrets
import time
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field


IntakeSource = Literal[
    "public_web",
    "staff_walkin",
    "staff_phone",
    "partner_referral",
    "paper_backfill",
]
IntakeCategory = Literal[
    "emergency_food",
    "weekly_pantry",
    "senior_box",
    "family_produce",
    "baby_supplies",
    "dietary_medical",
    "other",
]
UrgencyLevel = Literal["low", "normal", "high", "critical"]
IntakeStatus = Literal[
    "draft",
    "missing_information",
    "submitted",
    "under_review",
    "linked",
]

STAFF_ROLES = {"staff", "coordinator", "director", "admin"}

PRIVACY_NOTICE_VERSION = "2026-04-v1"
PRIVACY_NOTICE_TEXT = (
    "Harborlight Big Bear Food Pantry collects only the minimum information needed "
    "to coordinate food assistance. Your intake request is private and reviewed only "
    "by authorized pantry staff. Do not submit Social Security numbers, immigration "
    "status, or financial account details."
)


class IntakeWorkflowError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class PrivacyNoticeResponse(BaseModel):
    version: str
    notice_text: str
    allowed_categories: list[str]
    allowed_urgency_levels: list[str]
    allowed_sources: list[str]
    enumeration_protection: bool = True


class IntakeAuditEvent(BaseModel):
    event_id: str
    timestamp: datetime
    actor_id: str
    actor_role: str
    action: str
    detail: str


class PublicDraftCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_name: str | None = Field(default=None, max_length=120)
    household_size: int | None = Field(default=None, ge=1, le=25)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    preferred_language: str = Field(default="en", min_length=2, max_length=20)
    category: IntakeCategory = "weekly_pantry"
    urgency: UrgencyLevel = "normal"
    notes: str | None = Field(default=None, max_length=500)
    privacy_notice_acknowledged: bool = False
    website_url: str | None = Field(default=None, max_length=200)  # Anti-spam honeypot


class PublicDraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_name: str | None = Field(default=None, max_length=120)
    household_size: int | None = Field(default=None, ge=1, le=25)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    preferred_language: str | None = Field(default=None, min_length=2, max_length=20)
    category: IntakeCategory | None = None
    urgency: UrgencyLevel | None = None
    notes: str | None = Field(default=None, max_length=500)
    privacy_notice_acknowledged: bool | None = None
    website_url: str | None = Field(default=None, max_length=200)  # Anti-spam honeypot


class PublicIntakeSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str | None = Field(default=None, max_length=64)
    primary_name: str | None = Field(default=None, max_length=120)
    household_size: int | None = Field(default=None, ge=1, le=25)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    preferred_language: str = Field(default="en", min_length=2, max_length=20)
    category: IntakeCategory = "weekly_pantry"
    urgency: UrgencyLevel = "normal"
    notes: str | None = Field(default=None, max_length=500)
    privacy_notice_acknowledged: bool = False
    allow_incomplete: bool = False
    website_url: str | None = Field(default=None, max_length=200)  # Anti-spam honeypot


class PublicIntakeReceipt(BaseModel):
    """Privacy-safe public receipt that never leaks household existence or duplicates."""

    request_id: str
    reference_code: str
    resume_token: str | None = None
    status: IntakeStatus
    missing_fields: list[str] = Field(default_factory=list)
    category: IntakeCategory
    urgency: UrgencyLevel
    source: IntakeSource
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None = None
    privacy_notice_version: str
    message: str


class StaffIntakeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_name: str | None = Field(default=None, max_length=120)
    household_size: int | None = Field(default=None, ge=1, le=25)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    preferred_language: str = Field(default="en", min_length=2, max_length=20)
    source: IntakeSource = "staff_walkin"
    category: IntakeCategory = "weekly_pantry"
    urgency: UrgencyLevel = "normal"
    notes: str | None = Field(default=None, max_length=500)
    linked_household_id: str | None = Field(default=None, max_length=64)
    allow_incomplete: bool = False
    idempotency_key: str | None = Field(default=None, max_length=80)


class MissingInfoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    missing_fields: list[str] = Field(..., min_length=1, max_length=10)
    staff_note: str = Field(..., min_length=3, max_length=300)


class LinkHouseholdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    household_id: str = Field(..., min_length=2, max_length=64)
    reason: str = Field(default="Staff verified household link", min_length=3, max_length=240)


class DuplicateIndicator(BaseModel):
    existing_request_id: str
    existing_household_id: str | None = None
    match_reasons: list[str]


class StaffIntakeRecord(BaseModel):
    request_id: str
    reference_code: str
    tenant_id: str
    status: IntakeStatus
    source: IntakeSource
    category: IntakeCategory
    urgency: UrgencyLevel
    primary_name: str | None = None
    household_size: int | None = None
    zip_code: str | None = None
    phone: str | None = None
    email: str | None = None
    preferred_language: str = "en"
    notes: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    staff_note: str | None = None
    linked_household_id: str | None = None
    duplicate_indicators: list[DuplicateIndicator] = Field(default_factory=list)
    privacy_notice_acknowledged: bool = False
    privacy_notice_version: str = PRIVACY_NOTICE_VERSION
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None = None
    audit_events: list[IntakeAuditEvent] = Field(default_factory=list)


class _InternalIntakeRecord(BaseModel):
    record: StaffIntakeRecord
    resume_token: str


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int = 10, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}

    def check_and_record(self, client_key: str) -> None:
        now = time.monotonic()
        bucket = self._hits.setdefault(client_key, deque())
        cutoff = now - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            raise IntakeWorkflowError(
                429,
                "Too many requests. Please wait a moment before trying again.",
            )
        bucket.append(now)

    def reset(self) -> None:
        self._hits.clear()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _norm_text(value: str | None) -> str:
    return " ".join((value or "").strip().lower().split())


def _norm_phone(value: str | None) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


class IntakeWorkflowService:
    def __init__(self, rate_limit_max: int = 10, rate_limit_window: float = 60.0) -> None:
        self._records: dict[str, _InternalIntakeRecord] = {}
        self._by_reference: dict[str, str] = {}
        self._idempotency: dict[tuple[str, str], str] = {}
        self.rate_limiter = SlidingWindowRateLimiter(
            max_requests=rate_limit_max,
            window_seconds=rate_limit_window,
        )

    def reset(self) -> None:
        self._records.clear()
        self._by_reference.clear()
        self._idempotency.clear()
        self.rate_limiter.reset()

    def get_privacy_notice(self) -> PrivacyNoticeResponse:
        return PrivacyNoticeResponse(
            version=PRIVACY_NOTICE_VERSION,
            notice_text=PRIVACY_NOTICE_TEXT,
            allowed_categories=[
                "emergency_food",
                "weekly_pantry",
                "senior_box",
                "family_produce",
                "baby_supplies",
                "dietary_medical",
                "other",
            ],
            allowed_urgency_levels=["low", "normal", "high", "critical"],
            allowed_sources=[
                "public_web",
                "staff_walkin",
                "staff_phone",
                "partner_referral",
                "paper_backfill",
            ],
            enumeration_protection=True,
        )

    def _require_staff(self, actor_role: str) -> None:
        if actor_role not in STAFF_ROLES:
            raise IntakeWorkflowError(403, "Staff authorization required.")

    def _check_honeypot(self, website_url: str | None) -> None:
        if website_url and website_url.strip():
            raise IntakeWorkflowError(400, "Unable to process intake request.")

    def _compute_missing_fields(
        self,
        *,
        primary_name: str | None,
        household_size: int | None,
        phone: str | None,
        email: str | None,
        source: IntakeSource,
    ) -> list[str]:
        missing: list[str] = []
        if not primary_name or len(primary_name.strip()) < 2:
            missing.append("primary_name")
        if household_size is None or household_size < 1:
            missing.append("household_size")
        if source == "public_web" and not (phone and phone.strip()) and not (email and email.strip()):
            missing.append("contact_method")
        return missing

    def _find_duplicates(
        self,
        *,
        tenant_id: str,
        exclude_request_id: str | None,
        primary_name: str | None,
        phone: str | None,
        email: str | None,
    ) -> list[DuplicateIndicator]:
        norm_name = _norm_text(primary_name)
        norm_phone = _norm_phone(phone)
        norm_email = _norm_text(email)
        matches: list[DuplicateIndicator] = []
        for req_id, wrapper in self._records.items():
            if req_id == exclude_request_id:
                continue
            rec = wrapper.record
            if rec.tenant_id != tenant_id:
                continue
            reasons: list[str] = []
            if norm_name and norm_name == _norm_text(rec.primary_name):
                reasons.append("matching_primary_name")
            if norm_phone and len(norm_phone) >= 7 and norm_phone == _norm_phone(rec.phone):
                reasons.append("matching_phone")
            if norm_email and norm_email == _norm_text(rec.email):
                reasons.append("matching_email")
            if reasons:
                matches.append(
                    DuplicateIndicator(
                        existing_request_id=rec.request_id,
                        existing_household_id=rec.linked_household_id,
                        match_reasons=reasons,
                    )
                )
        return matches

    def _append_audit(
        self,
        record: StaffIntakeRecord,
        *,
        actor_id: str,
        actor_role: str,
        action: str,
        detail: str,
    ) -> None:
        record.audit_events.append(
            IntakeAuditEvent(
                event_id=f"evt-{uuid.uuid4().hex[:10]}",
                timestamp=_utc_now(),
                actor_id=actor_id,
                actor_role=actor_role,
                action=action,
                detail=detail,
            )
        )

    def _to_public_receipt(
        self,
        wrapper: _InternalIntakeRecord,
        *,
        include_token: bool,
        message: str,
    ) -> PublicIntakeReceipt:
        rec = wrapper.record
        return PublicIntakeReceipt(
            request_id=rec.request_id,
            reference_code=rec.reference_code,
            resume_token=wrapper.resume_token if include_token else None,
            status=rec.status,
            missing_fields=list(rec.missing_fields),
            category=rec.category,
            urgency=rec.urgency,
            source=rec.source,
            created_at=rec.created_at,
            updated_at=rec.updated_at,
            submitted_at=rec.submitted_at,
            privacy_notice_version=rec.privacy_notice_version,
            message=message,
        )

    def create_public_draft(
        self,
        *,
        tenant_id: str,
        client_key: str,
        payload: PublicDraftCreate,
    ) -> PublicIntakeReceipt:
        self.rate_limiter.check_and_record(client_key)
        self._check_honeypot(payload.website_url)

        now = _utc_now()
        request_id = f"int-{uuid.uuid4().hex[:12]}"
        reference_code = f"BB-{secrets.token_hex(4).upper()}"
        resume_token = secrets.token_urlsafe(24)

        missing = self._compute_missing_fields(
            primary_name=payload.primary_name,
            household_size=payload.household_size,
            phone=payload.phone,
            email=payload.email,
            source="public_web",
        )
        duplicates = self._find_duplicates(
            tenant_id=tenant_id,
            exclude_request_id=request_id,
            primary_name=payload.primary_name,
            phone=payload.phone,
            email=payload.email,
        )

        record = StaffIntakeRecord(
            request_id=request_id,
            reference_code=reference_code,
            tenant_id=tenant_id,
            status="draft",
            source="public_web",
            category=payload.category,
            urgency=payload.urgency,
            primary_name=payload.primary_name,
            household_size=payload.household_size,
            zip_code=payload.zip_code,
            phone=payload.phone,
            email=payload.email,
            preferred_language=payload.preferred_language,
            notes=payload.notes,
            missing_fields=missing,
            duplicate_indicators=duplicates,
            privacy_notice_acknowledged=payload.privacy_notice_acknowledged,
            privacy_notice_version=PRIVACY_NOTICE_VERSION,
            created_at=now,
            updated_at=now,
        )
        self._append_audit(
            record,
            actor_id="public-applicant",
            actor_role="public",
            action="public_draft_created",
            detail="Public intake draft saved.",
        )
        wrapper = _InternalIntakeRecord(record=record, resume_token=resume_token)
        self._records[request_id] = wrapper
        self._by_reference[reference_code] = request_id
        return self._to_public_receipt(
            wrapper,
            include_token=True,
            message="Draft saved. Keep your reference code and resume token private.",
        )

    def update_public_draft(
        self,
        *,
        tenant_id: str,
        client_key: str,
        request_id: str,
        resume_token: str | None,
        payload: PublicDraftUpdate,
    ) -> PublicIntakeReceipt:
        self.rate_limiter.check_and_record(client_key)
        self._check_honeypot(payload.website_url)

        wrapper = self._records.get(request_id)
        if (
            wrapper is None
            or wrapper.record.tenant_id != tenant_id
            or not resume_token
            or not hmac.compare_digest(wrapper.resume_token, resume_token)
        ):
            raise IntakeWorkflowError(404, "Intake request not found.")

        rec = wrapper.record
        if rec.status not in {"draft", "missing_information"}:
            raise IntakeWorkflowError(409, "Intake request can no longer be edited.")

        updates = payload.model_dump(exclude_unset=True, exclude={"website_url"})
        for field_name, value in updates.items():
            setattr(rec, field_name, value)
        rec.updated_at = _utc_now()
        rec.missing_fields = self._compute_missing_fields(
            primary_name=rec.primary_name,
            household_size=rec.household_size,
            phone=rec.phone,
            email=rec.email,
            source=rec.source,
        )
        rec.duplicate_indicators = self._find_duplicates(
            tenant_id=tenant_id,
            exclude_request_id=rec.request_id,
            primary_name=rec.primary_name,
            phone=rec.phone,
            email=rec.email,
        )
        self._append_audit(
            rec,
            actor_id="public-applicant",
            actor_role="public",
            action="public_draft_updated",
            detail="Public intake draft resumed and updated.",
        )
        return self._to_public_receipt(
            wrapper,
            include_token=False,
            message="Draft updated.",
        )

    def submit_public_intake(
        self,
        *,
        tenant_id: str,
        client_key: str,
        payload: PublicIntakeSubmit,
        resume_token: str | None = None,
    ) -> PublicIntakeReceipt:
        self.rate_limiter.check_and_record(client_key)
        self._check_honeypot(payload.website_url)

        now = _utc_now()
        if payload.request_id:
            wrapper = self._records.get(payload.request_id)
            if (
                wrapper is None
                or wrapper.record.tenant_id != tenant_id
                or not resume_token
                or not hmac.compare_digest(wrapper.resume_token, resume_token)
            ):
                raise IntakeWorkflowError(404, "Intake request not found.")
            rec = wrapper.record
            if rec.status not in {"draft", "missing_information"}:
                raise IntakeWorkflowError(409, "Intake request was already submitted.")
            if payload.primary_name is not None:
                rec.primary_name = payload.primary_name
            if payload.household_size is not None:
                rec.household_size = payload.household_size
            if payload.zip_code is not None:
                rec.zip_code = payload.zip_code
            if payload.phone is not None:
                rec.phone = payload.phone
            if payload.email is not None:
                rec.email = payload.email
            if payload.notes is not None:
                rec.notes = payload.notes
            if payload.privacy_notice_acknowledged:
                rec.privacy_notice_acknowledged = True
            rec.category = payload.category
            rec.urgency = payload.urgency
            include_token = False
        else:
            request_id = f"int-{uuid.uuid4().hex[:12]}"
            reference_code = f"BB-{secrets.token_hex(4).upper()}"
            new_token = secrets.token_urlsafe(24)
            rec = StaffIntakeRecord(
                request_id=request_id,
                reference_code=reference_code,
                tenant_id=tenant_id,
                status="draft",
                source="public_web",
                category=payload.category,
                urgency=payload.urgency,
                primary_name=payload.primary_name,
                household_size=payload.household_size,
                zip_code=payload.zip_code,
                phone=payload.phone,
                email=payload.email,
                preferred_language=payload.preferred_language,
                notes=payload.notes,
                privacy_notice_acknowledged=payload.privacy_notice_acknowledged,
                privacy_notice_version=PRIVACY_NOTICE_VERSION,
                created_at=now,
                updated_at=now,
            )
            wrapper = _InternalIntakeRecord(record=rec, resume_token=new_token)
            self._records[request_id] = wrapper
            self._by_reference[reference_code] = request_id
            include_token = True

        if not rec.privacy_notice_acknowledged:
            raise IntakeWorkflowError(
                422,
                "Privacy notice acknowledgement is required before submitting.",
            )

        missing = self._compute_missing_fields(
            primary_name=rec.primary_name,
            household_size=rec.household_size,
            phone=rec.phone,
            email=rec.email,
            source="public_web",
        )
        rec.missing_fields = missing
        rec.duplicate_indicators = self._find_duplicates(
            tenant_id=tenant_id,
            exclude_request_id=rec.request_id,
            primary_name=rec.primary_name,
            phone=rec.phone,
            email=rec.email,
        )
        rec.updated_at = now

        if missing:
            if not payload.allow_incomplete:
                raise IntakeWorkflowError(
                    422,
                    f"Missing required intake information: {', '.join(missing)}.",
                )
            rec.status = "missing_information"
            self._append_audit(
                rec,
                actor_id="public-applicant",
                actor_role="public",
                action="public_intake_incomplete",
                detail=f"Saved in missing_information state: {', '.join(missing)}",
            )
            return self._to_public_receipt(
                wrapper,
                include_token=include_token,
                message="Request saved with missing information. Resume using your token to complete.",
            )

        rec.status = "submitted"
        rec.submitted_at = now
        self._append_audit(
            rec,
            actor_id="public-applicant",
            actor_role="public",
            action="public_intake_submitted",
            detail="Public intake submitted for private staff review.",
        )
        return self._to_public_receipt(
            wrapper,
            include_token=include_token,
            message="Thank you. Your private request has been received for staff review.",
        )

    def get_public_status(
        self,
        *,
        tenant_id: str,
        client_key: str,
        reference_code: str,
        resume_token: str | None,
    ) -> PublicIntakeReceipt:
        self.rate_limiter.check_and_record(client_key)
        request_id = self._by_reference.get(reference_code)
        wrapper = self._records.get(request_id) if request_id else None
        if (
            wrapper is None
            or wrapper.record.tenant_id != tenant_id
            or not resume_token
            or not hmac.compare_digest(wrapper.resume_token, resume_token)
        ):
            raise IntakeWorkflowError(404, "Intake request not found.")
        return self._to_public_receipt(
            wrapper,
            include_token=False,
            message="Intake request status retrieved.",
        )

    def create_staff_intake(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        payload: StaffIntakeCreate,
        as_draft: bool = False,
    ) -> StaffIntakeRecord:
        self._require_staff(actor_role)

        if payload.idempotency_key:
            idem_key = (tenant_id, payload.idempotency_key)
            existing_id = self._idempotency.get(idem_key)
            if existing_id and existing_id in self._records:
                return self._records[existing_id].record

        now = _utc_now()
        request_id = f"int-{uuid.uuid4().hex[:12]}"
        reference_code = f"BB-{secrets.token_hex(4).upper()}"
        resume_token = secrets.token_urlsafe(24)

        missing = self._compute_missing_fields(
            primary_name=payload.primary_name,
            household_size=payload.household_size,
            phone=payload.phone,
            email=payload.email,
            source=payload.source,
        )
        duplicates = self._find_duplicates(
            tenant_id=tenant_id,
            exclude_request_id=request_id,
            primary_name=payload.primary_name,
            phone=payload.phone,
            email=payload.email,
        )

        if as_draft:
            status: IntakeStatus = "draft"
            submitted_at = None
            action = "staff_draft_created"
            detail = f"Staff draft created via {payload.source}."
        elif missing:
            if not payload.allow_incomplete:
                raise IntakeWorkflowError(
                    422,
                    f"Missing required intake information: {', '.join(missing)}.",
                )
            status = "missing_information"
            submitted_at = None
            action = "staff_intake_incomplete"
            detail = f"Staff intake saved as missing_information: {', '.join(missing)}."
        else:
            status = "linked" if payload.linked_household_id else "submitted"
            submitted_at = now
            action = "staff_intake_submitted"
            detail = (
                f"Staff intake submitted via {payload.source}"
                + (
                    f" and linked to household {payload.linked_household_id}."
                    if payload.linked_household_id
                    else "."
                )
            )

        record = StaffIntakeRecord(
            request_id=request_id,
            reference_code=reference_code,
            tenant_id=tenant_id,
            status=status,
            source=payload.source,
            category=payload.category,
            urgency=payload.urgency,
            primary_name=payload.primary_name,
            household_size=payload.household_size,
            zip_code=payload.zip_code,
            phone=payload.phone,
            email=payload.email,
            preferred_language=payload.preferred_language,
            notes=payload.notes,
            missing_fields=missing,
            linked_household_id=payload.linked_household_id,
            duplicate_indicators=duplicates,
            privacy_notice_acknowledged=True,
            privacy_notice_version=PRIVACY_NOTICE_VERSION,
            created_at=now,
            updated_at=now,
            submitted_at=submitted_at,
        )
        self._append_audit(
            record,
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            detail=detail,
        )
        wrapper = _InternalIntakeRecord(record=record, resume_token=resume_token)
        self._records[request_id] = wrapper
        self._by_reference[reference_code] = request_id
        if payload.idempotency_key:
            self._idempotency[(tenant_id, payload.idempotency_key)] = request_id
        return record

    def request_missing_info(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        request_id: str,
        payload: MissingInfoRequest,
    ) -> StaffIntakeRecord:
        self._require_staff(actor_role)
        wrapper = self._records.get(request_id)
        if wrapper is None or wrapper.record.tenant_id != tenant_id:
            raise IntakeWorkflowError(404, "Intake request not found.")
        rec = wrapper.record
        rec.status = "missing_information"
        rec.missing_fields = list(dict.fromkeys(payload.missing_fields))
        rec.staff_note = payload.staff_note
        rec.updated_at = _utc_now()
        self._append_audit(
            rec,
            actor_id=actor_id,
            actor_role=actor_role,
            action="missing_information_requested",
            detail=f"Requested fields: {', '.join(rec.missing_fields)} ({payload.staff_note})",
        )
        return rec

    def link_household(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        request_id: str,
        payload: LinkHouseholdRequest,
    ) -> StaffIntakeRecord:
        self._require_staff(actor_role)
        wrapper = self._records.get(request_id)
        if wrapper is None or wrapper.record.tenant_id != tenant_id:
            raise IntakeWorkflowError(404, "Intake request not found.")
        rec = wrapper.record
        rec.linked_household_id = payload.household_id
        if rec.status in {"submitted", "under_review"}:
            rec.status = "linked"
        rec.updated_at = _utc_now()
        self._append_audit(
            rec,
            actor_id=actor_id,
            actor_role=actor_role,
            action="household_linked",
            detail=f"Linked to household {payload.household_id}: {payload.reason}",
        )
        return rec

    def list_staff_requests(
        self,
        *,
        tenant_id: str,
        actor_role: str,
        status: IntakeStatus | None = None,
        urgency: UrgencyLevel | None = None,
        source: IntakeSource | None = None,
        category: IntakeCategory | None = None,
    ) -> list[StaffIntakeRecord]:
        self._require_staff(actor_role)
        results: list[StaffIntakeRecord] = []
        for wrapper in self._records.values():
            rec = wrapper.record
            if rec.tenant_id != tenant_id:
                continue
            if status and rec.status != status:
                continue
            if urgency and rec.urgency != urgency:
                continue
            if source and rec.source != source:
                continue
            if category and rec.category != category:
                continue
            results.append(rec)
        results.sort(key=lambda r: r.created_at, reverse=True)
        return results

    def get_staff_request(
        self,
        *,
        tenant_id: str,
        actor_role: str,
        request_id: str,
    ) -> StaffIntakeRecord:
        self._require_staff(actor_role)
        wrapper = self._records.get(request_id)
        if wrapper is None or wrapper.record.tenant_id != tenant_id:
            raise IntakeWorkflowError(404, "Intake request not found.")
        return wrapper.record


intake_workflow_service = IntakeWorkflowService()
