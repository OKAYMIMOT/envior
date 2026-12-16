"""In-memory domain store and business rules for PR 1.4 — Household & Intake."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import re
from threading import Lock
import time
import uuid

from app.models import (
    AuditEvent,
    DuplicateCandidate,
    HouseholdCreate,
    HouseholdCreateResponse,
    HouseholdMergeRequest,
    HouseholdMergeResult,
    HouseholdRecord,
    HouseholdUpdate,
    IntakeCreate,
    IntakeRecord,
    IntakeUpdate,
    PrivacyNotice,
    PublicIntakeReceipt,
    PublicIntakeRequest,
)


PRIVACY_NOTICE = PrivacyNotice(
    version="2026.1",
    title="Big Bear Food Pantry Privacy Notice",
    summary=(
        "We collect only the minimum household and contact details needed to coordinate "
        "food assistance and follow-up."
    ),
    data_minimization=(
        "Do not submit sensitive government IDs or medical records. Information is visible "
        "only to authorized pantry staff."
    ),
    retention_policy=(
        "Records are retained and exported only under approved Big Bear pantry policy."
    ),
    ai_advisory_notice=(
        "Automated tools are advisory only; authorized pantry staff make all service decisions."
    ),
)

STAFF_ROLES = {"staff", "coordinator", "admin"}
MERGE_ROLES = {"coordinator", "admin"}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_phone(phone: str | None) -> str:
    if not phone:
        return ""
    return re.sub(r"\D+", "", phone)


def _normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(value.strip().lower().split())


class DomainError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class HouseholdIntakeStore:
    """Thread-safe store enforcing tenant isolation, duplicate checks, and rate limits."""

    def __init__(self, rate_limit_max: int = 5, rate_limit_window_seconds: int = 60) -> None:
        self._lock = Lock()
        self.rate_limit_max = rate_limit_max
        self.rate_limit_window_seconds = rate_limit_window_seconds
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._households: dict[str, HouseholdRecord] = {}
            self._intakes: dict[str, IntakeRecord] = {}
            self._audit: list[AuditEvent] = []
            self._public_hits: dict[str, list[float]] = defaultdict(list)

    def _record_audit(
        self,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        action: str,
        target_type: str,
        target_id: str,
        details: dict[str, str | int | bool | None] | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details or {},
            timestamp=_utc_now(),
        )
        self._audit.append(event)
        return event

    def _find_duplicates_unlocked(
        self,
        tenant_id: str,
        primary_name: str,
        phone: str | None,
        email: str | None,
        zip_code: str | None,
        exclude_id: str | None = None,
    ) -> list[DuplicateCandidate]:
        norm_name = _normalize_text(primary_name)
        norm_phone = _normalize_phone(phone)
        norm_email = _normalize_text(email)
        norm_zip = _normalize_text(zip_code)
        candidates: list[DuplicateCandidate] = []

        for existing in self._households.values():
            if existing.tenant_id != tenant_id or existing.status != "active":
                continue
            if exclude_id and existing.id == exclude_id:
                continue

            reasons: list[str] = []
            if norm_phone and _normalize_phone(existing.phone) == norm_phone:
                reasons.append("matching_phone")
            if norm_email and _normalize_text(existing.email) == norm_email:
                reasons.append("matching_email")
            if norm_name and _normalize_text(existing.primary_name) == norm_name:
                if not norm_zip or _normalize_text(existing.zip_code) == norm_zip:
                    reasons.append("matching_name_and_area")

            if reasons:
                candidates.append(
                    DuplicateCandidate(
                        household_id=existing.id,
                        primary_name=existing.primary_name,
                        match_reasons=reasons,
                    )
                )
        return candidates

    def create_household(
        self,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        payload: HouseholdCreate,
    ) -> HouseholdCreateResponse:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to create household records.")

        with self._lock:
            warnings = self._find_duplicates_unlocked(
                tenant_id=tenant_id,
                primary_name=payload.primary_name,
                phone=payload.phone,
                email=payload.email,
                zip_code=payload.zip_code,
            )
            now = _utc_now()
            record = HouseholdRecord(
                id=f"hh_{uuid.uuid4().hex[:12]}",
                tenant_id=tenant_id,
                primary_name=payload.primary_name.strip(),
                household_size=payload.household_size,
                zip_code=payload.zip_code.strip() if payload.zip_code else None,
                phone=payload.phone.strip() if payload.phone else None,
                email=payload.email.strip().lower() if payload.email else None,
                contact_preferences=payload.contact_preferences,
                accessibility=payload.accessibility,
                status="active",
                created_at=now,
                updated_at=now,
            )
            self._households[record.id] = record
            self._record_audit(
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="household.create",
                target_type="household",
                target_id=record.id,
                details={"duplicate_warning_count": len(warnings)},
            )
            return HouseholdCreateResponse(household=record, duplicate_warnings=warnings)

    def search_households(
        self,
        tenant_id: str,
        actor_role: str,
        q: str | None = None,
        zip_code: str | None = None,
        include_merged: bool = False,
    ) -> list[HouseholdRecord]:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to search household records.")

        norm_q = _normalize_text(q)
        norm_phone_q = _normalize_phone(q)
        norm_zip = _normalize_text(zip_code)

        with self._lock:
            results: list[HouseholdRecord] = []
            for hh in self._households.values():
                if hh.tenant_id != tenant_id:
                    continue
                if not include_merged and hh.status == "merged":
                    continue
                if norm_zip and _normalize_text(hh.zip_code) != norm_zip:
                    continue
                if norm_q:
                    name_match = norm_q in _normalize_text(hh.primary_name)
                    email_match = norm_q in _normalize_text(hh.email)
                    phone_match = bool(norm_phone_q) and norm_phone_q in _normalize_phone(hh.phone)
                    if not (name_match or email_match or phone_match):
                        continue
                results.append(hh)
            return sorted(results, key=lambda item: item.created_at, reverse=True)

    def get_household(self, tenant_id: str, actor_role: str, household_id: str) -> HouseholdRecord:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to view household records.")
        with self._lock:
            hh = self._households.get(household_id)
            if not hh or hh.tenant_id != tenant_id:
                raise DomainError(404, "Household not found.")
            return hh

    def update_household(
        self,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        household_id: str,
        payload: HouseholdUpdate,
    ) -> HouseholdRecord:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to update household records.")

        with self._lock:
            hh = self._households.get(household_id)
            if not hh or hh.tenant_id != tenant_id:
                raise DomainError(404, "Household not found.")
            if hh.status == "merged":
                raise DomainError(409, "Cannot edit a merged household record.")

            updates = payload.model_dump(exclude_unset=True, exclude={"correction_reason"})
            if "primary_name" in updates and updates["primary_name"]:
                updates["primary_name"] = updates["primary_name"].strip()
            if "email" in updates and updates["email"]:
                updates["email"] = updates["email"].strip().lower()
            updates["updated_at"] = _utc_now()

            updated = hh.model_copy(update=updates)
            self._households[household_id] = updated
            self._record_audit(
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="household.update",
                target_type="household",
                target_id=household_id,
                details={
                    "reason": payload.correction_reason,
                    "changed_fields": ",".join(sorted(k for k in updates if k != "updated_at")),
                },
            )
            return updated

    def merge_households(
        self,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        payload: HouseholdMergeRequest,
    ) -> HouseholdMergeResult:
        if actor_role not in MERGE_ROLES:
            raise DomainError(403, "Only coordinators or admins can merge household records.")
        if not payload.confirm:
            raise DomainError(400, "Explicit review confirmation (confirm=true) is required.")
        if payload.source_household_id == payload.target_household_id:
            raise DomainError(400, "Source and target households must be different.")

        with self._lock:
            source = self._households.get(payload.source_household_id)
            target = self._households.get(payload.target_household_id)
            if not source or source.tenant_id != tenant_id:
                raise DomainError(404, "Source household not found.")
            if not target or target.tenant_id != tenant_id:
                raise DomainError(404, "Target household not found.")
            if source.status == "merged":
                raise DomainError(409, "Source household is already merged.")
            if target.status != "active":
                raise DomainError(409, "Target household must be active.")

            now = _utc_now()
            relinked = 0
            for intake_id, intake in list(self._intakes.items()):
                if intake.tenant_id == tenant_id and intake.household_id == source.id:
                    self._intakes[intake_id] = intake.model_copy(
                        update={"household_id": target.id, "updated_at": now}
                    )
                    relinked += 1

            self._households[source.id] = source.model_copy(
                update={"status": "merged", "merged_into_id": target.id, "updated_at": now}
            )
            event = self._record_audit(
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="household.merge",
                target_type="household",
                target_id=target.id,
                details={
                    "source_household_id": source.id,
                    "relinked_intake_count": relinked,
                    "reason": payload.reason,
                },
            )
            return HouseholdMergeResult(
                merged_source_id=source.id,
                target_household_id=target.id,
                relinked_intake_count=relinked,
                audit_event_id=event.id,
            )

    def export_household(self, tenant_id: str, actor_id: str, actor_role: str, household_id: str) -> dict:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to export household records.")
        with self._lock:
            hh = self._households.get(household_id)
            if not hh or hh.tenant_id != tenant_id:
                raise DomainError(404, "Household not found.")
            intakes = [
                intake.model_dump(mode="json")
                for intake in self._intakes.values()
                if intake.tenant_id == tenant_id and intake.household_id == household_id
            ]
            self._record_audit(
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="household.export",
                target_type="household",
                target_id=household_id,
                details={"intake_count": len(intakes)},
            )
            return {
                "household": hh.model_dump(mode="json"),
                "intake_history": intakes,
                "exported_at": _utc_now().isoformat(),
            }

    def submit_public_intake(
        self,
        tenant_id: str,
        client_key: str,
        payload: PublicIntakeRequest,
    ) -> PublicIntakeReceipt:
        if payload.website.strip():
            raise DomainError(400, "Submission rejected.")
        if not payload.privacy_acknowledged:
            raise DomainError(400, "Privacy notice acknowledgment is required.")

        now_ts = time.monotonic()
        with self._lock:
            recent = [
                ts for ts in self._public_hits[client_key]
                if now_ts - ts < self.rate_limit_window_seconds
            ]
            if len(recent) >= self.rate_limit_max:
                self._public_hits[client_key] = recent
                raise DomainError(429, "Too many intake submissions. Please try again later.")
            recent.append(now_ts)
            self._public_hits[client_key] = recent

            missing_fields: list[str] = []
            if not payload.phone and not payload.email:
                missing_fields.append("contact_method")
            if not payload.zip_code:
                missing_fields.append("zip_code")

            now = _utc_now()
            ref_code = f"HL-{uuid.uuid4().hex[:8].upper()}"
            status = "missing_info" if missing_fields else "received"
            contact_hint = payload.phone or payload.email or "none"

            record = IntakeRecord(
                id=f"int_{uuid.uuid4().hex[:12]}",
                reference_code=ref_code,
                tenant_id=tenant_id,
                household_id=None,
                source="public",
                status=status,
                category=payload.category.strip(),
                urgency=payload.urgency,
                notes=payload.notes.strip() if payload.notes else None,
                missing_fields=missing_fields,
                assigned_to=None,
                public_contact_name=payload.contact_name.strip(),
                public_contact_hint=contact_hint,
                created_at=now,
                updated_at=now,
            )
            self._intakes[record.id] = record
            self._record_audit(
                tenant_id=tenant_id,
                actor_id="public_web",
                actor_role="public",
                action="intake.public_submit",
                target_type="intake",
                target_id=record.id,
                details={"reference_code": ref_code, "status": status},
            )
            # Non-enumerating generic response: never reveals household existence
            return PublicIntakeReceipt(
                reference_code=ref_code,
                status="received",
                message=(
                    "Your request has been received for private staff review. "
                    "Please keep your reference code for follow-up."
                ),
                received_at=now,
            )

    def create_staff_intake(
        self,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        payload: IntakeCreate,
    ) -> IntakeRecord:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to create staff intake records.")

        with self._lock:
            if payload.household_id:
                hh = self._households.get(payload.household_id)
                if not hh or hh.tenant_id != tenant_id:
                    raise DomainError(404, "Linked household not found.")
                if hh.status == "merged":
                    raise DomainError(409, "Cannot link intake to a merged household.")

            now = _utc_now()
            if payload.save_as_draft:
                status = "draft"
            elif payload.missing_fields:
                status = "missing_info"
            elif payload.assigned_to:
                status = "assigned"
            else:
                status = "received"

            record = IntakeRecord(
                id=f"int_{uuid.uuid4().hex[:12]}",
                reference_code=f"HL-{uuid.uuid4().hex[:8].upper()}",
                tenant_id=tenant_id,
                household_id=payload.household_id,
                source="staff",
                status=status,
                category=payload.category.strip(),
                urgency=payload.urgency,
                notes=payload.notes.strip() if payload.notes else None,
                missing_fields=list(payload.missing_fields),
                assigned_to=payload.assigned_to,
                created_at=now,
                updated_at=now,
            )
            self._intakes[record.id] = record
            self._record_audit(
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="intake.staff_create",
                target_type="intake",
                target_id=record.id,
                details={"status": status, "household_id": payload.household_id},
            )
            return record

    def list_intakes(
        self,
        tenant_id: str,
        actor_role: str,
        status: str | None = None,
        urgency: str | None = None,
        source: str | None = None,
        household_id: str | None = None,
    ) -> list[IntakeRecord]:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to view intake queue.")
        with self._lock:
            items = [
                item for item in self._intakes.values()
                if item.tenant_id == tenant_id
                and (not status or item.status == status)
                and (not urgency or item.urgency == urgency)
                and (not source or item.source == source)
                and (not household_id or item.household_id == household_id)
            ]
            return sorted(items, key=lambda item: item.created_at, reverse=True)

    def get_intake(self, tenant_id: str, actor_role: str, intake_id: str) -> IntakeRecord:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to view intake details.")
        with self._lock:
            item = self._intakes.get(intake_id)
            if not item or item.tenant_id != tenant_id:
                raise DomainError(404, "Intake request not found.")
            return item

    def update_intake(
        self,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        intake_id: str,
        payload: IntakeUpdate,
    ) -> IntakeRecord:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to update intake requests.")

        with self._lock:
            item = self._intakes.get(intake_id)
            if not item or item.tenant_id != tenant_id:
                raise DomainError(404, "Intake request not found.")

            updates = payload.model_dump(exclude_unset=True, exclude={"reason"})
            if "household_id" in updates and updates["household_id"]:
                hh = self._households.get(updates["household_id"])
                if not hh or hh.tenant_id != tenant_id:
                    raise DomainError(404, "Linked household not found.")
                if hh.status == "merged":
                    raise DomainError(409, "Cannot link intake to a merged household.")

            updates["updated_at"] = _utc_now()
            updated = item.model_copy(update=updates)
            self._intakes[intake_id] = updated
            self._record_audit(
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="intake.update",
                target_type="intake",
                target_id=intake_id,
                details={
                    "status": updated.status,
                    "assigned_to": updated.assigned_to,
                    "reason": payload.reason,
                },
            )
            return updated

    def list_audit_events(self, tenant_id: str, actor_role: str, limit: int = 50) -> list[AuditEvent]:
        if actor_role not in STAFF_ROLES:
            raise DomainError(403, "Not authorized to view audit logs.")
        with self._lock:
            events = [e for e in self._audit if e.tenant_id == tenant_id]
            return list(reversed(events[-limit:]))


store = HouseholdIntakeStore()
