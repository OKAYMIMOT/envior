"""Service layer for PR QA-32 Referral and Partner Management."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Callable
from uuid import uuid4

from app.referral_models import (
    ALLOWED_SHARE_FIELDS,
    ActorRole,
    CommunicationChannel,
    CommunicationDirection,
    CommunicationEntry,
    CommunicationEntryCreate,
    ConsentControl,
    ConsentUpdate,
    FollowUpUpdate,
    OutcomeCreate,
    OutcomeRecord,
    PartnerCreate,
    PartnerDispatchResult,
    PartnerRecord,
    PartnerStatus,
    PartnerUpdate,
    ReferralAuditEntry,
    ReferralCategory,
    ReferralCloseRequest,
    ReferralCreate,
    ReferralRecord,
    ReferralStatus,
    ReferralStatusUpdate,
    StaffAssignmentUpdate,
    utc_now,
)


class ReferralError(Exception):
    """Base domain error for referral operations."""

    status_code: int = 400


class PermissionDeniedError(ReferralError):
    status_code: int = 403


class ConsentViolationError(ReferralError):
    status_code: int = 403


class NotFoundError(ReferralError):
    status_code: int = 404


class InvalidTransitionError(ReferralError):
    status_code: int = 409


class PartnerIntegrationError(Exception):
    """Raised by a partner transport when external delivery fails."""

    def __init__(self, message: str, status_code: int | None = None, retryable: bool = True):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


# Allowed referral status transitions
ALLOWED_TRANSITIONS: dict[ReferralStatus, set[ReferralStatus]] = {
    ReferralStatus.DRAFT: {
        ReferralStatus.PENDING_CONSENT,
        ReferralStatus.SUBMITTED,
        ReferralStatus.CANCELLED,
    },
    ReferralStatus.PENDING_CONSENT: {
        ReferralStatus.SUBMITTED,
        ReferralStatus.CANCELLED,
    },
    ReferralStatus.SUBMITTED: {
        ReferralStatus.ACCEPTED,
        ReferralStatus.DECLINED,
        ReferralStatus.FOLLOW_UP_SCHEDULED,
        ReferralStatus.CANCELLED,
    },
    ReferralStatus.ACCEPTED: {
        ReferralStatus.IN_PROGRESS,
        ReferralStatus.FOLLOW_UP_SCHEDULED,
        ReferralStatus.COMPLETED,
        ReferralStatus.DECLINED,
        ReferralStatus.CANCELLED,
    },
    ReferralStatus.IN_PROGRESS: {
        ReferralStatus.FOLLOW_UP_SCHEDULED,
        ReferralStatus.COMPLETED,
        ReferralStatus.DECLINED,
        ReferralStatus.CLOSED,
    },
    ReferralStatus.FOLLOW_UP_SCHEDULED: {
        ReferralStatus.IN_PROGRESS,
        ReferralStatus.COMPLETED,
        ReferralStatus.DECLINED,
        ReferralStatus.CLOSED,
    },
    ReferralStatus.COMPLETED: {
        ReferralStatus.CLOSED,
    },
    ReferralStatus.DECLINED: {
        ReferralStatus.CLOSED,
        ReferralStatus.SUBMITTED,
    },
    ReferralStatus.CANCELLED: {
        ReferralStatus.CLOSED,
    },
    ReferralStatus.CLOSED: set(),
}

# Role-based permissions
ROLE_PERMISSIONS: dict[ActorRole, set[str]] = {
    ActorRole.ADMIN: {
        "partner:read",
        "partner:write",
        "referral:read",
        "referral:create",
        "referral:update",
        "referral:assign",
        "referral:communicate",
        "referral:consent",
        "referral:outcome",
        "referral:close",
        "referral:dispatch",
    },
    ActorRole.CASE_MANAGER: {
        "partner:read",
        "partner:write",
        "referral:read",
        "referral:create",
        "referral:update",
        "referral:assign",
        "referral:communicate",
        "referral:consent",
        "referral:outcome",
        "referral:close",
        "referral:dispatch",
    },
    ActorRole.STAFF: {
        "partner:read",
        "referral:read",
        "referral:create",
        "referral:update",
        "referral:assign",
        "referral:communicate",
        "referral:consent",
        "referral:outcome",
        "referral:close",
        "referral:dispatch",
    },
    ActorRole.INTAKE_WORKER: {
        "partner:read",
        "referral:read",
        "referral:create",
        "referral:communicate",
        "referral:consent",
    },
    ActorRole.READONLY: {
        "partner:read",
        "referral:read",
    },
    ActorRole.VOLUNTEER: {
        "partner:read",
    },
}

PartnerTransportFn = Callable[[PartnerRecord, dict[str, Any]], int]


def default_partner_transport(partner: PartnerRecord, payload: dict[str, Any]) -> int:
    """Default simulated partner webhook transport for local/offline operation."""
    if not partner.integration_endpoint:
        raise PartnerIntegrationError(
            f"Partner '{partner.name}' does not have an integration_endpoint configured.",
            status_code=503,
            retryable=False,
        )
    if "fail-timeout" in partner.integration_endpoint:
        raise PartnerIntegrationError(
            "Partner integration request timed out after 10s",
            status_code=504,
            retryable=True,
        )
    if "fail-503" in partner.integration_endpoint:
        raise PartnerIntegrationError(
            "Partner endpoint returned HTTP 503 Service Unavailable",
            status_code=503,
            retryable=True,
        )
    return 202


class ReferralService:
    """In-memory service managing partners, referrals, consent, RBAC, and dispatch."""

    def __init__(self, transport: PartnerTransportFn | None = None) -> None:
        self._partners: dict[str, PartnerRecord] = {}
        self._referrals: dict[str, ReferralRecord] = {}
        self._transport: PartnerTransportFn = transport or default_partner_transport
        self._seed_default_partners()

    def set_transport(self, transport: PartnerTransportFn) -> None:
        self._transport = transport

    def reset(self, seed_partners: bool = True) -> None:
        self._partners.clear()
        self._referrals.clear()
        self._transport = default_partner_transport
        if seed_partners:
            self._seed_default_partners()

    def _seed_default_partners(self) -> None:
        now = utc_now()
        defaults = [
            PartnerRecord(
                id="prt-bear-valley-clinic",
                name="Bear Valley Community Health Clinic",
                categories=[ReferralCategory.MEDICAL, ReferralCategory.MENTAL_HEALTH],
                contact_name="Maria Alvarez",
                contact_email="referrals@bvchc.example.org",
                contact_phone="(909) 555-0142",
                address="41820 Garstin Dr, Big Bear Lake, CA 92315",
                service_area="Big Bear Valley",
                integration_endpoint="https://partners.bvchc.example.org/api/referrals",
                accepts_electronic_referrals=True,
                status=PartnerStatus.ACTIVE,
                notes="Accepts urgent medical and behavioral health referrals.",
                created_at=now,
                updated_at=now,
            ),
            PartnerRecord(
                id="prt-mountain-housing",
                name="Mountain Homeless Coalition & Housing Aid",
                categories=[
                    ReferralCategory.HOUSING,
                    ReferralCategory.EMERGENCY_SHELTER,
                    ReferralCategory.UTILITY_ASSISTANCE,
                ],
                contact_name="David Chen",
                contact_email="intake@mountainhousing.example.org",
                contact_phone="(909) 555-0188",
                address="40980 Big Bear Blvd, Big Bear Lake, CA 92315",
                service_area="Big Bear Valley & San Bernardino Mountains",
                integration_endpoint="https://partners.mountainhousing.example.org/webhooks/referral",
                accepts_electronic_referrals=True,
                status=PartnerStatus.ACTIVE,
                notes="Winter shelter vouchers and utility assistance.",
                created_at=now,
                updated_at=now,
            ),
        ]
        for p in defaults:
            self._partners[p.id] = p

    def _require_permission(self, actor_role: ActorRole, permission: str) -> None:
        allowed = ROLE_PERMISSIONS.get(actor_role, set())
        if permission not in allowed:
            raise PermissionDeniedError(
                f"Role '{actor_role.value}' is not authorized for '{permission}'."
            )

    def _validate_share_fields(self, fields: list[str]) -> list[str]:
        invalid = [f for f in fields if f not in ALLOWED_SHARE_FIELDS]
        if invalid:
            raise ReferralError(
                f"Unsupported data-sharing fields: {', '.join(invalid)}. "
                f"Allowed: {', '.join(sorted(ALLOWED_SHARE_FIELDS))}"
            )
        return list(dict.fromkeys(fields))

    def _append_audit(
        self,
        referral: ReferralRecord,
        actor_id: str,
        actor_role: ActorRole,
        action: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        referral.audit_log.append(
            ReferralAuditEntry(
                timestamp=utc_now(),
                actor_id=actor_id,
                actor_role=actor_role.value,
                action=action,
                details=details or {},
            )
        )

    # ------------------------------------------------------------------
    # Partner Management
    # ------------------------------------------------------------------
    def list_partners(
        self,
        actor_role: ActorRole,
        category: ReferralCategory | None = None,
        status: PartnerStatus | None = None,
    ) -> list[PartnerRecord]:
        self._require_permission(actor_role, "partner:read")
        items = list(self._partners.values())
        if category is not None:
            items = [p for p in items if category in p.categories]
        if status is not None:
            items = [p for p in items if p.status == status]
        return sorted(items, key=lambda p: p.name.lower())

    def get_partner(self, partner_id: str, actor_role: ActorRole) -> PartnerRecord:
        self._require_permission(actor_role, "partner:read")
        partner = self._partners.get(partner_id)
        if not partner:
            raise NotFoundError(f"Partner '{partner_id}' not found.")
        return partner

    def create_partner(
        self, payload: PartnerCreate, actor_id: str, actor_role: ActorRole
    ) -> PartnerRecord:
        self._require_permission(actor_role, "partner:write")
        now = utc_now()
        partner = PartnerRecord(
            id=f"prt-{uuid4().hex[:8]}",
            name=payload.name.strip(),
            categories=list(dict.fromkeys(payload.categories)),
            contact_name=payload.contact_name.strip(),
            contact_email=payload.contact_email.strip(),
            contact_phone=payload.contact_phone.strip(),
            address=payload.address.strip(),
            service_area=payload.service_area.strip(),
            integration_endpoint=payload.integration_endpoint,
            accepts_electronic_referrals=payload.accepts_electronic_referrals,
            status=PartnerStatus.ACTIVE,
            notes=payload.notes.strip(),
            created_at=now,
            updated_at=now,
        )
        self._partners[partner.id] = partner
        return partner

    def update_partner(
        self,
        partner_id: str,
        payload: PartnerUpdate,
        actor_id: str,
        actor_role: ActorRole,
    ) -> PartnerRecord:
        self._require_permission(actor_role, "partner:write")
        partner = self._partners.get(partner_id)
        if not partner:
            raise NotFoundError(f"Partner '{partner_id}' not found.")
        updates = payload.model_dump(exclude_unset=True)
        for field_name, value in updates.items():
            setattr(partner, field_name, value)
        partner.updated_at = utc_now()
        return partner

    # ------------------------------------------------------------------
    # Referral Lifecycle
    # ------------------------------------------------------------------
    def list_categories(self) -> list[str]:
        return [c.value for c in ReferralCategory]

    def create_referral(
        self, payload: ReferralCreate, actor_id: str, actor_role: ActorRole
    ) -> ReferralRecord:
        self._require_permission(actor_role, "referral:create")
        partner = self._partners.get(payload.partner_id)
        if not partner:
            raise NotFoundError(f"Partner '{payload.partner_id}' not found.")
        if partner.status != PartnerStatus.ACTIVE:
            raise ReferralError(
                f"Partner '{partner.name}' is '{partner.status.value}' and cannot accept new referrals."
            )
        if payload.category not in partner.categories:
            raise ReferralError(
                f"Partner '{partner.name}' does not support category '{payload.category.value}'."
            )

        consent = payload.consent.model_copy(deep=True)
        consent.allowed_share_fields = self._validate_share_fields(
            consent.allowed_share_fields
        )
        now = utc_now()
        if consent.consent_obtained and consent.consent_recorded_at is None:
            consent.consent_recorded_at = now

        initial_status = (
            ReferralStatus.SUBMITTED
            if (consent.consent_obtained and not consent.consent_revoked)
            else ReferralStatus.PENDING_CONSENT
        )

        referral = ReferralRecord(
            id=f"ref-{uuid4().hex[:8]}",
            household_id=payload.household_id.strip(),
            client_name=payload.client_name.strip(),
            contact_phone=payload.contact_phone.strip(),
            contact_email=payload.contact_email.strip(),
            household_size=payload.household_size,
            partner_id=partner.id,
            partner_name=partner.name,
            category=payload.category,
            urgency=payload.urgency,
            status=initial_status,
            summary_notes=payload.summary_notes.strip(),
            follow_up_date=payload.follow_up_date,
            assigned_staff_id=payload.assigned_staff_id,
            consent=consent,
            created_by=actor_id,
            created_at=now,
            updated_at=now,
        )
        self._append_audit(
            referral,
            actor_id,
            actor_role,
            "referral_created",
            {
                "partner_id": partner.id,
                "category": payload.category.value,
                "initial_status": initial_status.value,
                "consent_obtained": consent.consent_obtained,
            },
        )
        self._referrals[referral.id] = referral
        return referral

    def list_referrals(
        self,
        actor_role: ActorRole,
        status: ReferralStatus | None = None,
        category: ReferralCategory | None = None,
        partner_id: str | None = None,
        assigned_staff_id: str | None = None,
        overdue_follow_up: bool = False,
    ) -> list[ReferralRecord]:
        self._require_permission(actor_role, "referral:read")
        items = list(self._referrals.values())
        if status is not None:
            items = [r for r in items if r.status == status]
        if category is not None:
            items = [r for r in items if r.category == category]
        if partner_id is not None:
            items = [r for r in items if r.partner_id == partner_id]
        if assigned_staff_id is not None:
            items = [r for r in items if r.assigned_staff_id == assigned_staff_id]
        if overdue_follow_up:
            today = date.today()
            items = [
                r
                for r in items
                if r.follow_up_date is not None
                and r.follow_up_date < today
                and r.status not in {ReferralStatus.CLOSED, ReferralStatus.CANCELLED}
            ]
        return sorted(items, key=lambda r: r.created_at, reverse=True)

    def get_referral(self, referral_id: str, actor_role: ActorRole) -> ReferralRecord:
        self._require_permission(actor_role, "referral:read")
        referral = self._referrals.get(referral_id)
        if not referral:
            raise NotFoundError(f"Referral '{referral_id}' not found.")
        return referral

    def _get_mutable_referral(self, referral_id: str) -> ReferralRecord:
        referral = self._referrals.get(referral_id)
        if not referral:
            raise NotFoundError(f"Referral '{referral_id}' not found.")
        if referral.status == ReferralStatus.CLOSED:
            raise InvalidTransitionError(
                f"Referral '{referral_id}' is closed and cannot be modified."
            )
        return referral

    def update_status(
        self,
        referral_id: str,
        payload: ReferralStatusUpdate,
        actor_id: str,
        actor_role: ActorRole,
    ) -> ReferralRecord:
        self._require_permission(actor_role, "referral:update")
        referral = self._get_mutable_referral(referral_id)
        allowed_next = ALLOWED_TRANSITIONS.get(referral.status, set())
        if payload.status not in allowed_next:
            raise InvalidTransitionError(
                f"Cannot transition referral from '{referral.status.value}' to '{payload.status.value}'."
            )
        if payload.status == ReferralStatus.SUBMITTED and not self._has_valid_consent(
            referral
        ):
            raise ConsentViolationError(
                "Client consent must be obtained and active before submitting a referral."
            )
        prev = referral.status
        referral.status = payload.status
        referral.updated_at = utc_now()
        self._append_audit(
            referral,
            actor_id,
            actor_role,
            "status_updated",
            {"from": prev.value, "to": payload.status.value, "note": payload.note},
        )
        return referral

    def update_follow_up(
        self,
        referral_id: str,
        payload: FollowUpUpdate,
        actor_id: str,
        actor_role: ActorRole,
    ) -> ReferralRecord:
        self._require_permission(actor_role, "referral:update")
        referral = self._get_mutable_referral(referral_id)
        referral.follow_up_date = payload.follow_up_date
        if referral.status in {ReferralStatus.SUBMITTED, ReferralStatus.ACCEPTED, ReferralStatus.IN_PROGRESS}:
            referral.status = ReferralStatus.FOLLOW_UP_SCHEDULED
        referral.updated_at = utc_now()
        self._append_audit(
            referral,
            actor_id,
            actor_role,
            "follow_up_scheduled",
            {"follow_up_date": payload.follow_up_date.isoformat(), "note": payload.note},
        )
        return referral

    def assign_staff(
        self,
        referral_id: str,
        payload: StaffAssignmentUpdate,
        actor_id: str,
        actor_role: ActorRole,
    ) -> ReferralRecord:
        self._require_permission(actor_role, "referral:assign")
        referral = self._get_mutable_referral(referral_id)
        prev_staff = referral.assigned_staff_id
        referral.assigned_staff_id = payload.assigned_staff_id.strip()
        referral.updated_at = utc_now()
        self._append_audit(
            referral,
            actor_id,
            actor_role,
            "staff_assigned",
            {
                "previous_staff_id": prev_staff,
                "assigned_staff_id": referral.assigned_staff_id,
                "note": payload.note,
            },
        )
        return referral

    def update_consent(
        self,
        referral_id: str,
        payload: ConsentUpdate,
        actor_id: str,
        actor_role: ActorRole,
    ) -> ReferralRecord:
        self._require_permission(actor_role, "referral:consent")
        referral = self._get_mutable_referral(referral_id)
        now = utc_now()
        if payload.revoke:
            referral.consent.consent_revoked = True
            referral.consent.revoked_at = now
            referral.consent.external_sharing_permitted = False
        else:
            referral.consent.consent_obtained = payload.consent_obtained
            if payload.consented_by is not None:
                referral.consent.consented_by = payload.consented_by
            if payload.consent_obtained:
                referral.consent.consent_revoked = False
                referral.consent.revoked_at = None
                referral.consent.consent_recorded_at = now
            if payload.allowed_share_fields is not None:
                referral.consent.allowed_share_fields = self._validate_share_fields(
                    payload.allowed_share_fields
                )
            if payload.external_sharing_permitted is not None:
                referral.consent.external_sharing_permitted = (
                    payload.external_sharing_permitted
                )
        referral.updated_at = now
        self._append_audit(
            referral,
            actor_id,
            actor_role,
            "consent_updated",
            {
                "consent_obtained": referral.consent.consent_obtained,
                "consent_revoked": referral.consent.consent_revoked,
                "external_sharing_permitted": referral.consent.external_sharing_permitted,
                "allowed_share_fields": referral.consent.allowed_share_fields,
            },
        )
        return referral

    def add_communication(
        self,
        referral_id: str,
        payload: CommunicationEntryCreate,
        actor_id: str,
        actor_role: ActorRole,
    ) -> ReferralRecord:
        self._require_permission(actor_role, "referral:communicate")
        referral = self._get_mutable_referral(referral_id)
        if payload.contains_external_disclosure and not self._can_share_externally(
            referral
        ):
            raise ConsentViolationError(
                "External disclosure blocked: active client consent and external sharing permission are required."
            )
        entry = CommunicationEntry(
            id=f"comm-{uuid4().hex[:8]}",
            timestamp=utc_now(),
            actor_id=actor_id,
            actor_role=actor_role.value,
            direction=payload.direction,
            channel=payload.channel,
            summary=payload.summary.strip(),
            partner_contact=payload.partner_contact,
            contains_external_disclosure=payload.contains_external_disclosure,
            delivery_status="logged",
        )
        referral.communications.append(entry)
        referral.updated_at = utc_now()
        self._append_audit(
            referral,
            actor_id,
            actor_role,
            "communication_logged",
            {
                "comm_id": entry.id,
                "direction": entry.direction.value,
                "channel": entry.channel.value,
                "contains_external_disclosure": entry.contains_external_disclosure,
            },
        )
        return referral

    def record_outcome(
        self,
        referral_id: str,
        payload: OutcomeCreate,
        actor_id: str,
        actor_role: ActorRole,
    ) -> ReferralRecord:
        self._require_permission(actor_role, "referral:outcome")
        referral = self._get_mutable_referral(referral_id)
        now = utc_now()
        referral.outcome = OutcomeRecord(
            status=payload.status,
            summary=payload.summary.strip(),
            services_received=[s.strip() for s in payload.services_received if s.strip()],
            recorded_by=actor_id,
            recorded_at=now,
        )
        if referral.status not in {ReferralStatus.COMPLETED, ReferralStatus.DECLINED, ReferralStatus.CANCELLED}:
            referral.status = ReferralStatus.COMPLETED
        referral.updated_at = now
        self._append_audit(
            referral,
            actor_id,
            actor_role,
            "outcome_recorded",
            {"outcome_status": payload.status.value},
        )
        return referral

    def close_referral(
        self,
        referral_id: str,
        payload: ReferralCloseRequest,
        actor_id: str,
        actor_role: ActorRole,
    ) -> ReferralRecord:
        self._require_permission(actor_role, "referral:close")
        referral = self._get_mutable_referral(referral_id)
        now = utc_now()
        if payload.outcome is not None:
            referral.outcome = OutcomeRecord(
                status=payload.outcome.status,
                summary=payload.outcome.summary.strip(),
                services_received=[
                    s.strip() for s in payload.outcome.services_received if s.strip()
                ],
                recorded_by=actor_id,
                recorded_at=now,
            )
        if referral.outcome is None:
            raise ReferralError(
                "An outcome must be recorded before or during referral closure."
            )
        referral.status = ReferralStatus.CLOSED
        referral.closed_at = now
        referral.closure_reason = payload.closure_reason.strip()
        referral.updated_at = now
        self._append_audit(
            referral,
            actor_id,
            actor_role,
            "referral_closed",
            {
                "closure_reason": referral.closure_reason,
                "outcome_status": referral.outcome.status.value,
            },
        )
        return referral

    # ------------------------------------------------------------------
    # Consent-Controlled External Partner Dispatch
    # ------------------------------------------------------------------
    def _has_valid_consent(self, referral: ReferralRecord) -> bool:
        return referral.consent.consent_obtained and not referral.consent.consent_revoked

    def _can_share_externally(self, referral: ReferralRecord) -> bool:
        return (
            self._has_valid_consent(referral)
            and referral.consent.external_sharing_permitted
        )

    def build_minimized_partner_payload(self, referral: ReferralRecord) -> dict[str, Any]:
        """Build external payload containing ONLY consented fields."""
        if not self._can_share_externally(referral):
            raise ConsentViolationError(
                "Cannot build external partner payload without active consent and external sharing permission."
            )
        full_map: dict[str, Any] = {
            "household_id": referral.household_id,
            "client_name": referral.client_name,
            "contact_phone": referral.contact_phone,
            "contact_email": referral.contact_email,
            "household_size": referral.household_size,
            "category": referral.category.value,
            "urgency": referral.urgency.value,
            "summary_notes": referral.summary_notes,
        }
        payload: dict[str, Any] = {
            "referral_id": referral.id,
            "partner_id": referral.partner_id,
        }
        for field_name in referral.consent.allowed_share_fields:
            if field_name in ALLOWED_SHARE_FIELDS:
                payload[field_name] = full_map[field_name]
        return payload

    def dispatch_to_partner(
        self, referral_id: str, actor_id: str, actor_role: ActorRole
    ) -> PartnerDispatchResult:
        self._require_permission(actor_role, "referral:dispatch")
        referral = self._get_mutable_referral(referral_id)
        partner = self._partners.get(referral.partner_id)
        if not partner:
            raise NotFoundError(f"Partner '{referral.partner_id}' not found.")

        # Enforce consent & data-sharing controls BEFORE any external call
        shared_payload = self.build_minimized_partner_payload(referral)

        now = utc_now()
        referral.dispatch_attempts += 1

        try:
            status_code = self._transport(partner, shared_payload)
            referral.last_dispatch_error = None
            if referral.status in {ReferralStatus.DRAFT, ReferralStatus.PENDING_CONSENT}:
                referral.status = ReferralStatus.SUBMITTED
            referral.communications.append(
                CommunicationEntry(
                    id=f"comm-{uuid4().hex[:8]}",
                    timestamp=now,
                    actor_id=actor_id,
                    actor_role=actor_role.value,
                    direction=CommunicationDirection.OUTBOUND,
                    channel=CommunicationChannel.WEBHOOK,
                    summary=f"Dispatched minimized referral payload to {partner.name} (HTTP {status_code}).",
                    partner_contact=partner.contact_email,
                    contains_external_disclosure=True,
                    delivery_status="delivered",
                )
            )
            referral.updated_at = now
            self._append_audit(
                referral,
                actor_id,
                actor_role,
                "partner_dispatch_succeeded",
                {
                    "partner_id": partner.id,
                    "status_code": status_code,
                    "shared_fields": sorted(shared_payload.keys()),
                },
            )
            return PartnerDispatchResult(
                referral_id=referral.id,
                partner_id=partner.id,
                dispatched=True,
                status_code=status_code,
                shared_payload=shared_payload,
                attempted_at=now,
                retry_recommended=False,
            )
        except PartnerIntegrationError as exc:
            referral.last_dispatch_error = str(exc)
            referral.communications.append(
                CommunicationEntry(
                    id=f"comm-{uuid4().hex[:8]}",
                    timestamp=now,
                    actor_id=actor_id,
                    actor_role=actor_role.value,
                    direction=CommunicationDirection.OUTBOUND,
                    channel=CommunicationChannel.WEBHOOK,
                    summary=f"Partner dispatch failed: {exc}",
                    partner_contact=partner.contact_email,
                    contains_external_disclosure=False,
                    delivery_status="failed",
                )
            )
            referral.updated_at = now
            self._append_audit(
                referral,
                actor_id,
                actor_role,
                "partner_dispatch_failed",
                {
                    "partner_id": partner.id,
                    "status_code": exc.status_code,
                    "error": str(exc),
                    "retryable": exc.retryable,
                },
            )
            return PartnerDispatchResult(
                referral_id=referral.id,
                partner_id=partner.id,
                dispatched=False,
                status_code=exc.status_code,
                error=str(exc),
                shared_payload={},
                attempted_at=now,
                retry_recommended=exc.retryable,
            )


referral_service = ReferralService()
