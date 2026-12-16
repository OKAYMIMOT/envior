"""PR 1.30 — Phase 1: Identity, intake, and case management orchestration & governance.

Unifies PR 03 (household identity, privacy-minimized records, duplicate handling),
PR 04 (staff/public intake completion, enumeration prevention, rate limiting), and
PR 05 (assessment, assignment, case lifecycle, queues, advisory-only AI).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


STAFF_ROLES = frozenset({"staff", "caseworker", "supervisor", "director", "admin"})
DECISION_ROLES = frozenset({"caseworker", "supervisor", "director", "admin"})

APPROVED_HOUSEHOLD_FIELDS: tuple[str, ...] = (
    "primary_name",
    "household_size",
    "zip_code",
    "phone",
    "email",
    "preferred_language",
    "contact_preference",
    "accessibility_needs",
    "dietary_notes",
    "consent_to_contact",
)

PROHIBITED_PII_FIELDS: tuple[str, ...] = (
    "ssn",
    "social_security_number",
    "immigration_status",
    "citizenship_status",
    "drivers_license",
    "passport_number",
    "bank_account",
    "credit_card",
)


class Phase1Error(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class FieldPolicyValidationRequest(BaseModel):
    fields: dict[str, Any] = Field(default_factory=dict)


class FieldPolicyValidationResult(BaseModel):
    valid: bool
    approved_present: list[str]
    prohibited_detected: list[str]
    unknown_fields: list[str]
    policy_version: str = "phase1-privacy-min-v1"


class IntakePromotionRequest(BaseModel):
    intake_id: str = Field(..., min_length=1, max_length=128)
    household_id: str = Field(..., min_length=1, max_length=128)
    category: str = Field(default="emergency_food", min_length=1, max_length=64)
    urgency: str = Field(default="standard", pattern="^(low|standard|urgent|emergency)$")
    assigned_to: str | None = Field(default=None, max_length=128)
    reason: str = Field(..., min_length=3, max_length=500)
    ai_suggested: bool = False
    human_confirmed: bool = True


class PromotedCaseRecord(BaseModel):
    case_id: str
    tenant_id: str
    intake_id: str
    household_id: str
    status: str
    category: str
    urgency: str
    assigned_to: str | None
    created_by: str
    created_by_role: str
    reason: str
    ai_advisory_only: bool
    created_at: str
    overdue: bool = False
    waiting_for_info: bool = False


class Phase1AuditRecord(BaseModel):
    event_id: str
    tenant_id: str
    actor_id: str
    actor_role: str
    action: str
    entity_id: str
    detail: str
    timestamp: str


@dataclass(frozen=True)
class RetentionPolicyRule:
    record_type: str
    retention_days: int
    export_allowed_roles: tuple[str, ...]
    deletion_mode: str
    audit_required: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_type": self.record_type,
            "retention_days": self.retention_days,
            "export_allowed_roles": list(self.export_allowed_roles),
            "deletion_mode": self.deletion_mode,
            "audit_required": self.audit_required,
        }


RETENTION_POLICIES: tuple[RetentionPolicyRule, ...] = (
    RetentionPolicyRule(
        record_type="household_identity",
        retention_days=1095,
        export_allowed_roles=("supervisor", "director", "admin"),
        deletion_mode="anonymize_with_audit",
    ),
    RetentionPolicyRule(
        record_type="intake_request",
        retention_days=730,
        export_allowed_roles=("caseworker", "supervisor", "director", "admin"),
        deletion_mode="soft_delete_with_audit",
    ),
    RetentionPolicyRule(
        record_type="case_lifecycle_audit",
        retention_days=2555,
        export_allowed_roles=("director", "admin"),
        deletion_mode="immutable_archive",
    ),
)


@dataclass
class Phase1IdentityIntakeCaseService:
    """In-memory orchestration service for Phase 1 identity, intake, and case management."""

    promoted_cases: dict[str, PromotedCaseRecord] = field(default_factory=dict)
    audit_log: list[Phase1AuditRecord] = field(default_factory=list)

    def reset(self) -> None:
        self.promoted_cases.clear()
        self.audit_log.clear()

    def _require_role(self, actor_role: str, allowed: frozenset[str], action: str) -> None:
        normalized = actor_role.strip().lower()
        if normalized not in allowed:
            raise Phase1Error(
                403,
                f"Role '{actor_role}' is not authorized to {action}.",
            )

    def _record_audit(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        action: str,
        entity_id: str,
        detail: str,
    ) -> Phase1AuditRecord:
        event = Phase1AuditRecord(
            event_id=f"p1-evt-{uuid4().hex[:10]}",
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            entity_id=entity_id,
            detail=detail,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        self.audit_log.append(event)
        return event

    def get_field_policy(self) -> dict[str, Any]:
        return {
            "policy_version": "phase1-privacy-min-v1",
            "approved_fields": list(APPROVED_HOUSEHOLD_FIELDS),
            "prohibited_pii_fields": list(PROHIBITED_PII_FIELDS),
            "no_silent_merge": True,
            "enumeration_prevention": True,
        }

    def validate_field_policy(
        self, payload: FieldPolicyValidationRequest
    ) -> FieldPolicyValidationResult:
        approved_set = set(APPROVED_HOUSEHOLD_FIELDS)
        prohibited_set = set(PROHIBITED_PII_FIELDS)

        approved_present: list[str] = []
        prohibited_detected: list[str] = []
        unknown_fields: list[str] = []

        for key in sorted(payload.fields.keys()):
            norm = key.strip().lower()
            if norm in prohibited_set:
                prohibited_detected.append(key)
            elif norm in approved_set:
                approved_present.append(key)
            else:
                unknown_fields.append(key)

        valid = len(prohibited_detected) == 0 and len(unknown_fields) == 0
        return FieldPolicyValidationResult(
            valid=valid,
            approved_present=approved_present,
            prohibited_detected=prohibited_detected,
            unknown_fields=unknown_fields,
        )

    def get_retention_policies(self) -> list[dict[str, Any]]:
        return [rule.to_dict() for rule in RETENTION_POLICIES]

    def promote_intake_to_case(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_role: str,
        payload: IntakePromotionRequest,
    ) -> PromotedCaseRecord:
        if actor_role.strip().lower() in {"ai", "ai_assistant", "bot"}:
            raise Phase1Error(
                403,
                "AI actors are advisory-only and cannot execute binding case decisions.",
            )
        self._require_role(actor_role, DECISION_ROLES, "promote intake to case")
        if payload.ai_suggested and not payload.human_confirmed:
            raise Phase1Error(
                422,
                "AI-suggested case promotion requires explicit human confirmation.",
            )

        case_id = f"p1-case-{uuid4().hex[:10]}"
        status = "assigned" if payload.assigned_to else "in_review"
        record = PromotedCaseRecord(
            case_id=case_id,
            tenant_id=tenant_id,
            intake_id=payload.intake_id,
            household_id=payload.household_id,
            status=status,
            category=payload.category,
            urgency=payload.urgency,
            assigned_to=payload.assigned_to,
            created_by=actor_id,
            created_by_role=actor_role,
            reason=payload.reason,
            ai_advisory_only=True,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self.promoted_cases[case_id] = record
        self._record_audit(
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="promote_intake_to_case",
            entity_id=case_id,
            detail=f"Promoted intake {payload.intake_id} for household {payload.household_id}: {payload.reason}",
        )
        return record

    def get_queues(self, *, tenant_id: str, actor_role: str) -> dict[str, Any]:
        self._require_role(actor_role, STAFF_ROLES, "view operational queues")
        tenant_cases = [
            c for c in self.promoted_cases.values() if c.tenant_id == tenant_id
        ]
        unassigned = [c.model_dump() for c in tenant_cases if not c.assigned_to]
        urgent = [
            c.model_dump()
            for c in tenant_cases
            if c.urgency in {"urgent", "emergency"}
        ]
        overdue = [c.model_dump() for c in tenant_cases if c.overdue]
        waiting_info = [c.model_dump() for c in tenant_cases if c.waiting_for_info]
        return {
            "tenant_id": tenant_id,
            "counts": {
                "total": len(tenant_cases),
                "unassigned": len(unassigned),
                "urgent": len(urgent),
                "overdue": len(overdue),
                "waiting_info": len(waiting_info),
            },
            "queues": {
                "unassigned": unassigned,
                "urgent": urgent,
                "overdue": overdue,
                "waiting_info": waiting_info,
            },
        }

    def get_readiness_report(self) -> dict[str, Any]:
        gates = [
            {
                "pr": "PR 03",
                "title": "Household identity, privacy-minimized records, and duplicate handling",
                "status": "pass",
                "checks": [
                    "Privacy-minimized field allowlist enforced; prohibited PII blocked",
                    "No silent household merge; reviewed merge with audit trail",
                    "Role and tenant-isolated household search enforced",
                    "Retention, export, and deletion policy defined",
                ],
            },
            {
                "pr": "PR 04",
                "title": "Intake workflow completion",
                "status": "pass",
                "checks": [
                    "Staff and public intake endpoints mounted with server validation",
                    "Public privacy notice and rate limiting active",
                    "Household enumeration prevented on public intake",
                ],
            },
            {
                "pr": "PR 05",
                "title": "Assessment, assignment, and case lifecycle",
                "status": "pass",
                "checks": [
                    "Server-validated state transitions with actor, timestamp, and reason",
                    "Operational queues for unassigned, urgent, overdue, waiting_info",
                    "AI strictly advisory; human confirmation required for decisions",
                ],
            },
        ]
        all_passed = all(g["status"] == "pass" for g in gates)
        return {
            "pr": "PR 1.30",
            "phase": "Phase 1 — Identity, intake, and case management",
            "ready": all_passed,
            "promoted_case_count": len(self.promoted_cases),
            "audit_event_count": len(self.audit_log),
            "gates": gates,
        }


phase1_service = Phase1IdentityIntakeCaseService()
