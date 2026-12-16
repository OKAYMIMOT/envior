"""PR 1.31 (PR 03) — Household identity, privacy-minimized records, and duplicate handling.

Enforces:
- Pantry-approved privacy-minimized household fields (rejects prohibited sensitive fields).
- Role- and tenant-restricted authorized search (no API permission bypass, no cross-tenant leakage).
- Explainable duplicate warnings with zero silent merges.
- Reviewed correction and two-step merge workflow with immutable audit history.
- Approved contact preferences and language/accessibility fields.
- Policy-governed retention, anonymization/deletion, and privacy-minimized export.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field


ContactChannel = Literal["phone", "sms", "email", "in_person", "none"]
HouseholdIdentityStatus = Literal["active", "merged", "anonymized", "deleted"]
MergeProposalStatus = Literal["pending_review", "approved", "rejected"]
RetentionActionMode = Literal["anonymize", "delete"]

STAFF_ROLES = {"staff", "coordinator", "director", "admin"}
REVIEWER_ROLES = {"coordinator", "director", "admin"}

APPROVED_HOUSEHOLD_FIELDS: tuple[str, ...] = (
    "primary_name",
    "household_size",
    "zip_code",
    "phone",
    "email",
    "contact_preferences",
    "accessibility",
)

PROHIBITED_SENSITIVE_FIELDS: tuple[str, ...] = (
    "ssn",
    "social_security_number",
    "immigration_status",
    "citizenship_status",
    "full_dob",
    "date_of_birth",
    "drivers_license",
    "medical_diagnosis",
    "income_proof",
    "bank_account",
)

DEFAULT_RETENTION_DAYS = 365


class IdentityDomainError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class ContactPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferred_channel: ContactChannel = "in_person"
    allow_sms: bool = False
    allow_email: bool = False
    allow_phone: bool = False
    do_not_contact: bool = False
    best_time: str | None = Field(default=None, max_length=80)


class LanguageAccessibility(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferred_language: str = Field(default="en", min_length=2, max_length=20)
    interpreter_needed: bool = False
    mobility_assistance: bool = False
    large_print_needed: bool = False
    dietary_notes: str | None = Field(default=None, max_length=240)
    accessibility_notes: str | None = Field(default=None, max_length=240)


class HouseholdIdentityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_name: str = Field(..., min_length=2, max_length=120)
    household_size: int = Field(default=1, ge=1, le=25)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    contact_preferences: ContactPreferences = Field(default_factory=ContactPreferences)
    accessibility: LanguageAccessibility = Field(default_factory=LanguageAccessibility)


class HouseholdCorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_name: str | None = Field(default=None, min_length=2, max_length=120)
    household_size: int | None = Field(default=None, ge=1, le=25)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    contact_preferences: ContactPreferences | None = None
    accessibility: LanguageAccessibility | None = None
    correction_reason: str = Field(..., min_length=5, max_length=240)


class DuplicateCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_name: str | None = Field(default=None, max_length=120)
    zip_code: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)


class DuplicateWarning(BaseModel):
    household_id: str
    primary_name: str
    confidence: Literal["high", "medium"]
    match_reasons: list[str]


class HouseholdIdentityRecord(BaseModel):
    id: str
    tenant_id: str
    primary_name: str
    household_size: int
    zip_code: str | None = None
    phone: str | None = None
    email: str | None = None
    contact_preferences: ContactPreferences
    accessibility: LanguageAccessibility
    status: HouseholdIdentityStatus = "active"
    merged_into_id: str | None = None
    last_activity_at: datetime
    created_at: datetime
    updated_at: datetime


class HouseholdIdentityCreateResponse(BaseModel):
    household: HouseholdIdentityRecord
    duplicate_warnings: list[DuplicateWarning] = Field(default_factory=list)
    silent_merge_performed: Literal[False] = False


class MergeProposalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_household_id: str
    target_household_id: str
    reason: str = Field(..., min_length=5, max_length=300)


class MergeProposalReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    review_notes: str = Field(..., min_length=5, max_length=300)
    confirm_explicit: bool = False


class MergeProposalRecord(BaseModel):
    id: str
    tenant_id: str
    source_household_id: str
    target_household_id: str
    reason: str
    status: MergeProposalStatus = "pending_review"
    proposed_by: str
    reviewed_by: str | None = None
    review_notes: str | None = None
    created_at: datetime
    reviewed_at: datetime | None = None


class RetentionActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: RetentionActionMode
    reason: str = Field(..., min_length=5, max_length=240)
    confirm_explicit: bool = False


class RetentionActionResult(BaseModel):
    household_id: str
    mode: RetentionActionMode
    status: HouseholdIdentityStatus
    audit_event_id: str
    processed_at: datetime


class HouseholdIdentityPolicy(BaseModel):
    policy_version: str = "2026.1-pr03"
    approved_fields: list[str]
    prohibited_fields: list[str]
    retention_days: int = DEFAULT_RETENTION_DAYS
    silent_merge_allowed: bool = False
    merge_requires_reviewer_role: list[str]
    deletion_modes: list[str] = ["anonymize", "delete"]
    export_format: str = "privacy-minimized-json"


class IdentityAuditEvent(BaseModel):
    id: str
    tenant_id: str
    actor_id: str
    actor_role: str
    action: str
    target_type: str
    target_id: str
    details: dict[str, str | int | bool | None] = Field(default_factory=dict)
    timestamp: datetime


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _norm_phone(phone: str | None) -> str:
    if not phone:
        return ""
    return re.sub(r"\D+", "", phone)


def _norm_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(value.strip().lower().split())


class HouseholdIdentityService:
    """In-memory tenant-isolated household identity and privacy service."""

    def __init__(self) -> None:
        self._households: dict[str, HouseholdIdentityRecord] = {}
        self._merge_proposals: dict[str, MergeProposalRecord] = {}
        self._audit: list[IdentityAuditEvent] = []

    def reset(self) -> None:
        self._households.clear()
        self._merge_proposals.clear()
        self._audit.clear()

    def get_policy(self) -> HouseholdIdentityPolicy:
        return HouseholdIdentityPolicy(
            approved_fields=list(APPROVED_HOUSEHOLD_FIELDS),
            prohibited_fields=list(PROHIBITED_SENSITIVE_FIELDS),
            retention_days=DEFAULT_RETENTION_DAYS,
            silent_merge_allowed=False,
            merge_requires_reviewer_role=sorted(REVIEWER_ROLES),
        )

    def _require_role(self, actor_role: str, allowed: set[str], action_name: str) -> None:
        if actor_role not in allowed:
            raise IdentityDomainError(
                403,
                f"Role '{actor_role}' is not authorized to perform '{action_name}'.",
            )

    def _record_audit(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        action: str,
        target_type: str,
        target_id: str,
        details: dict[str, str | int | bool | None] | None = None,
    ) -> IdentityAuditEvent:
        event = IdentityAuditEvent(
            id=f"idaud-{uuid.uuid4().hex[:10]}",
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details or {},
            timestamp=_now(),
        )
        self._audit.append(event)
        return event

    def _find_duplicates(
        self,
        *,
        tenant_id: str,
        primary_name: str | None,
        zip_code: str | None,
        phone: str | None,
        email: str | None,
        exclude_id: str | None = None,
    ) -> list[DuplicateWarning]:
        norm_name = _norm_text(primary_name)
        norm_zip = _norm_text(zip_code)
        norm_phone = _norm_phone(phone)
        norm_email = _norm_text(email)

        warnings: list[DuplicateWarning] = []
        for rec in self._households.values():
            if rec.tenant_id != tenant_id or rec.status != "active":
                continue
            if exclude_id and rec.id == exclude_id:
                continue

            reasons: list[str] = []
            if norm_phone and _norm_phone(rec.phone) == norm_phone:
                reasons.append("matching_phone")
            if norm_email and _norm_text(rec.email) == norm_email:
                reasons.append("matching_email")
            if norm_name and _norm_text(rec.primary_name) == norm_name:
                if norm_zip and _norm_text(rec.zip_code) == norm_zip:
                    reasons.append("matching_name_and_zip")
                else:
                    reasons.append("matching_name")

            if reasons:
                confidence: Literal["high", "medium"] = (
                    "high"
                    if any(r in {"matching_phone", "matching_email", "matching_name_and_zip"} for r in reasons)
                    else "medium"
                )
                warnings.append(
                    DuplicateWarning(
                        household_id=rec.id,
                        primary_name=rec.primary_name,
                        confidence=confidence,
                        match_reasons=reasons,
                    )
                )
        return warnings

    def check_duplicates(
        self,
        *,
        tenant_id: str,
        actor_role: str,
        payload: DuplicateCheckRequest,
    ) -> list[DuplicateWarning]:
        self._require_role(actor_role, STAFF_ROLES, "duplicate_check")
        return self._find_duplicates(
            tenant_id=tenant_id,
            primary_name=payload.primary_name,
            zip_code=payload.zip_code,
            phone=payload.phone,
            email=payload.email,
        )

    def create_household(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        payload: HouseholdIdentityCreate,
    ) -> HouseholdIdentityCreateResponse:
        self._require_role(actor_role, STAFF_ROLES, "create_household")

        warnings = self._find_duplicates(
            tenant_id=tenant_id,
            primary_name=payload.primary_name,
            zip_code=payload.zip_code,
            phone=payload.phone,
            email=payload.email,
        )

        now = _now()
        record = HouseholdIdentityRecord(
            id=f"hhid-{uuid.uuid4().hex[:10]}",
            tenant_id=tenant_id,
            primary_name=payload.primary_name.strip(),
            household_size=payload.household_size,
            zip_code=payload.zip_code.strip() if payload.zip_code else None,
            phone=payload.phone.strip() if payload.phone else None,
            email=payload.email.strip().lower() if payload.email else None,
            contact_preferences=payload.contact_preferences,
            accessibility=payload.accessibility,
            status="active",
            last_activity_at=now,
            created_at=now,
            updated_at=now,
        )
        self._households[record.id] = record
        self._record_audit(
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="household_identity.created",
            target_type="household",
            target_id=record.id,
            details={
                "duplicate_warning_count": len(warnings),
                "preferred_language": record.accessibility.preferred_language,
                "preferred_channel": record.contact_preferences.preferred_channel,
            },
        )
        return HouseholdIdentityCreateResponse(
            household=record,
            duplicate_warnings=warnings,
            silent_merge_performed=False,
        )

    def search_households(
        self,
        *,
        tenant_id: str,
        actor_role: str,
        q: str | None = None,
        zip_code: str | None = None,
        preferred_language: str | None = None,
        include_inactive: bool = False,
    ) -> list[HouseholdIdentityRecord]:
        self._require_role(actor_role, STAFF_ROLES, "search_households")
        nq = _norm_text(q)
        nzip = _norm_text(zip_code)
        nlang = _norm_text(preferred_language)

        results: list[HouseholdIdentityRecord] = []
        for rec in self._households.values():
            if rec.tenant_id != tenant_id:
                continue
            if not include_inactive and rec.status != "active":
                continue
            if nzip and _norm_text(rec.zip_code) != nzip:
                continue
            if nlang and _norm_text(rec.accessibility.preferred_language) != nlang:
                continue
            if nq:
                haystack = " ".join(
                    [
                        _norm_text(rec.primary_name),
                        _norm_text(rec.email),
                        _norm_phone(rec.phone),
                        _norm_text(rec.zip_code),
                    ]
                )
                if nq not in haystack:
                    continue
            results.append(rec)
        return sorted(results, key=lambda r: r.created_at, reverse=True)

    def get_household(
        self,
        *,
        tenant_id: str,
        actor_role: str,
        household_id: str,
    ) -> HouseholdIdentityRecord:
        self._require_role(actor_role, STAFF_ROLES, "get_household")
        rec = self._households.get(household_id)
        if not rec or rec.tenant_id != tenant_id:
            raise IdentityDomainError(404, "Household record not found.")
        return rec

    def correct_household(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        household_id: str,
        payload: HouseholdCorrectionRequest,
    ) -> HouseholdIdentityRecord:
        self._require_role(actor_role, STAFF_ROLES, "correct_household")
        rec = self.get_household(
            tenant_id=tenant_id,
            actor_role=actor_role,
            household_id=household_id,
        )
        if rec.status != "active":
            raise IdentityDomainError(409, f"Cannot correct household in status '{rec.status}'.")

        changed_fields: list[str] = []
        update_data = payload.model_dump(exclude_unset=True, exclude={"correction_reason"})
        for field_name, value in update_data.items():
            if value is not None:
                changed_fields.append(field_name)

        now = _now()
        updated = rec.model_copy(
            update={
                **{k: v for k, v in update_data.items() if v is not None},
                "updated_at": now,
                "last_activity_at": now,
            }
        )
        self._households[household_id] = updated
        self._record_audit(
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="household_identity.corrected",
            target_type="household",
            target_id=household_id,
            details={
                "changed_fields": ",".join(sorted(changed_fields)),
                "correction_reason": payload.correction_reason,
            },
        )
        return updated

    def propose_merge(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        payload: MergeProposalCreate,
    ) -> MergeProposalRecord:
        self._require_role(actor_role, STAFF_ROLES, "propose_merge")
        if payload.source_household_id == payload.target_household_id:
            raise IdentityDomainError(400, "Cannot merge a household into itself.")

        source = self.get_household(
            tenant_id=tenant_id,
            actor_role=actor_role,
            household_id=payload.source_household_id,
        )
        target = self.get_household(
            tenant_id=tenant_id,
            actor_role=actor_role,
            household_id=payload.target_household_id,
        )
        if source.status != "active" or target.status != "active":
            raise IdentityDomainError(409, "Both source and target households must be active to propose a merge.")

        proposal = MergeProposalRecord(
            id=f"mrg-{uuid.uuid4().hex[:10]}",
            tenant_id=tenant_id,
            source_household_id=source.id,
            target_household_id=target.id,
            reason=payload.reason,
            status="pending_review",
            proposed_by=actor_id,
            created_at=_now(),
        )
        self._merge_proposals[proposal.id] = proposal
        self._record_audit(
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="household_identity.merge_proposed",
            target_type="merge_proposal",
            target_id=proposal.id,
            details={
                "source_household_id": source.id,
                "target_household_id": target.id,
                "reason": payload.reason,
            },
        )
        return proposal

    def list_merge_proposals(
        self,
        *,
        tenant_id: str,
        actor_role: str,
        status: MergeProposalStatus | None = None,
    ) -> list[MergeProposalRecord]:
        self._require_role(actor_role, STAFF_ROLES, "list_merge_proposals")
        items = [
            p
            for p in self._merge_proposals.values()
            if p.tenant_id == tenant_id and (status is None or p.status == status)
        ]
        return sorted(items, key=lambda p: p.created_at, reverse=True)

    def review_merge(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        proposal_id: str,
        payload: MergeProposalReview,
    ) -> MergeProposalRecord:
        self._require_role(actor_role, REVIEWER_ROLES, "review_merge")
        proposal = self._merge_proposals.get(proposal_id)
        if not proposal or proposal.tenant_id != tenant_id:
            raise IdentityDomainError(404, "Merge proposal not found.")
        if proposal.status != "pending_review":
            raise IdentityDomainError(409, f"Merge proposal already '{proposal.status}'.")

        now = _now()
        if payload.decision == "reject":
            updated = proposal.model_copy(
                update={
                    "status": "rejected",
                    "reviewed_by": actor_id,
                    "review_notes": payload.review_notes,
                    "reviewed_at": now,
                }
            )
            self._merge_proposals[proposal_id] = updated
            self._record_audit(
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="household_identity.merge_rejected",
                target_type="merge_proposal",
                target_id=proposal_id,
                details={"review_notes": payload.review_notes},
            )
            return updated

        if not payload.confirm_explicit:
            raise IdentityDomainError(
                400,
                "Explicit confirmation (confirm_explicit=true) is required to approve a household merge.",
            )

        source = self._households.get(proposal.source_household_id)
        target = self._households.get(proposal.target_household_id)
        if not source or not target or source.status != "active" or target.status != "active":
            raise IdentityDomainError(409, "Source and target households must remain active to complete merge.")

        self._households[source.id] = source.model_copy(
            update={
                "status": "merged",
                "merged_into_id": target.id,
                "updated_at": now,
            }
        )
        updated = proposal.model_copy(
            update={
                "status": "approved",
                "reviewed_by": actor_id,
                "review_notes": payload.review_notes,
                "reviewed_at": now,
            }
        )
        self._merge_proposals[proposal_id] = updated
        self._record_audit(
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="household_identity.merge_approved",
            target_type="household",
            target_id=target.id,
            details={
                "proposal_id": proposal_id,
                "merged_source_id": source.id,
                "review_notes": payload.review_notes,
            },
        )
        return updated

    def export_household(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        household_id: str,
    ) -> dict:
        self._require_role(actor_role, REVIEWER_ROLES, "export_household")
        rec = self.get_household(
            tenant_id=tenant_id,
            actor_role=actor_role,
            household_id=household_id,
        )
        event = self._record_audit(
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="household_identity.exported",
            target_type="household",
            target_id=household_id,
            details={"export_format": "privacy-minimized-json"},
        )
        return {
            "policy_version": self.get_policy().policy_version,
            "exported_at": _now().isoformat(),
            "audit_event_id": event.id,
            "household": rec.model_dump(mode="json"),
        }

    def execute_retention_action(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        household_id: str,
        payload: RetentionActionRequest,
    ) -> RetentionActionResult:
        self._require_role(actor_role, REVIEWER_ROLES, "retention_action")
        if not payload.confirm_explicit:
            raise IdentityDomainError(
                400,
                "Explicit confirmation (confirm_explicit=true) is required for retention deletion/anonymization.",
            )
        rec = self.get_household(
            tenant_id=tenant_id,
            actor_role=actor_role,
            household_id=household_id,
        )
        now = _now()
        new_status: HouseholdIdentityStatus = "anonymized" if payload.mode == "anonymize" else "deleted"
        scrubbed = rec.model_copy(
            update={
                "primary_name": "REDACTED",
                "phone": None,
                "email": None,
                "zip_code": rec.zip_code if payload.mode == "anonymize" else None,
                "contact_preferences": ContactPreferences(
                    preferred_channel="none",
                    do_not_contact=True,
                ),
                "accessibility": LanguageAccessibility(
                    preferred_language=rec.accessibility.preferred_language,
                ),
                "status": new_status,
                "updated_at": now,
            }
        )
        self._households[household_id] = scrubbed
        event = self._record_audit(
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action=f"household_identity.{payload.mode}",
            target_type="household",
            target_id=household_id,
            details={"reason": payload.reason, "new_status": new_status},
        )
        return RetentionActionResult(
            household_id=household_id,
            mode=payload.mode,
            status=new_status,
            audit_event_id=event.id,
            processed_at=now,
        )

    def list_retention_candidates(
        self,
        *,
        tenant_id: str,
        actor_role: str,
        inactive_days: int = DEFAULT_RETENTION_DAYS,
    ) -> list[HouseholdIdentityRecord]:
        self._require_role(actor_role, REVIEWER_ROLES, "list_retention_candidates")
        cutoff = _now() - timedelta(days=inactive_days)
        return [
            rec
            for rec in self._households.values()
            if rec.tenant_id == tenant_id
            and rec.status == "active"
            and rec.last_activity_at <= cutoff
        ]

    def list_audit_events(
        self,
        *,
        tenant_id: str,
        actor_role: str,
        limit: int = 50,
    ) -> list[IdentityAuditEvent]:
        self._require_role(actor_role, REVIEWER_ROLES, "list_audit_events")
        events = [e for e in self._audit if e.tenant_id == tenant_id]
        return list(reversed(events))[:limit]


household_identity_service = HouseholdIdentityService()
