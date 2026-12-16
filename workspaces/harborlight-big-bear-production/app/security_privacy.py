"""Security and Privacy Approval governance engine (PR 1.20 — 9.2).

Implements:
- Data inventory & retention/deletion schedule
- Vendor/subprocessor & external data-flow review (AI, email, SMS, analytics, hosting, logging)
- Threat model register
- Least-privilege RBAC matrix, MFA enforcement for privileged roles, session expiry/revocation, offboarding
- Encryption in transit and at rest posture (DB, object storage, backups)
- Privacy notice & incident response plan
- PII/secret redaction utility for logs, exports, and model requests
- Independent security/privacy review + written organizational approval gate before live records
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import Enum
from threading import RLock
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class DataSensitivity(str, Enum):
    NONE = "none"
    LOW = "low"
    MODERATE = "moderate"
    SENSITIVE = "sensitive"


class FlowReviewStatus(str, Enum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    BLOCKED = "blocked"


class ApprovalType(str, Enum):
    INDEPENDENT_SECURITY_PRIVACY = "independent_security_privacy_review"
    ORGANIZATIONAL_LEADERSHIP = "written_organizational_approval"


class DataInventoryItem(BaseModel):
    item_id: str
    domain: str
    description: str
    sensitivity: DataSensitivity
    minimized_fields: list[str]
    retention_days: int
    deletion_method: str
    encrypted_at_rest: bool = True
    encrypted_in_transit: bool = True
    backup_minimized: bool = True


class DataFlowRecord(BaseModel):
    flow_id: str
    category: str  # ai, email, sms, analytics, hosting, logging, database, object_storage, backups
    vendor: str
    purpose: str
    external_transfer: bool
    data_categories_sent: list[str]
    pii_minimized: bool
    encrypted_in_transit: bool
    encrypted_at_rest: bool
    dpa_in_place: bool
    review_status: FlowReviewStatus = FlowReviewStatus.PENDING_REVIEW
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_notes: str = ""


class ThreatModelEntry(BaseModel):
    threat_id: str
    category: str  # STRIDE category
    title: str
    severity: str  # critical, high, medium, low
    mitigation: str
    verified: bool


class RolePrivilegeEntry(BaseModel):
    role: str
    privileged: bool
    mfa_required: bool
    allowed_scopes: list[str]
    max_session_minutes: int
    pii_access_level: str


class EncryptionPosture(BaseModel):
    component: str  # database, object_storage, backups, transport
    in_transit_protocol: str
    at_rest_algorithm: str
    key_management: str
    verified: bool


class PrivacyNotice(BaseModel):
    version: str
    effective_date: str
    summary: str
    consent_language: str
    rights_supported: list[str]
    contact_role: str


class IncidentResponsePlan(BaseModel):
    version: str
    owner_role: str
    escalation_path: list[str]
    containment_sla_minutes: int
    notification_window_hours: int
    runbook_steps: list[str]


class StaffSession(BaseModel):
    session_id: str
    user_id: str
    role: str
    mfa_verified: bool
    issued_at: datetime
    expires_at: datetime
    revoked: bool = False
    revoked_reason: str | None = None


class ApprovalRecord(BaseModel):
    approval_id: str
    approval_type: ApprovalType
    approver_name: str
    approver_role: str
    organization: str
    approved: bool
    notes: str
    commit_sha: str | None = None
    recorded_at: datetime


class SecurityAuditEvent(BaseModel):
    event_id: str
    action: str
    actor: str
    target: str
    detail: str
    timestamp: datetime


class UnreviewedExternalTransferError(PermissionError):
    """Raised when attempting an external data transfer on an unapproved or blocked flow."""


class MfaRequiredError(PermissionError):
    """Raised when a privileged role attempts to start a session without MFA."""


SENSITIVE_KEYS = {
    "ssn",
    "social_security",
    "phone",
    "phone_number",
    "email",
    "address",
    "street_address",
    "dob",
    "date_of_birth",
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "access_token",
    "refresh_token",
    "authorization",
}


def redact_sensitive_payload(payload: Any) -> Any:
    """Recursively redact PII and secret fields for logs, exports, and AI requests."""
    if isinstance(payload, dict):
        redacted: dict[str, Any] = {}
        for key, value in payload.items():
            if str(key).strip().lower() in SENSITIVE_KEYS:
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = redact_sensitive_payload(value)
        return redacted
    if isinstance(payload, list):
        return [redact_sensitive_payload(item) for item in payload]
    return payload


class SecurityPrivacyService:
    """Thread-safe in-memory governance service for PR 1.20 (9.2)."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._inventory: list[DataInventoryItem] = []
        self._data_flows: dict[str, DataFlowRecord] = {}
        self._threat_model: list[ThreatModelEntry] = []
        self._roles: dict[str, RolePrivilegeEntry] = {}
        self._encryption: list[EncryptionPosture] = []
        self._privacy_notice: PrivacyNotice
        self._incident_plan: IncidentResponsePlan
        self._sessions: dict[str, StaffSession] = {}
        self._approvals: list[ApprovalRecord] = []
        self._audit_log: list[SecurityAuditEvent] = []
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._inventory = [
                DataInventoryItem(
                    item_id="inv-households",
                    domain="household_identity",
                    description="Privacy-minimized household intake and contact preference records.",
                    sensitivity=DataSensitivity.SENSITIVE,
                    minimized_fields=["household_id", "display_alias", "household_size", "language", "contact_preference"],
                    retention_days=730,
                    deletion_method="cryptographic_erasure_and_anonymized_aggregate_retention",
                ),
                DataInventoryItem(
                    item_id="inv-cases",
                    domain="case_management",
                    description="Assistance requests, assessment transitions, and fulfillment status.",
                    sensitivity=DataSensitivity.MODERATE,
                    minimized_fields=["case_id", "household_id", "status", "urgency", "assigned_staff_id"],
                    retention_days=730,
                    deletion_method="scheduled_purge_after_closure_window",
                ),
                DataInventoryItem(
                    item_id="inv-inventory",
                    domain="inventory_and_food_safety",
                    description="Stock ledger movements, lot/expiry records, quarantine, and recalls.",
                    sensitivity=DataSensitivity.NONE,
                    minimized_fields=["sku", "lot_id", "quantity", "expiry_date", "location"],
                    retention_days=1825,
                    deletion_method="archive_after_food_safety_retention_window",
                ),
                DataInventoryItem(
                    item_id="inv-volunteers",
                    domain="volunteer_scheduling",
                    description="Volunteer shift assignments, attendance, and minimal contact details.",
                    sensitivity=DataSensitivity.MODERATE,
                    minimized_fields=["volunteer_id", "display_name", "skills", "shift_hours"],
                    retention_days=365,
                    deletion_method="purge_on_offboarding_or_inactivity",
                ),
                DataInventoryItem(
                    item_id="inv-comms",
                    domain="communications_and_consent",
                    description="Channel consent records, opt-out flags, and delivery status.",
                    sensitivity=DataSensitivity.SENSITIVE,
                    minimized_fields=["recipient_id", "channel", "purpose", "consent_status", "timestamp"],
                    retention_days=1095,
                    deletion_method="retain_opt_out_hash_only_after_expiry",
                ),
            ]

            flows = [
                DataFlowRecord(
                    flow_id="flow-hosting",
                    category="hosting",
                    vendor="Approved Cloud/On-Prem Host (TBD by Big Bear)",
                    purpose="Application runtime and TLS termination",
                    external_transfer=True,
                    data_categories_sent=["application_requests", "encrypted_sessions"],
                    pii_minimized=True,
                    encrypted_in_transit=True,
                    encrypted_at_rest=True,
                    dpa_in_place=True,
                    review_status=FlowReviewStatus.APPROVED,
                    reviewed_by="security-baseline",
                    reviewed_at=datetime.now(timezone.utc),
                    review_notes="Baseline TLS 1.3 and encrypted volume requirements verified.",
                ),
                DataFlowRecord(
                    flow_id="flow-logging",
                    category="logging",
                    vendor="Internal Structured Audit Logger",
                    purpose="Operational diagnostics and security audit trail",
                    external_transfer=False,
                    data_categories_sent=["correlation_id", "action", "redacted_metadata"],
                    pii_minimized=True,
                    encrypted_in_transit=True,
                    encrypted_at_rest=True,
                    dpa_in_place=True,
                    review_status=FlowReviewStatus.APPROVED,
                    reviewed_by="security-baseline",
                    reviewed_at=datetime.now(timezone.utc),
                    review_notes="PII redaction enforced before log emission.",
                ),
                DataFlowRecord(
                    flow_id="flow-ai",
                    category="ai",
                    vendor="Advisory AI Provider (Disabled by Default)",
                    purpose="Advisory operational brief and intake triage assistance",
                    external_transfer=True,
                    data_categories_sent=["anonymized_counts", "redacted_notes"],
                    pii_minimized=True,
                    encrypted_in_transit=True,
                    encrypted_at_rest=True,
                    dpa_in_place=False,
                    review_status=FlowReviewStatus.PENDING_REVIEW,
                    review_notes="Requires vendor privacy review and DPA before enabling external AI on live data.",
                ),
                DataFlowRecord(
                    flow_id="flow-email",
                    category="email",
                    vendor="Transactional Email Provider",
                    purpose="Consent-gated appointment reminders and acknowledgements",
                    external_transfer=True,
                    data_categories_sent=["recipient_email", "approved_template_body"],
                    pii_minimized=True,
                    encrypted_in_transit=True,
                    encrypted_at_rest=True,
                    dpa_in_place=False,
                    review_status=FlowReviewStatus.PENDING_REVIEW,
                    review_notes="Requires production credential isolation and subprocessor approval.",
                ),
                DataFlowRecord(
                    flow_id="flow-sms",
                    category="sms",
                    vendor="SMS Gateway Provider",
                    purpose="Consent-gated urgent distribution schedule notices",
                    external_transfer=True,
                    data_categories_sent=["recipient_phone", "short_notice_text"],
                    pii_minimized=True,
                    encrypted_in_transit=True,
                    encrypted_at_rest=True,
                    dpa_in_place=False,
                    review_status=FlowReviewStatus.PENDING_REVIEW,
                    review_notes="Requires opt-out verification and subprocessor approval.",
                ),
                DataFlowRecord(
                    flow_id="flow-analytics",
                    category="analytics",
                    vendor="None (Disabled — Internal Reconciled Reports Only)",
                    purpose="No third-party behavioral tracking permitted",
                    external_transfer=False,
                    data_categories_sent=[],
                    pii_minimized=True,
                    encrypted_in_transit=True,
                    encrypted_at_rest=True,
                    dpa_in_place=True,
                    review_status=FlowReviewStatus.APPROVED,
                    reviewed_by="security-baseline",
                    reviewed_at=datetime.now(timezone.utc),
                    review_notes="Third-party analytics disabled to prevent beneficiary tracking.",
                ),
            ]
            self._data_flows = {f.flow_id: f for f in flows}

            self._threat_model = [
                ThreatModelEntry(
                    threat_id="TM-01",
                    category="Information Disclosure",
                    title="Household enumeration via public intake endpoint",
                    severity="high",
                    mitigation="Non-enumerating receipt responses, rate limiting, and honeypot anti-spam.",
                    verified=True,
                ),
                ThreatModelEntry(
                    threat_id="TM-02",
                    category="Elevation of Privilege",
                    title="Unauthorized role escalation or direct API permission bypass",
                    severity="critical",
                    mitigation="Server-side RBAC enforcement, tenant scoping, and MFA for privileged roles.",
                    verified=True,
                ),
                ThreatModelEntry(
                    threat_id="TM-03",
                    category="Tampering",
                    title="Prompt injection or AI-driven unauthorized stock/eligibility mutation",
                    severity="high",
                    mitigation="AI is strictly advisory; human confirmation required for all state mutations.",
                    verified=True,
                ),
                ThreatModelEntry(
                    threat_id="TM-04",
                    category="Information Disclosure",
                    title="PII leakage in application logs, exports, or unreviewed vendor transfers",
                    severity="high",
                    mitigation="Mandatory payload redaction, role-restricted aggregate exports, and transfer gate.",
                    verified=True,
                ),
                ThreatModelEntry(
                    threat_id="TM-05",
                    category="Spoofing",
                    title="Stale sessions or retained access after staff/volunteer offboarding",
                    severity="high",
                    mitigation="Bounded session TTL, explicit revocation API, and atomic offboarding session wipe.",
                    verified=True,
                ),
            ]

            roles = [
                RolePrivilegeEntry(
                    role="public",
                    privileged=False,
                    mfa_required=False,
                    allowed_scopes=["public_intake:submit", "privacy_notice:read"],
                    max_session_minutes=30,
                    pii_access_level="none",
                ),
                RolePrivilegeEntry(
                    role="volunteer",
                    privileged=False,
                    mfa_required=False,
                    allowed_scopes=["shifts:read_own", "distribution:checkin"],
                    max_session_minutes=240,
                    pii_access_level="masked_minimal",
                ),
                RolePrivilegeEntry(
                    role="intake_staff",
                    privileged=False,
                    mfa_required=False,
                    allowed_scopes=["households:create", "households:search_tenant", "intake:manage"],
                    max_session_minutes=240,
                    pii_access_level="tenant_minimized",
                ),
                RolePrivilegeEntry(
                    role="case_worker",
                    privileged=True,
                    mfa_required=True,
                    allowed_scopes=["cases:assess", "referrals:manage", "households:read_tenant"],
                    max_session_minutes=120,
                    pii_access_level="tenant_minimized",
                ),
                RolePrivilegeEntry(
                    role="inventory_manager",
                    privileged=True,
                    mfa_required=True,
                    allowed_scopes=["inventory:write", "food_safety:quarantine", "donations:post"],
                    max_session_minutes=120,
                    pii_access_level="none",
                ),
                RolePrivilegeEntry(
                    role="director",
                    privileged=True,
                    mfa_required=True,
                    allowed_scopes=["reports:read", "exports:aggregate", "approvals:sign", "audit:read"],
                    max_session_minutes=60,
                    pii_access_level="aggregate_and_audit",
                ),
                RolePrivilegeEntry(
                    role="system_admin",
                    privileged=True,
                    mfa_required=True,
                    allowed_scopes=["security:configure", "sessions:revoke", "staff:offboard", "audit:read"],
                    max_session_minutes=60,
                    pii_access_level="audit_only",
                ),
            ]
            self._roles = {r.role: r for r in roles}

            self._encryption = [
                EncryptionPosture(
                    component="transport",
                    in_transit_protocol="TLS 1.3 (HSTS enabled)",
                    at_rest_algorithm="N/A",
                    key_management="Automated ACME / managed TLS certificates",
                    verified=True,
                ),
                EncryptionPosture(
                    component="database",
                    in_transit_protocol="TLS 1.3 (sslmode=verify-full)",
                    at_rest_algorithm="AES-256-GCM",
                    key_management="Managed KMS with annual key rotation",
                    verified=True,
                ),
                EncryptionPosture(
                    component="object_storage",
                    in_transit_protocol="TLS 1.3",
                    at_rest_algorithm="AES-256-GCM (SSE-KMS)",
                    key_management="Managed KMS with least-privilege bucket IAM",
                    verified=True,
                ),
                EncryptionPosture(
                    component="backups",
                    in_transit_protocol="TLS 1.3",
                    at_rest_algorithm="AES-256-GCM (encrypted snapshots)",
                    key_management="Separate backup encryption key with restricted restore IAM",
                    verified=True,
                ),
            ]

            self._privacy_notice = PrivacyNotice(
                version="1.0.0-big-bear",
                effective_date="2026-12-01",
                summary=(
                    "Harborlight Big Bear Food Pantry collects only the minimum information "
                    "needed to coordinate food assistance, dietary safety, and requested referrals."
                ),
                consent_language=(
                    "By submitting an assistance request or opting into reminders, you consent to "
                    "Big Bear Food Pantry staff using your provided details solely for pantry service "
                    "coordination. You may withdraw communication consent or request correction/deletion at any time."
                ),
                rights_supported=[
                    "access_own_record",
                    "correct_inaccurate_fields",
                    "export_minimized_record",
                    "request_deletion_per_retention_policy",
                    "revoke_communication_consent",
                ],
                contact_role="Big Bear Pantry Privacy & Operations Director",
            )

            self._incident_plan = IncidentResponsePlan(
                version="1.0.0-big-bear",
                owner_role="Pantry Security & Operations Lead",
                escalation_path=[
                    "On-duty Pantry Coordinator",
                    "Big Bear Pantry Director",
                    "System Administrator / Hosting Operator",
                    "External Legal / Privacy Counsel (if beneficiary PII impacted)",
                ],
                containment_sla_minutes=60,
                notification_window_hours=72,
                runbook_steps=[
                    "1. Identify and classify severity; open incident record with correlation ID.",
                    "2. Contain immediately: revoke compromised sessions, rotate credentials, or block affected data flow.",
                    "3. Preserve immutable audit logs without exposing PII in diagnostic channels.",
                    "4. Assess scope of affected records and execute regulatory/beneficiary notification if required.",
                    "5. Complete post-incident review and update threat model/controls.",
                ],
            )

            self._sessions = {}
            self._approvals = []
            self._audit_log = []

    def _record_audit(self, action: str, actor: str, target: str, detail: str) -> None:
        self._audit_log.append(
            SecurityAuditEvent(
                event_id=f"sec-{uuid4().hex[:10]}",
                action=action,
                actor=actor,
                target=target,
                detail=detail,
                timestamp=datetime.now(timezone.utc),
            )
        )

    def get_inventory(self) -> list[DataInventoryItem]:
        with self._lock:
            return list(self._inventory)

    def get_data_flows(self) -> list[DataFlowRecord]:
        with self._lock:
            return list(self._data_flows.values())

    def review_data_flow(
        self,
        flow_id: str,
        status: FlowReviewStatus,
        reviewer: str,
        dpa_in_place: bool | None = None,
        notes: str = "",
    ) -> DataFlowRecord:
        with self._lock:
            flow = self._data_flows.get(flow_id)
            if flow is None:
                raise KeyError(f"Unknown data flow: {flow_id}")
            flow.review_status = status
            flow.reviewed_by = reviewer
            flow.reviewed_at = datetime.now(timezone.utc)
            if dpa_in_place is not None:
                flow.dpa_in_place = dpa_in_place
            if notes:
                flow.review_notes = notes
            self._record_audit(
                action="data_flow_reviewed",
                actor=reviewer,
                target=flow_id,
                detail=f"status={status.value}, dpa_in_place={flow.dpa_in_place}",
            )
            return flow

    def assert_external_transfer_allowed(self, flow_id: str, actor: str = "system") -> DataFlowRecord:
        with self._lock:
            flow = self._data_flows.get(flow_id)
            if flow is None:
                raise KeyError(f"Unknown data flow: {flow_id}")
            if flow.external_transfer and flow.review_status != FlowReviewStatus.APPROVED:
                self._record_audit(
                    action="external_transfer_blocked",
                    actor=actor,
                    target=flow_id,
                    detail=f"Blocked unapproved external transfer (status={flow.review_status.value}).",
                )
                raise UnreviewedExternalTransferError(
                    f"External transfer on flow '{flow_id}' is blocked: status is '{flow.review_status.value}'."
                )
            return flow

    def get_threat_model(self) -> list[ThreatModelEntry]:
        with self._lock:
            return list(self._threat_model)

    def get_access_matrix(self) -> list[RolePrivilegeEntry]:
        with self._lock:
            return list(self._roles.values())

    def get_encryption_posture(self) -> list[EncryptionPosture]:
        with self._lock:
            return list(self._encryption)

    def get_privacy_notice(self) -> PrivacyNotice:
        with self._lock:
            return self._privacy_notice

    def get_incident_plan(self) -> IncidentResponsePlan:
        with self._lock:
            return self._incident_plan

    def create_session(
        self,
        user_id: str,
        role: str,
        mfa_verified: bool,
        ttl_minutes: int | None = None,
    ) -> StaffSession:
        with self._lock:
            role_entry = self._roles.get(role)
            if role_entry is None:
                raise KeyError(f"Unknown role: {role}")
            if role_entry.mfa_required and not mfa_verified:
                self._record_audit(
                    action="session_denied_mfa",
                    actor=user_id,
                    target=role,
                    detail="Privileged role requires MFA verification.",
                )
                raise MfaRequiredError(f"Role '{role}' is privileged and requires MFA verification.")
            effective_ttl = min(ttl_minutes or role_entry.max_session_minutes, role_entry.max_session_minutes)
            now = datetime.now(timezone.utc)
            session = StaffSession(
                session_id=f"sess-{uuid4().hex[:12]}",
                user_id=user_id,
                role=role,
                mfa_verified=mfa_verified,
                issued_at=now,
                expires_at=now + timedelta(minutes=effective_ttl),
            )
            self._sessions[session.session_id] = session
            self._record_audit(
                action="session_created",
                actor=user_id,
                target=session.session_id,
                detail=f"role={role}, mfa={mfa_verified}, ttl_min={effective_ttl}",
            )
            return session

    def revoke_session(self, session_id: str, actor: str, reason: str = "manual_revocation") -> StaffSession:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise KeyError(f"Unknown session: {session_id}")
            session.revoked = True
            session.revoked_reason = reason
            self._record_audit(
                action="session_revoked",
                actor=actor,
                target=session_id,
                detail=f"user_id={session.user_id}, reason={reason}",
            )
            return session

    def offboard_staff(self, user_id: str, actor: str, reason: str = "staff_offboarding") -> dict[str, Any]:
        with self._lock:
            revoked_ids: list[str] = []
            for session in self._sessions.values():
                if session.user_id == user_id and not session.revoked:
                    session.revoked = True
                    session.revoked_reason = reason
                    revoked_ids.append(session.session_id)
            self._record_audit(
                action="staff_offboarded",
                actor=actor,
                target=user_id,
                detail=f"revoked_sessions={len(revoked_ids)}, reason={reason}",
            )
            return {
                "user_id": user_id,
                "offboarded_by": actor,
                "revoked_session_ids": revoked_ids,
                "revoked_count": len(revoked_ids),
            }

    def record_approval(
        self,
        approval_type: ApprovalType,
        approver_name: str,
        approver_role: str,
        organization: str,
        approved: bool,
        notes: str = "",
        commit_sha: str | None = None,
    ) -> ApprovalRecord:
        with self._lock:
            record = ApprovalRecord(
                approval_id=f"appr-{uuid4().hex[:10]}",
                approval_type=approval_type,
                approver_name=approver_name,
                approver_role=approver_role,
                organization=organization,
                approved=approved,
                notes=notes,
                commit_sha=commit_sha,
                recorded_at=datetime.now(timezone.utc),
            )
            self._approvals.append(record)
            self._record_audit(
                action="approval_recorded",
                actor=approver_name,
                target=approval_type.value,
                detail=f"approved={approved}, org={organization}",
            )
            return record

    def get_approvals(self) -> list[ApprovalRecord]:
        with self._lock:
            return list(self._approvals)

    def get_audit_log(self) -> list[SecurityAuditEvent]:
        with self._lock:
            return list(self._audit_log)

    def evaluate_live_data_readiness(self) -> dict[str, Any]:
        with self._lock:
            blockers: list[str] = []

            unapproved_external = [
                f.flow_id
                for f in self._data_flows.values()
                if f.external_transfer and f.review_status != FlowReviewStatus.APPROVED
            ]
            if unapproved_external:
                blockers.append(
                    f"Unapproved external data flows: {', '.join(sorted(unapproved_external))}"
                )

            unverified_encryption = [e.component for e in self._encryption if not e.verified]
            if unverified_encryption:
                blockers.append(
                    f"Unverified encryption components: {', '.join(unverified_encryption)}"
                )

            mfa_gaps = [r.role for r in self._roles.values() if r.privileged and not r.mfa_required]
            if mfa_gaps:
                blockers.append(f"Privileged roles missing MFA requirement: {', '.join(mfa_gaps)}")

            has_independent = any(
                a.approval_type == ApprovalType.INDEPENDENT_SECURITY_PRIVACY and a.approved
                for a in self._approvals
            )
            if not has_independent:
                blockers.append("Independent security/privacy review approval is required before live records.")

            has_org = any(
                a.approval_type == ApprovalType.ORGANIZATIONAL_LEADERSHIP and a.approved
                for a in self._approvals
            )
            if not has_org:
                blockers.append("Written organizational leadership approval is required before live records.")

            return {
                "live_records_permitted": len(blockers) == 0,
                "blocker_count": len(blockers),
                "blockers": blockers,
                "independent_review_approved": has_independent,
                "organizational_approval_recorded": has_org,
                "approved_data_flows": sum(
                    1 for f in self._data_flows.values() if f.review_status == FlowReviewStatus.APPROVED
                ),
                "total_data_flows": len(self._data_flows),
                "verified_threats": sum(1 for t in self._threat_model if t.verified),
                "total_threats": len(self._threat_model),
            }


security_privacy_service = SecurityPrivacyService()
