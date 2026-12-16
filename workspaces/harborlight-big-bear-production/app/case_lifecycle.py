"""Assessment and case lifecycle state machine, authorization, queues, and audit trail.

Implements Roadmap 6.2 / PR 1.5:
- Documented state transition graph aligned with pantry policy.
- Server-validated transitions with role-based authorization.
- Immutable audit history recording actor, role, timestamp, reason, and field changes.
- Operational queue views: unassigned, urgent, overdue, waiting.
- Human-in-the-loop enforcement: AI is strictly advisory and cannot authorize decisions
  or mutate case state.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Set
from uuid import uuid4

from pydantic import BaseModel, Field


class CaseStatus(str, Enum):
    RECEIVED = "received"
    REVIEW = "review"
    INFORMATION_NEEDED = "information_needed"
    ASSESSED = "assessed"
    AUTHORIZED_DECISION = "authorized_decision"
    SCHEDULED_ASSIGNED = "scheduled_assigned"
    IN_PROGRESS = "in_progress"
    PARTIALLY_FULFILLED = "partially_fulfilled"
    FULFILLED = "fulfilled"
    CLOSED = "closed"
    REOPENED = "reopened"


class ActorRole(str, Enum):
    VOLUNTEER = "volunteer"
    INTAKE_STAFF = "intake_staff"
    CASE_WORKER = "case_worker"
    SUPERVISOR = "supervisor"
    DIRECTOR = "director"
    AI_AGENT = "ai_agent"


class PriorityLevel(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class EligibilityDecision(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    CONDITIONAL = "conditional"
    DENIED = "denied"


class QueueType(str, Enum):
    UNASSIGNED = "unassigned"
    URGENT = "urgent"
    OVERDUE = "overdue"
    WAITING = "waiting"


# Canonical state transition graph aligned with Big Bear pantry policy
ALLOWED_TRANSITIONS: Dict[CaseStatus, Set[CaseStatus]] = {
    CaseStatus.RECEIVED: {CaseStatus.REVIEW, CaseStatus.INFORMATION_NEEDED, CaseStatus.CLOSED},
    CaseStatus.REVIEW: {
        CaseStatus.INFORMATION_NEEDED,
        CaseStatus.ASSESSED,
        CaseStatus.CLOSED,
    },
    CaseStatus.INFORMATION_NEEDED: {CaseStatus.REVIEW, CaseStatus.CLOSED},
    CaseStatus.ASSESSED: {
        CaseStatus.INFORMATION_NEEDED,
        CaseStatus.AUTHORIZED_DECISION,
        CaseStatus.CLOSED,
    },
    CaseStatus.AUTHORIZED_DECISION: {
        CaseStatus.SCHEDULED_ASSIGNED,
        CaseStatus.CLOSED,
    },
    CaseStatus.SCHEDULED_ASSIGNED: {
        CaseStatus.IN_PROGRESS,
        CaseStatus.INFORMATION_NEEDED,
        CaseStatus.CLOSED,
    },
    CaseStatus.IN_PROGRESS: {
        CaseStatus.PARTIALLY_FULFILLED,
        CaseStatus.FULFILLED,
        CaseStatus.INFORMATION_NEEDED,
        CaseStatus.CLOSED,
    },
    CaseStatus.PARTIALLY_FULFILLED: {
        CaseStatus.IN_PROGRESS,
        CaseStatus.FULFILLED,
        CaseStatus.CLOSED,
    },
    CaseStatus.FULFILLED: {CaseStatus.CLOSED},
    CaseStatus.CLOSED: {CaseStatus.REOPENED},
    CaseStatus.REOPENED: {CaseStatus.REVIEW, CaseStatus.ASSESSED, CaseStatus.CLOSED},
}

# Roles permitted to execute transitions into each target state.
# AI_AGENT is intentionally excluded from all state transitions.
TRANSITION_ALLOWED_ROLES: Dict[CaseStatus, Set[ActorRole]] = {
    CaseStatus.REVIEW: {
        ActorRole.INTAKE_STAFF,
        ActorRole.CASE_WORKER,
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
    CaseStatus.INFORMATION_NEEDED: {
        ActorRole.INTAKE_STAFF,
        ActorRole.CASE_WORKER,
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
    CaseStatus.ASSESSED: {
        ActorRole.CASE_WORKER,
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
    CaseStatus.AUTHORIZED_DECISION: {
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
    CaseStatus.SCHEDULED_ASSIGNED: {
        ActorRole.CASE_WORKER,
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
    CaseStatus.IN_PROGRESS: {
        ActorRole.VOLUNTEER,
        ActorRole.CASE_WORKER,
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
    CaseStatus.PARTIALLY_FULFILLED: {
        ActorRole.VOLUNTEER,
        ActorRole.CASE_WORKER,
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
    CaseStatus.FULFILLED: {
        ActorRole.VOLUNTEER,
        ActorRole.CASE_WORKER,
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
    CaseStatus.CLOSED: {
        ActorRole.CASE_WORKER,
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
    CaseStatus.REOPENED: {
        ActorRole.SUPERVISOR,
        ActorRole.DIRECTOR,
    },
}

ACTIVE_STATUSES: Set[CaseStatus] = {
    CaseStatus.RECEIVED,
    CaseStatus.REVIEW,
    CaseStatus.INFORMATION_NEEDED,
    CaseStatus.ASSESSED,
    CaseStatus.AUTHORIZED_DECISION,
    CaseStatus.SCHEDULED_ASSIGNED,
    CaseStatus.IN_PROGRESS,
    CaseStatus.PARTIALLY_FULFILLED,
    CaseStatus.REOPENED,
}

ASSIGNMENT_ALLOWED_ROLES: Set[ActorRole] = {
    ActorRole.INTAKE_STAFF,
    ActorRole.CASE_WORKER,
    ActorRole.SUPERVISOR,
    ActorRole.DIRECTOR,
}

ADVISORY_REVIEW_ALLOWED_ROLES: Set[ActorRole] = {
    ActorRole.CASE_WORKER,
    ActorRole.SUPERVISOR,
    ActorRole.DIRECTOR,
}


class CaseLifecycleError(Exception):
    """Base error for case lifecycle violations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class AuditEntry(BaseModel):
    entry_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    actor_id: str
    actor_role: ActorRole
    from_status: Optional[CaseStatus] = None
    to_status: CaseStatus
    reason: str
    changes: Dict[str, Dict[str, Any]] = Field(default_factory=dict)


