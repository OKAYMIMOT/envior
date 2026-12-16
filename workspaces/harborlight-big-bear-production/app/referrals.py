"""PR 1.11 — 6.8 Referrals and partner coordination domain model and store.

Provides:
- Partner directory with services, service area, hours, contact details,
  eligibility notes, consent requirements, and last-verified tracking.
- Stale directory verification reminders.
- Auditable referral lifecycle with consent enforcement, follow-up tracking,
  and explicit outcome recording.
- Reconciled reporting that strictly distinguishes referrals sent from
  confirmed service received.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any
from uuid import uuid4


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_now() -> str:
    return _utc_now().isoformat()


def _parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class ReferralStatus(str, Enum):
    DRAFT = "draft"
    PENDING_CONSENT = "pending_consent"
    SENT = "sent"
    FOLLOW_UP_SCHEDULED = "follow_up_scheduled"
    SERVICE_RECEIVED = "service_received"
    DECLINED = "declined"
    UNABLE_TO_SERVE = "unable_to_serve"
    CLOSED_UNCONFIRMED = "closed_unconfirmed"


SENT_OR_BEYOND_STATUSES = {
    ReferralStatus.SENT,
    ReferralStatus.FOLLOW_UP_SCHEDULED,
    ReferralStatus.SERVICE_RECEIVED,
    ReferralStatus.UNABLE_TO_SERVE,
    ReferralStatus.CLOSED_UNCONFIRMED,
}

UNCONFIRMED_SENT_STATUSES = {
    ReferralStatus.SENT,
    ReferralStatus.FOLLOW_UP_SCHEDULED,
    ReferralStatus.CLOSED_UNCONFIRMED,
}

TERMINAL_OUTCOME_STATUSES = {
    ReferralStatus.SERVICE_RECEIVED,
    ReferralStatus.DECLINED,
    ReferralStatus.UNABLE_TO_SERVE,
    ReferralStatus.CLOSED_UNCONFIRMED,
}


@dataclass
class PartnerRecord:
    partner_id: str
    name: str
    services: list[str]
    service_area: str
    hours: str
    contact_name: str
    contact_phone: str
    contact_email: str
    eligibility_notes: str
    requires_consent: bool = True
    active: bool = True
    last_verified_at: str = field(default_factory=_iso_now)
    verified_by: str = "system_seed"
    created_at: str = field(default_factory=_iso_now)
    updated_at: str = field(default_factory=_iso_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "partner_id": self.partner_id,
            "name": self.name,
            "services": list(self.services),
            "service_area": self.service_area,
            "hours": self.hours,
            "contact_name": self.contact_name,
            "contact_phone": self.contact_phone,
            "contact_email": self.contact_email,
            "eligibility_notes": self.eligibility_notes,
            "requires_consent": self.requires_consent,
            "active": self.active,
            "last_verified_at": self.last_verified_at,
            "verified_by": self.verified_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class FollowUpEntry:
    follow_up_id: str
    recorded_at: str
    actor_id: str
    note: str
    next_due_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "follow_up_id": self.follow_up_id,
            "recorded_at": self.recorded_at,
            "actor_id": self.actor_id,
            "note": self.note,
            "next_due_at": self.next_due_at,
        }


@dataclass
class ReferralRecord:
    referral_id: str
    household_id: str
    partner_id: str
    service_requested: str
    status: ReferralStatus
    consent_required: bool
    consent_recorded: bool = False
    consent_recorded_by: str | None = None
    consent_recorded_at: str | None = None
    sent_at: str | None = None
    sent_by: str | None = None
    follow_up_due_at: str | None = None
    follow_ups: list[FollowUpEntry] = field(default_factory=list)
    outcome: str | None = None
    outcome_notes: str | None = None
    service_received_at: str | None = None
    notes: str = ""
    created_by: str = "staff"
    created_at: str = field(default_factory=_iso_now)
    updated_at: str = field(default_factory=_iso_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "referral_id": self.referral_id,
            "household_id": self.household_id,
            "partner_id": self.partner_id,
            "service_requested": self.service_requested,
            "status": self.status.value,
            "consent_required": self.consent_required,
            "consent_recorded": self.consent_recorded,
            "consent_recorded_by": self.consent_recorded_by,
            "consent_recorded_at": self.consent_recorded_at,
            "sent_at": self.sent_at,
            "sent_by": self.sent_by,
            "follow_up_due_at": self.follow_up_due_at,
            "follow_ups": [f.to_dict() for f in self.follow_ups],
            "outcome": self.outcome,
            "outcome_notes": self.outcome_notes,
            "service_received_at": self.service_received_at,
            "notes": self.notes,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ReferralAuditEvent:
    event_id: str
    timestamp: str
    actor_id: str
    entity_type: str
    entity_id: str
    action: str
    details: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "actor_id": self.actor_id,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "action": self.action,
            "details": dict(self.details),
        }


class ReferralStore:
    """In-memory store for partner directory, referrals, and audit history."""

    def __init__(self, seed: bool = True) -> None:
        self._partners: dict[str, PartnerRecord] = {}
        self._referrals: dict[str, ReferralRecord] = {}
        self._audit: list[ReferralAuditEvent] = []
        if seed:
            self._seed_fictional_partners()

    def _record_audit(
        self,
        actor_id: str,
        entity_type: str,
        entity_id: str,
        action: str,
        details: dict[str, Any] | None = None,
    ) -> ReferralAuditEvent:
        event = ReferralAuditEvent(
            event_id=f"aud-{uuid4().hex[:10]}",
            timestamp=_iso_now(),
            actor_id=actor_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            details=details or {},
        )
        self._audit.append(event)
        return event

    def _seed_fictional_partners(self) -> None:
        now = _utc_now()
        recent_ts = (now - timedelta(days=14)).isoformat()
        stale_ts = (now - timedelta(days=120)).isoformat()

        p1 = PartnerRecord(
            partner_id="ptr-pinecrest-housing",
            name="Pinecrest Mountain Housing Support",
            services=["housing_assistance", "utility_relief", "winter_shelter"],
            service_area="Big Bear Valley, Sugarloaf, Big Bear City",
            hours="Mon-Fri 09:00-16:30",
            contact_name="Elena Morales (Intake Coordinator)",
            contact_phone="909-555-0142",
            contact_email="intake@pinecrest-housing.example",
            eligibility_notes="Mountain residents facing rent or heating utility shutoff.",
            requires_consent=True,
            active=True,
            last_verified_at=recent_ts,
            verified_by="staff-coordinator-01",
            created_at=recent_ts,
            updated_at=recent_ts,
        )
        p2 = PartnerRecord(
            partner_id="ptr-summit-health",
            name="Summit Valley Community Clinic",
            services=["primary_care", "pediatric_nutrition", "dental_voucher"],
            service_area="Big Bear Lake, Fawnskin, Running Springs",
            hours="Tue-Sat 08:30-17:00",
            contact_name="Marcus Chen (Patient Navigator)",
            contact_phone="909-555-0188",
            contact_email="navigators@summit-clinic.example",
            eligibility_notes="Sliding-scale care; walk-in nutrition vouchers available.",
            requires_consent=True,
            active=True,
            last_verified_at=stale_ts,
            verified_by="staff-director-01",
            created_at=stale_ts,
            updated_at=stale_ts,
        )
        self._partners[p1.partner_id] = p1
        self._partners[p2.partner_id] = p2

    # --- Partner Directory ---

    def create_partner(
        self,
        *,
        name: str,
        services: list[str],
        service_area: str,
        hours: str,
        contact_name: str,
        contact_phone: str,
        contact_email: str,
        eligibility_notes: str,
        requires_consent: bool = True,
        actor_id: str = "staff",
        last_verified_at: str | None = None,
    ) -> PartnerRecord:
        if not name.strip():
            raise ValueError("Partner name is required.")
        if not services:
            raise ValueError("At least one service must be specified.")

        now_iso = _iso_now()
        partner = PartnerRecord(
            partner_id=f"ptr-{uuid4().hex[:8]}",
            name=name.strip(),
            services=[s.strip() for s in services if s.strip()],
            service_area=service_area.strip(),
            hours=hours.strip(),
            contact_name=contact_name.strip(),
            contact_phone=contact_phone.strip(),
            contact_email=contact_email.strip(),
            eligibility_notes=eligibility_notes.strip(),
            requires_consent=requires_consent,
            active=True,
            last_verified_at=last_verified_at or now_iso,
            verified_by=actor_id,
            created_at=now_iso,
            updated_at=now_iso,
        )
        self._partners[partner.partner_id] = partner
        self._record_audit(
            actor_id=actor_id,
            entity_type="partner",
            entity_id=partner.partner_id,
            action="partner_created",
            details={"name": partner.name, "services": partner.services},
        )
        return partner

    def get_partner(self, partner_id: str) -> PartnerRecord:
        partner = self._partners.get(partner_id)
        if not partner:
            raise KeyError(f"Partner not found: {partner_id}")
        return partner

    def list_partners(
        self,
        *,
        service: str | None = None,
        service_area: str | None = None,
        active_only: bool = True,
    ) -> list[PartnerRecord]:
        results: list[PartnerRecord] = []
        for p in self._partners.values():
            if active_only and not p.active:
                continue
            if service and service.lower() not in [s.lower() for s in p.services]:
                continue
            if service_area and service_area.lower() not in p.service_area.lower():
                continue
            results.append(p)
        return sorted(results, key=lambda x: x.name.lower())

    def verify_partner(
        self,
        partner_id: str,
        *,
        actor_id: str,
        notes: str = "",
        verified_at: str | None = None,
    ) -> PartnerRecord:
        partner = self.get_partner(partner_id)
        ts = verified_at or _iso_now()
        partner.last_verified_at = ts
        partner.verified_by = actor_id
        partner.updated_at = ts
        self._record_audit(
            actor_id=actor_id,
            entity_type="partner",
            entity_id=partner.partner_id,
            action="partner_verified",
            details={"verified_at": ts, "notes": notes},
        )
        return partner

    def list_stale_partners(
        self,
        *,
        stale_days: int = 90,
        as_of: datetime | None = None,
    ) -> list[dict[str, Any]]:
        if stale_days < 1:
            raise ValueError("stale_days must be >= 1.")
        ref_now = as_of or _utc_now()
        reminders: list[dict[str, Any]] = []
        for p in self._partners.values():
            if not p.active:
                continue
            last_dt = _parse_iso(p.last_verified_at)
            age_days = (ref_now - last_dt).days
            if age_days >= stale_days:
                reminders.append(
                    {
                        "partner_id": p.partner_id,
                        "name": p.name,
                        "last_verified_at": p.last_verified_at,
                        "days_since_verified": age_days,
                        "stale_threshold_days": stale_days,
                        "reminder_status": "verification_overdue",
                    }
                )
        return sorted(reminders, key=lambda r: r["days_since_verified"], reverse=True)

    # --- Referral Lifecycle ---

    def create_referral(
        self,
        *,
        household_id: str,
        partner_id: str,
        service_requested: str,
        actor_id: str = "staff",
        consent_recorded: bool = False,
        notes: str = "",
        follow_up_due_at: str | None = None,
    ) -> ReferralRecord:
        if not household_id.strip():
            raise ValueError("household_id is required.")
        if not service_requested.strip():
            raise ValueError("service_requested is required.")

        partner = self.get_partner(partner_id)
        now_iso = _iso_now()
        consent_required = partner.requires_consent

        if consent_required and not consent_recorded:
            initial_status = ReferralStatus.PENDING_CONSENT
        else:
            initial_status = ReferralStatus.DRAFT

        referral = ReferralRecord(
            referral_id=f"ref-{uuid4().hex[:8]}",
            household_id=household_id.strip(),
            partner_id=partner.partner_id,
            service_requested=service_requested.strip(),
            status=initial_status,
            consent_required=consent_required,
            consent_recorded=consent_recorded,
            consent_recorded_by=actor_id if consent_recorded else None,
            consent_recorded_at=now_iso if consent_recorded else None,
            follow_up_due_at=follow_up_due_at,
            notes=notes.strip(),
            created_by=actor_id,
            created_at=now_iso,
            updated_at=now_iso,
        )
        self._referrals[referral.referral_id] = referral
        self._record_audit(
            actor_id=actor_id,
            entity_type="referral",
            entity_id=referral.referral_id,
            action="referral_created",
            details={
                "household_id": referral.household_id,
                "partner_id": referral.partner_id,
                "status": referral.status.value,
                "consent_required": consent_required,
                "consent_recorded": consent_recorded,
            },
        )
        return referral

    def get_referral(self, referral_id: str) -> ReferralRecord:
        ref = self._referrals.get(referral_id)
        if not ref:
            raise KeyError(f"Referral not found: {referral_id}")
        return ref

    def list_referrals(
        self,
        *,
        status: ReferralStatus | None = None,
        partner_id: str | None = None,
        household_id: str | None = None,
    ) -> list[ReferralRecord]:
        results: list[ReferralRecord] = []
        for r in self._referrals.values():
            if status and r.status != status:
                continue
            if partner_id and r.partner_id != partner_id:
                continue
            if household_id and r.household_id != household_id:
                continue
            results.append(r)
        return sorted(results, key=lambda x: x.created_at, reverse=True)

    def record_consent(
        self,
        referral_id: str,
        *,
        actor_id: str,
        consent_granted: bool = True,
    ) -> ReferralRecord:
        ref = self.get_referral(referral_id)
        now_iso = _iso_now()
        ref.consent_recorded = consent_granted
        ref.consent_recorded_by = actor_id
        ref.consent_recorded_at = now_iso
        if consent_granted and ref.status == ReferralStatus.PENDING_CONSENT:
            ref.status = ReferralStatus.DRAFT
        elif not consent_granted and ref.status in {
            ReferralStatus.DRAFT,
            ReferralStatus.PENDING_CONSENT,
        }:
            ref.status = ReferralStatus.DECLINED
            ref.outcome = "consent_declined"
        ref.updated_at = now_iso
        self._record_audit(
            actor_id=actor_id,
            entity_type="referral",
            entity_id=ref.referral_id,
            action="referral_consent_recorded",
            details={"consent_granted": consent_granted, "status": ref.status.value},
        )
        return ref

    def send_referral(
        self,
        referral_id: str,
        *,
        actor_id: str,
        follow_up_due_at: str | None = None,
    ) -> ReferralRecord:
        ref = self.get_referral(referral_id)
        if ref.status in TERMINAL_OUTCOME_STATUSES:
            raise ValueError(f"Cannot send referral in terminal status '{ref.status.value}'.")
        if ref.consent_required and not ref.consent_recorded:
            raise ValueError("Household consent is required before sending this referral.")

        now_iso = _iso_now()
        ref.status = ReferralStatus.SENT
        ref.sent_at = now_iso
        ref.sent_by = actor_id
        if follow_up_due_at:
            ref.follow_up_due_at = follow_up_due_at
        ref.updated_at = now_iso
        self._record_audit(
            actor_id=actor_id,
            entity_type="referral",
            entity_id=ref.referral_id,
            action="referral_sent",
            details={"sent_at": now_iso, "follow_up_due_at": ref.follow_up_due_at},
        )
        return ref

    def record_follow_up(
        self,
        referral_id: str,
        *,
        actor_id: str,
        note: str,
        next_due_at: str | None = None,
    ) -> ReferralRecord:
        ref = self.get_referral(referral_id)
        if not note.strip():
            raise ValueError("Follow-up note is required.")
        if ref.status in TERMINAL_OUTCOME_STATUSES:
            raise ValueError(f"Cannot add follow-up to terminal referral '{ref.status.value}'.")

        now_iso = _iso_now()
        entry = FollowUpEntry(
            follow_up_id=f"fup-{uuid4().hex[:8]}",
            recorded_at=now_iso,
            actor_id=actor_id,
            note=note.strip(),
            next_due_at=next_due_at,
        )
        ref.follow_ups.append(entry)
        if next_due_at:
            ref.follow_up_due_at = next_due_at
        if ref.status == ReferralStatus.SENT:
            ref.status = ReferralStatus.FOLLOW_UP_SCHEDULED
        ref.updated_at = now_iso
        self._record_audit(
            actor_id=actor_id,
            entity_type="referral",
            entity_id=ref.referral_id,
            action="referral_follow_up_recorded",
            details={"follow_up_id": entry.follow_up_id, "next_due_at": next_due_at},
        )
        return ref

    def record_outcome(
        self,
        referral_id: str,
        *,
        actor_id: str,
        status: ReferralStatus,
        outcome: str,
        outcome_notes: str = "",
        service_received_at: str | None = None,
    ) -> ReferralRecord:
        ref = self.get_referral(referral_id)
        if status not in TERMINAL_OUTCOME_STATUSES:
            raise ValueError(
                f"Outcome status must be one of {[s.value for s in TERMINAL_OUTCOME_STATUSES]}."
            )
        if status == ReferralStatus.SERVICE_RECEIVED and not ref.sent_at:
            raise ValueError("Referral must be sent before confirming service received.")

        now_iso = _iso_now()
        ref.status = status
        ref.outcome = outcome.strip() or status.value
        ref.outcome_notes = outcome_notes.strip()
        if status == ReferralStatus.SERVICE_RECEIVED:
            ref.service_received_at = service_received_at or now_iso
        ref.updated_at = now_iso
        self._record_audit(
            actor_id=actor_id,
            entity_type="referral",
            entity_id=ref.referral_id,
            action="referral_outcome_recorded",
            details={
                "status": ref.status.value,
                "outcome": ref.outcome,
                "service_received_at": ref.service_received_at,
            },
        )
        return ref

    # --- Reporting & Audit ---

    def get_report(self, *, stale_days: int = 90) -> dict[str, Any]:
        counts_by_status = {s.value: 0 for s in ReferralStatus}
        now = _utc_now()
        overdue_follow_ups = 0

        for r in self._referrals.values():
            counts_by_status[r.status.value] += 1
            if (
                r.follow_up_due_at
                and r.status not in TERMINAL_OUTCOME_STATUSES
                and _parse_iso(r.follow_up_due_at) < now
            ):
                overdue_follow_ups += 1

        referrals_sent_count = sum(
            counts_by_status[s.value] for s in SENT_OR_BEYOND_STATUSES
        )
        service_received_count = counts_by_status[ReferralStatus.SERVICE_RECEIVED.value]
        unconfirmed_referrals_count = sum(
            counts_by_status[s.value] for s in UNCONFIRMED_SENT_STATUSES
        )
        stale_partners = self.list_stale_partners(stale_days=stale_days, as_of=now)

        return {
            "total_referrals": len(self._referrals),
            "referrals_sent_count": referrals_sent_count,
            "service_received_count": service_received_count,
            "unconfirmed_referrals_count": unconfirmed_referrals_count,
            "pending_consent_count": counts_by_status[ReferralStatus.PENDING_CONSENT.value],
            "overdue_follow_ups_count": overdue_follow_ups,
            "stale_partners_count": len(stale_partners),
            "counts_by_status": counts_by_status,
            "delivered_service_definition": (
                "Only referrals with confirmed status 'service_received' are counted as "
                "delivered service; sent, follow-up, and closed_unconfirmed referrals are excluded."
            ),
        }

    def list_audit_events(self, *, entity_id: str | None = None) -> list[ReferralAuditEvent]:
        if entity_id:
            return [e for e in self._audit if e.entity_id == entity_id]
        return list(self._audit)