class AIAdvisoryNote(BaseModel):
    advisory_id: str = Field(default_factory=lambda: str(uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    model_name: str
    summary: str
    suggested_priority: Optional[PriorityLevel] = None
    suggested_eligibility: Optional[EligibilityDecision] = None
    missing_info_hints: List[str] = Field(default_factory=list)
    advisory_only: bool = True
    human_reviewed: bool = False
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None


class CaseCreateRequest(BaseModel):
    household_ref: str = Field(..., min_length=1, description="Privacy-minimized household reference ID")
    request_category: str = Field(default="food_assistance", min_length=1)
    priority: PriorityLevel = PriorityLevel.NORMAL
    summary: str = Field(..., min_length=1)
    due_at: Optional[datetime] = None
    actor_id: str = Field(..., min_length=1)
    actor_role: ActorRole = ActorRole.INTAKE_STAFF


class CaseTransitionRequest(BaseModel):
    target_status: CaseStatus
    actor_id: str = Field(..., min_length=1)
    actor_role: ActorRole
    reason: str = Field(..., min_length=3, description="Required explanation for audit trail")
    assigned_to: Optional[str] = None
    priority: Optional[PriorityLevel] = None
    eligibility_decision: Optional[EligibilityDecision] = None
    scheduled_at: Optional[datetime] = None
    due_at: Optional[datetime] = None
    fulfillment_notes: Optional[str] = None


class AIAdvisoryRequest(BaseModel):
    model_name: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    suggested_priority: Optional[PriorityLevel] = None
    suggested_eligibility: Optional[EligibilityDecision] = None
    missing_info_hints: List[str] = Field(default_factory=list)


class CaseAssignRequest(BaseModel):
    assigned_to: str = Field(..., min_length=1, description="Staff or volunteer identifier")
    actor_id: str = Field(..., min_length=1)
    actor_role: ActorRole
    reason: str = Field(..., min_length=3, description="Required explanation for assignment audit trail")
    scheduled_at: Optional[datetime] = None


class AIAdvisoryReviewRequest(BaseModel):
    actor_id: str = Field(..., min_length=1)
    actor_role: ActorRole
    reason: str = Field(..., min_length=3, description="Human review note for audit trail")


class CaseRecord(BaseModel):
    case_id: str = Field(default_factory=lambda: f"CASE-{uuid4().hex[:8].upper()}")
    household_ref: str
    request_category: str
    status: CaseStatus = CaseStatus.RECEIVED
    priority: PriorityLevel = PriorityLevel.NORMAL
    eligibility_decision: EligibilityDecision = EligibilityDecision.PENDING
    assigned_to: Optional[str] = None
    summary: str
    scheduled_at: Optional[datetime] = None
    due_at: Optional[datetime] = None
    fulfillment_notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    history: List[AuditEntry] = Field(default_factory=list)
    ai_advisories: List[AIAdvisoryNote] = Field(default_factory=list)


class CaseLifecycleService:
    """In-memory case lifecycle engine with strict transition & role enforcement."""

    def __init__(self) -> None:
        self._cases: Dict[str, CaseRecord] = {}

    def clear(self) -> None:
        self._cases.clear()

    def get_state_machine_spec(self) -> Dict[str, Any]:
        return {
            "states": [s.value for s in CaseStatus],
            "transitions": {
                src.value: sorted(dst.value for dst in targets)
                for src, targets in ALLOWED_TRANSITIONS.items()
            },
            "role_permissions": {
                target.value: sorted(role.value for role in roles)
                for target, roles in TRANSITION_ALLOWED_ROLES.items()
            },
            "ai_policy": (
                "AI is strictly advisory. ai_agent cannot transition case state, "
                "determine eligibility, or override human priority decisions."
            ),
        }

    def create_case(self, req: CaseCreateRequest) -> CaseRecord:
        if req.actor_role == ActorRole.AI_AGENT:
            raise CaseLifecycleError(
                "AI agents cannot autonomously create intake cases without human staff.",
                status_code=403,
            )

        now = datetime.now(timezone.utc)
        case = CaseRecord(
            household_ref=req.household_ref,
            request_category=req.request_category,
            status=CaseStatus.RECEIVED,
            priority=req.priority,
            summary=req.summary,
            due_at=req.due_at,
            created_at=now,
            updated_at=now,
            history=[
                AuditEntry(
                    timestamp=now,
                    actor_id=req.actor_id,
                    actor_role=req.actor_role,
                    from_status=None,
                    to_status=CaseStatus.RECEIVED,
                    reason="Initial case intake recorded",
                    changes={"status": {"from": None, "to": CaseStatus.RECEIVED.value}},
                )
            ],
        )
        self._cases[case.case_id] = case
        return case

    def get_case(self, case_id: str) -> CaseRecord:
        case = self._cases.get(case_id)
        if not case:
            raise CaseLifecycleError(f"Case '{case_id}' not found.", status_code=404)
        return case

    def list_cases(
        self,
        status: Optional[CaseStatus] = None,
        assigned_to: Optional[str] = None,
        priority: Optional[PriorityLevel] = None,
    ) -> List[CaseRecord]:
        results = list(self._cases.values())
        if status is not None:
            results = [c for c in results if c.status == status]
        if assigned_to is not None:
            results = [c for c in results if c.assigned_to == assigned_to]
        if priority is not None:
            results = [c for c in results if c.priority == priority]
        return sorted(results, key=lambda c: c.updated_at, reverse=True)

    def transition_case(self, case_id: str, req: CaseTransitionRequest) -> CaseRecord:
        case = self.get_case(case_id)

        # 1. Strict AI human-in-the-loop boundary
        if req.actor_role == ActorRole.AI_AGENT:
            raise CaseLifecycleError(
                "AI is advisory only and cannot transition case state or make decisions.",
                status_code=403,
            )

        # 2. Validate state machine edge
        allowed_targets = ALLOWED_TRANSITIONS.get(case.status, set())
        if req.target_status not in allowed_targets:
            raise CaseLifecycleError(
                f"Invalid transition from '{case.status.value}' to '{req.target_status.value}'. "
                f"Allowed targets: {sorted(s.value for s in allowed_targets)}.",
                status_code=400,
            )

        # 3. Validate role authorization for target state
        allowed_roles = TRANSITION_ALLOWED_ROLES.get(req.target_status, set())
        if req.actor_role not in allowed_roles:
            raise CaseLifecycleError(
                f"Role '{req.actor_role.value}' is not authorized to transition a case to "
                f"'{req.target_status.value}'. Required roles: {sorted(r.value for r in allowed_roles)}.",
                status_code=403,
            )

        # 4. Enforce eligibility decision rules
        if req.target_status == CaseStatus.AUTHORIZED_DECISION:
            if req.eligibility_decision is None or req.eligibility_decision == EligibilityDecision.PENDING:
                raise CaseLifecycleError(
                    "Transition to 'authorized_decision' requires an explicit human "
                    "eligibility_decision (approved, conditional, or denied).",
                    status_code=400,
                )
        elif req.eligibility_decision is not None and req.actor_role not in {
            ActorRole.SUPERVISOR,
            ActorRole.DIRECTOR,
        }:
            raise CaseLifecycleError(
                "Only supervisor or director roles may set eligibility_decision.",
                status_code=403,
            )

        # 5. Apply updates and track exact field diffs
        changes: Dict[str, Dict[str, Any]] = {
            "status": {"from": case.status.value, "to": req.target_status.value}
        }
        prev_status = case.status
        case.status = req.target_status

        if req.assigned_to is not None and req.assigned_to != case.assigned_to:
            changes["assigned_to"] = {"from": case.assigned_to, "to": req.assigned_to}
            case.assigned_to = req.assigned_to

        if req.priority is not None and req.priority != case.priority:
            changes["priority"] = {"from": case.priority.value, "to": req.priority.value}
            case.priority = req.priority

        if req.eligibility_decision is not None and req.eligibility_decision != case.eligibility_decision:
            changes["eligibility_decision"] = {
                "from": case.eligibility_decision.value,
                "to": req.eligibility_decision.value,
            }
            case.eligibility_decision = req.eligibility_decision

        if req.scheduled_at is not None and req.scheduled_at != case.scheduled_at:
            changes["scheduled_at"] = {
                "from": case.scheduled_at.isoformat() if case.scheduled_at else None,
                "to": req.scheduled_at.isoformat(),
            }
            case.scheduled_at = req.scheduled_at

        if req.due_at is not None and req.due_at != case.due_at:
            changes["due_at"] = {
                "from": case.due_at.isoformat() if case.due_at else None,
                "to": req.due_at.isoformat(),
            }
            case.due_at = req.due_at

        if req.fulfillment_notes is not None and req.fulfillment_notes != case.fulfillment_notes:
            changes["fulfillment_notes"] = {
                "from": case.fulfillment_notes,
                "to": req.fulfillment_notes,
            }
            case.fulfillment_notes = req.fulfillment_notes

        now = datetime.now(timezone.utc)
        case.updated_at = now
        case.history.append(
            AuditEntry(
                timestamp=now,
                actor_id=req.actor_id,
                actor_role=req.actor_role,
                from_status=prev_status,
                to_status=req.target_status,
                reason=req.reason,
                changes=changes,
            )
        )
        return case

    def add_ai_advisory(self, case_id: str, req: AIAdvisoryRequest) -> AIAdvisoryNote:
        """Attach an advisory-only AI note. Never mutates case status or eligibility."""
        case = self.get_case(case_id)
        note = AIAdvisoryNote(
            model_name=req.model_name,
            summary=req.summary,
            suggested_priority=req.suggested_priority,
            suggested_eligibility=req.suggested_eligibility,
            missing_info_hints=req.missing_info_hints,
            advisory_only=True,
            human_reviewed=False,
        )
        case.ai_advisories.append(note)
        return note

    def assign_case(self, case_id: str, req: CaseAssignRequest) -> CaseRecord:
        """Assign or reassign a case with role enforcement and immutable audit trail."""
        case = self.get_case(case_id)

        if req.actor_role == ActorRole.AI_AGENT:
            raise CaseLifecycleError(
                "AI is advisory only and cannot assign or reassign cases.",
                status_code=403,
            )

        if req.actor_role not in ASSIGNMENT_ALLOWED_ROLES:
            raise CaseLifecycleError(
                f"Role '{req.actor_role.value}' is not authorized to assign cases. "
                f"Required roles: {sorted(r.value for r in ASSIGNMENT_ALLOWED_ROLES)}.",
                status_code=403,
            )

        if case.status == CaseStatus.CLOSED:
            raise CaseLifecycleError(
                "Cannot assign a closed case. Reopen the case first.",
                status_code=400,
            )

        changes: Dict[str, Dict[str, Any]] = {}
        if req.assigned_to != case.assigned_to:
            changes["assigned_to"] = {"from": case.assigned_to, "to": req.assigned_to}
            case.assigned_to = req.assigned_to

        if req.scheduled_at is not None and req.scheduled_at != case.scheduled_at:
            changes["scheduled_at"] = {
                "from": case.scheduled_at.isoformat() if case.scheduled_at else None,
                "to": req.scheduled_at.isoformat(),
            }
            case.scheduled_at = req.scheduled_at

        now = datetime.now(timezone.utc)
        case.updated_at = now
        case.history.append(
            AuditEntry(
                timestamp=now,
                actor_id=req.actor_id,
                actor_role=req.actor_role,
                from_status=case.status,
                to_status=case.status,
                reason=req.reason,
                changes=changes,
            )
        )
        return case

    def review_ai_advisory(
        self, case_id: str, advisory_id: str, req: AIAdvisoryReviewRequest
    ) -> AIAdvisoryNote:
        """Record human review of an AI advisory note without mutating case state."""
        case = self.get_case(case_id)

        if req.actor_role == ActorRole.AI_AGENT:
            raise CaseLifecycleError(
                "AI agents cannot self-review advisory notes; human staff review is required.",
                status_code=403,
            )

        if req.actor_role not in ADVISORY_REVIEW_ALLOWED_ROLES:
            raise CaseLifecycleError(
                f"Role '{req.actor_role.value}' is not authorized to review AI advisories. "
                f"Required roles: {sorted(r.value for r in ADVISORY_REVIEW_ALLOWED_ROLES)}.",
                status_code=403,
            )

        target_note = next(
            (n for n in case.ai_advisories if n.advisory_id == advisory_id), None
        )
        if target_note is None:
            raise CaseLifecycleError(
                f"AI advisory '{advisory_id}' not found on case '{case_id}'.",
                status_code=404,
            )

        now = datetime.now(timezone.utc)
        prev_reviewed = target_note.human_reviewed
        target_note.human_reviewed = True
        target_note.reviewed_by = req.actor_id
        target_note.reviewed_at = now
        case.updated_at = now
        case.history.append(
            AuditEntry(
                timestamp=now,
                actor_id=req.actor_id,
                actor_role=req.actor_role,
                from_status=case.status,
                to_status=case.status,
                reason=req.reason,
                changes={
                    f"ai_advisory.{advisory_id}.human_reviewed": {
                        "from": prev_reviewed,
                        "to": True,
                    }
                },
            )
        )
        return target_note

    def get_queue_summary(self, now: Optional[datetime] = None) -> Dict[str, int]:
        """Return operational queue counts and total active cases."""
        active_count = sum(1 for c in self._cases.values() if c.status in ACTIVE_STATUSES)
        return {
            "active_total": active_count,
            "unassigned": len(self.get_queue(QueueType.UNASSIGNED, now=now)),
            "urgent": len(self.get_queue(QueueType.URGENT, now=now)),
            "overdue": len(self.get_queue(QueueType.OVERDUE, now=now)),
            "waiting": len(self.get_queue(QueueType.WAITING, now=now)),
        }

    def get_queue(
        self, queue_type: QueueType, now: Optional[datetime] = None
    ) -> List[CaseRecord]:
        reference_now = now or datetime.now(timezone.utc)
        active_cases = [c for c in self._cases.values() if c.status in ACTIVE_STATUSES]

        if queue_type == QueueType.UNASSIGNED:
            filtered = [c for c in active_cases if not c.assigned_to]
        elif queue_type == QueueType.URGENT:
            filtered = [c for c in active_cases if c.priority == PriorityLevel.URGENT]
        elif queue_type == QueueType.OVERDUE:
            filtered = [
                c
                for c in active_cases
                if c.due_at is not None and c.due_at < reference_now
            ]
        elif queue_type == QueueType.WAITING:
            filtered = [
                c
                for c in active_cases
                if c.status == CaseStatus.INFORMATION_NEEDED
            ]
        else:
            filtered = []

        return sorted(filtered, key=lambda c: c.created_at)


# Singleton service instance used by API routes and UI
case_service = CaseLifecycleService()
