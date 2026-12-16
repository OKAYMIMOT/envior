"""Daily Operations Brief and Exception Queue service (PR 1.15 / Roadmap 7.3).

Provides:
- Deterministic daily operations brief aggregating real live records from:
  - Scheduled distribution sessions (app.distribution)
  - Urgent/unassigned requests and overdue follow-ups (app.case_lifecycle)
  - Low-stock inventory items (app.inventory_ledger)
  - Expiring, expired, held, or recalled lots (app.food_safety)
  - Understaffed volunteer shifts (app.volunteers)
  - Failed outbound communications (tracked locally with privacy-minimized refs)
- Authorized source linking for every item (no fabricated metrics).
- Assignable, status-tracked, auditable exception queue with owner, age,
  severity, status, and next action.
- Optional advisory AI summary that cannot replace deterministic counts or
  hide source links.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
import uuid

from pydantic import BaseModel, Field

from app.case_lifecycle import CaseLifecycleService, case_service
from app.distribution import DistributionService, distribution_service
from app.food_safety import FoodSafetyService, food_safety_service
from app.inventory_ledger import InventoryLedgerService
from app.volunteers import VolunteerService, volunteer_service


class DailyOpsError(Exception):
    """Domain error for daily operations and exception queue."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ActorRole(str, Enum):
    DIRECTOR = "director"
    COORDINATOR = "coordinator"
    STAFF = "staff"
    VOLUNTEER = "volunteer"
    VIEWER = "viewer"


AUTHORIZED_EXCEPTION_ROLES = {
    ActorRole.DIRECTOR,
    ActorRole.COORDINATOR,
    ActorRole.STAFF,
}


class ExceptionCategory(str, Enum):
    SCHEDULED_DISTRIBUTION = "scheduled_distribution"
    URGENT_UNASSIGNED_REQUEST = "urgent_unassigned_request"
    LOW_STOCK = "low_stock"
    EXPIRY_OR_HOLD = "expiry_or_hold"
    VOLUNTEER_GAP = "volunteer_gap"
    OVERDUE_FOLLOWUP = "overdue_followup"
    FAILED_COMMUNICATION = "failed_communication"


class ExceptionSeverity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ExceptionStatus(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"


class ExceptionSourceRef(BaseModel):
    source_type: str
    source_id: str
    source_link: str
    authorized_roles: List[str] = Field(
        default_factory=lambda: ["director", "coordinator", "staff"]
    )


class ExceptionItem(BaseModel):
    exception_id: str
    category: ExceptionCategory
    severity: ExceptionSeverity
    status: ExceptionStatus = ExceptionStatus.OPEN
    title: str
    summary: str
    owner: Optional[str] = None
    age_hours: float = 0.0
    detected_at: datetime
    updated_at: datetime
    next_action: str
    source: ExceptionSourceRef
    resolution_note: Optional[str] = None


class ExceptionAuditEntry(BaseModel):
    audit_id: str
    exception_id: str
    action: str
    actor: str
    actor_role: ActorRole
    timestamp: datetime
    detail: str


class FailedCommunicationRecord(BaseModel):
    comm_id: str
    channel: str
    recipient_ref: str
    reason: str
    occurred_at: datetime
    logged_by: str
    resolved: bool = False


class FailedCommunicationCreateRequest(BaseModel):
    channel: str = Field(..., min_length=2, max_length=32)
    recipient_ref: str = Field(..., min_length=2, max_length=120)
    reason: str = Field(..., min_length=3, max_length=300)
    occurred_at: Optional[datetime] = None
    actor: str = Field(..., min_length=1, max_length=80)
    actor_role: ActorRole = ActorRole.STAFF


class ExceptionUpdateRequest(BaseModel):
    owner: Optional[str] = Field(default=None, max_length=80)
    status: Optional[ExceptionStatus] = None
    next_action: Optional[str] = Field(default=None, min_length=3, max_length=300)
    resolution_note: Optional[str] = Field(default=None, max_length=500)
    actor: str = Field(..., min_length=1, max_length=80)
    actor_role: ActorRole = ActorRole.STAFF


class ScheduledDistributionSummary(BaseModel):
    session_id: str
    title: str
    session_date: str
    capacity: int
    booked: int
    status: str
    source: ExceptionSourceRef


class DailyBriefCounts(BaseModel):
    scheduled_distributions: int = 0
    urgent_unassigned_requests: int = 0
    low_stock_items: int = 0
    expiry_or_hold_lots: int = 0
    volunteer_gaps: int = 0
    overdue_followups: int = 0
    failed_communications: int = 0
    total_open_exceptions: int = 0


class AdvisoryAISummary(BaseModel):
    advisory_only: bool = True
    replaces_deterministic_counts: bool = False
    ai_enabled: bool = True
    summary_text: str
    referenced_source_ids: List[str] = Field(default_factory=list)


class DailyOperationsBrief(BaseModel):
    brief_date: date
    generated_at: datetime
    deterministic: bool = True
    counts: DailyBriefCounts
    scheduled_distributions: List[ScheduledDistributionSummary] = Field(
        default_factory=list
    )
    exceptions: List[ExceptionItem] = Field(default_factory=list)
    ai_summary: Optional[AdvisoryAISummary] = None


_SEVERITY_RANK = {
    ExceptionSeverity.CRITICAL: 0,
    ExceptionSeverity.HIGH: 1,
    ExceptionSeverity.MEDIUM: 2,
    ExceptionSeverity.LOW: 3,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(value: Any, fallback: datetime) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return fallback
    return fallback


def _age_hours(since: Any, now: datetime) -> float:
    dt = _parse_dt(since, now)
    delta = max(0.0, (now - dt).total_seconds() / 3600.0)
    return round(delta, 2)


class DailyOperationsService:
    """Deterministic daily operations brief and auditable exception queue."""

    def __init__(
        self,
        *,
        cases: Optional[CaseLifecycleService] = None,
        distributions: Optional[DistributionService] = None,
        food_safety: Optional[FoodSafetyService] = None,
        volunteers: Optional[VolunteerService] = None,
        inventory: Optional[InventoryLedgerService] = None,
    ) -> None:
        self._cases = cases if cases is not None else case_service
        self._distributions = (
            distributions if distributions is not None else distribution_service
        )
        self._food_safety = (
            food_safety if food_safety is not None else food_safety_service
        )
        self._volunteers = volunteers if volunteers is not None else volunteer_service
        self._inventory = inventory
        self._exception_overrides: Dict[str, Dict[str, Any]] = {}
        self._failed_comms: Dict[str, FailedCommunicationRecord] = {}
        self._audit: List[ExceptionAuditEntry] = []

    def bind_inventory(self, inventory: InventoryLedgerService) -> None:
        """Bind the active InventoryLedgerService instance."""
        self._inventory = inventory

    def reset(self) -> None:
        """Clear in-memory exception state, failed comms, and audit trail (for tests)."""
        self._exception_overrides.clear()
        self._failed_comms.clear()
        self._audit.clear()

    def _require_authorized(self, actor_role: ActorRole, action: str) -> None:
        if actor_role not in AUTHORIZED_EXCEPTION_ROLES:
            raise DailyOpsError(
                f"Role '{actor_role.value}' is not authorized to {action}.",
                status_code=403,
            )

    def _record_audit(
        self,
        *,
        exception_id: str,
        action: str,
        actor: str,
        actor_role: ActorRole,
        detail: str,
    ) -> ExceptionAuditEntry:
        entry = ExceptionAuditEntry(
            audit_id=f"ops-aud-{uuid.uuid4().hex[:10]}",
            exception_id=exception_id,
            action=action,
            actor=actor,
            actor_role=actor_role,
            timestamp=_utc_now(),
            detail=detail,
        )
        self._audit.append(entry)
        return entry

    def log_failed_communication(
        self, payload: FailedCommunicationCreateRequest
    ) -> FailedCommunicationRecord:
        """Record a failed outbound communication so it surfaces in the exception queue."""
        self._require_authorized(payload.actor_role, "log failed communications")
        now = _utc_now()
        comm_id = f"comm-fail-{uuid.uuid4().hex[:8]}"
        record = FailedCommunicationRecord(
            comm_id=comm_id,
            channel=payload.channel.strip().lower(),
            recipient_ref=payload.recipient_ref.strip(),
            reason=payload.reason.strip(),
            occurred_at=payload.occurred_at or now,
            logged_by=payload.actor.strip(),
        )
        self._failed_comms[comm_id] = record
        self._record_audit(
            exception_id=f"exc:failed_comm:{comm_id}",
            action="communication_failure_logged",
            actor=payload.actor.strip(),
            actor_role=payload.actor_role,
            detail=f"Logged {record.channel} failure for {record.recipient_ref}: {record.reason}",
        )
        return record

    def list_failed_communications(self) -> List[FailedCommunicationRecord]:
        return list(self._failed_comms.values())

    def _apply_override(self, item: ExceptionItem) -> ExceptionItem:
        override = self._exception_overrides.get(item.exception_id)
        if not override:
            return item
        return item.model_copy(
            update={
                "owner": override.get("owner", item.owner),
                "status": override.get("status", item.status),
                "next_action": override.get("next_action", item.next_action),
                "resolution_note": override.get(
                    "resolution_note", item.resolution_note
                ),
                "updated_at": override.get("updated_at", item.updated_at),
            }
        )

    def _collect_scheduled_distributions(
        self, brief_date: date
    ) -> List[ScheduledDistributionSummary]:
        results: List[ScheduledDistributionSummary] = []
        date_str = brief_date.isoformat()
        for session in self._distributions.list_sessions():
            sess_id = str(session.get("session_id") or session.get("id") or "")
            sess_date = str(session.get("session_date") or session.get("date") or "")
            if sess_date and sess_date != date_str:
                continue
            results.append(
                ScheduledDistributionSummary(
                    session_id=sess_id,
                    title=str(session.get("title") or session.get("name") or sess_id),
                    session_date=sess_date or date_str,
                    capacity=int(session.get("capacity", 0)),
                    booked=int(session.get("booked", session.get("booked_count", 0))),
                    status=str(session.get("status", "scheduled")),
                    source=ExceptionSourceRef(
                        source_type="distribution_session",
                        source_id=sess_id,
                        source_link=f"/ui/distribution/sessions/{sess_id}/manifest",
                    ),
                )
            )
        return results

    def _collect_case_exceptions(self, now: datetime) -> List[ExceptionItem]:
        exceptions: List[ExceptionItem] = []
        closed_states = {"closed", "fulfilled", "denied", "withdrawn"}
        for case in self._cases.list_cases():
            status_val = (
                case.status.value if hasattr(case.status, "value") else str(case.status)
            ).lower()
            if status_val in closed_states:
                continue

            created_at = getattr(case, "created_at", now) or now
            updated_at = getattr(case, "updated_at", created_at) or created_at
            raw_urgency = getattr(
                case, "urgency", getattr(case, "priority", "normal")
            )
            urgency_val = (
                raw_urgency.value
                if hasattr(raw_urgency, "value")
                else str(raw_urgency)
            ).lower()
            assigned_to = getattr(case, "assigned_to", None)

            household_label = getattr(
                case, "household_ref", getattr(case, "household_id", "unknown")
            )
            if urgency_val in {"urgent", "critical", "high"} or not assigned_to:
                severity = (
                    ExceptionSeverity.CRITICAL
                    if urgency_val in {"urgent", "critical"}
                    else ExceptionSeverity.HIGH
                )
                reason_bits = []
                if urgency_val in {"urgent", "critical", "high"}:
                    reason_bits.append(f"urgency={urgency_val}")
                if not assigned_to:
                    reason_bits.append("unassigned")
                item = ExceptionItem(
                    exception_id=f"exc:case:{case.case_id}",
                    category=ExceptionCategory.URGENT_UNASSIGNED_REQUEST,
                    severity=severity,
                    title=f"Case {case.case_id} requires staff triage",
                    summary=f"Household {household_label} ({', '.join(reason_bits)}, status={status_val}).",
                    owner=assigned_to,
                    age_hours=_age_hours(created_at, now),
                    detected_at=created_at,
                    updated_at=updated_at,
                    next_action="Assign caseworker and review household intake details.",
                    source=ExceptionSourceRef(
                        source_type="case",
                        source_id=case.case_id,
                        source_link=f"/api/v1/cases/{case.case_id}",
                    ),
                )
                exceptions.append(self._apply_override(item))

            if status_val in {"information_needed", "partially_fulfilled"}:
                age = _age_hours(updated_at, now)
                item = ExceptionItem(
                    exception_id=f"exc:followup:{case.case_id}",
                    category=ExceptionCategory.OVERDUE_FOLLOWUP,
                    severity=ExceptionSeverity.MEDIUM
                    if age < 48
                    else ExceptionSeverity.HIGH,
                    title=f"Follow-up pending for case {case.case_id}",
                    summary=f"Case is in '{status_val}' for household {household_label}.",
                    owner=assigned_to,
                    age_hours=age,
                    detected_at=updated_at,
                    updated_at=updated_at,
                    next_action="Contact household or complete remaining follow-up step.",
                    source=ExceptionSourceRef(
                        source_type="case",
                        source_id=case.case_id,
                        source_link=f"/api/v1/cases/{case.case_id}",
                    ),
                )
                exceptions.append(self._apply_override(item))

        return exceptions

    def _collect_inventory_exceptions(self, now: datetime) -> List[ExceptionItem]:
        if self._inventory is None:
            return []
        exceptions: List[ExceptionItem] = []
        for item in self._inventory.list_items():
            available = item.available
            if available <= item.min_threshold:
                severity = (
                    ExceptionSeverity.CRITICAL
                    if available <= 0
                    else ExceptionSeverity.HIGH
                )
                exc = ExceptionItem(
                    exception_id=f"exc:low_stock:{item.item_id}",
                    category=ExceptionCategory.LOW_STOCK,
                    severity=severity,
                    title=f"Low stock: {item.name} ({item.sku})",
                    summary=(
                        f"Available {available} {item.unit} <= threshold "
                        f"{item.min_threshold} {item.unit} at {item.location}."
                    ),
                    age_hours=_age_hours(item.updated_at, now),
                    detected_at=item.updated_at,
                    updated_at=item.updated_at,
                    next_action="Review reorder suggestion or allocate incoming donation.",
                    source=ExceptionSourceRef(
                        source_type="inventory_item",
                        source_id=item.item_id,
                        source_link="/ui/inventory",
                    ),
                )
                exceptions.append(self._apply_override(exc))
        return exceptions

    def _collect_food_safety_exceptions(
        self, brief_date: date, now: datetime
    ) -> List[ExceptionItem]:
        exceptions: List[ExceptionItem] = []
        near_expiry_cutoff = brief_date + timedelta(days=3)
        for lot in self._food_safety.list_lots():
            raw_state = getattr(lot, "effective_state", getattr(lot, "state", "available"))
            eff_state = (
                raw_state.value if hasattr(raw_state, "value") else str(raw_state)
            ).lower()
            raw_expiry = (
                getattr(lot, "expiration_date", None)
                or getattr(lot, "expiry_date", None)
                or getattr(lot, "best_by_date", None)
            )
            expiry: Optional[date] = None
            if isinstance(raw_expiry, datetime):
                expiry = raw_expiry.date()
            elif isinstance(raw_expiry, date):
                expiry = raw_expiry
            elif isinstance(raw_expiry, str) and raw_expiry:
                try:
                    expiry = date.fromisoformat(raw_expiry[:10])
                except ValueError:
                    expiry = None
            is_near_expiry = (
                expiry is not None
                and eff_state == "available"
                and expiry <= near_expiry_cutoff
            )
            if eff_state in {"held", "quarantined", "expired", "recalled"} or is_near_expiry:
                if eff_state == "recalled":
                    severity = ExceptionSeverity.CRITICAL
                    next_action = "Isolate recalled lot and verify distribution traceability."
                elif eff_state in {"expired", "held", "quarantined"}:
                    severity = ExceptionSeverity.HIGH
                    next_action = "Inspect quarantined/expired lot and record disposition."
                else:
                    severity = ExceptionSeverity.MEDIUM
                    next_action = "Prioritize FEFO distribution before expiration date."
                created_at = getattr(lot, "created_at", now) or now
                exc = ExceptionItem(
                    exception_id=f"exc:lot:{lot.lot_id}",
                    category=ExceptionCategory.EXPIRY_OR_HOLD,
                    severity=severity,
                    title=f"Food safety alert: {lot.item_name} ({lot.lot_id})",
                    summary=(
                        f"Lot state={eff_state}, expiry={expiry.isoformat() if expiry else 'unknown'}, "
                        f"location={lot.storage_location}."
                    ),
                    age_hours=_age_hours(created_at, now),
                    detected_at=created_at,
                    updated_at=now,
                    next_action=next_action,
                    source=ExceptionSourceRef(
                        source_type="food_safety_lot",
                        source_id=lot.lot_id,
                        source_link="/ui/food-safety",
                    ),
                )
                exceptions.append(self._apply_override(exc))
        return exceptions

    def _collect_volunteer_exceptions(
        self, brief_date: date, now: datetime
    ) -> List[ExceptionItem]:
        exceptions: List[ExceptionItem] = []
        roster = self._volunteers.get_daily_roster(roster_date=brief_date)
        for entry in roster.shifts:
            if entry.is_understaffed:
                shf = entry.shift
                shortage = entry.staffing_gap
                exc = ExceptionItem(
                    exception_id=f"exc:vol_gap:{shf.shift_id}",
                    category=ExceptionCategory.VOLUNTEER_GAP,
                    severity=ExceptionSeverity.HIGH
                    if entry.assigned_count == 0
                    else ExceptionSeverity.MEDIUM,
                    title=f"Understaffed shift: {shf.title} ({shf.shift_date.isoformat()})",
                    summary=(
                        f"{entry.assigned_count}/{entry.min_volunteers} minimum volunteers "
                        f"assigned (short by {shortage})."
                    ),
                    age_hours=0.0,
                    detected_at=now,
                    updated_at=now,
                    next_action="Contact available volunteers or reassign staff coverage.",
                    source=ExceptionSourceRef(
                        source_type="volunteer_shift",
                        source_id=shf.shift_id,
                        source_link=f"/ui/volunteers?roster_date={brief_date.isoformat()}",
                    ),
                )
                exceptions.append(self._apply_override(exc))
        return exceptions

    def _collect_failed_comm_exceptions(self, now: datetime) -> List[ExceptionItem]:
        exceptions: List[ExceptionItem] = []
        for rec in self._failed_comms.values():
            exc = ExceptionItem(
                exception_id=f"exc:failed_comm:{rec.comm_id}",
                category=ExceptionCategory.FAILED_COMMUNICATION,
                severity=ExceptionSeverity.MEDIUM,
                status=ExceptionStatus.RESOLVED
                if rec.resolved
                else ExceptionStatus.OPEN,
                title=f"Failed {rec.channel.upper()} delivery ({rec.recipient_ref})",
                summary=f"Delivery failed: {rec.reason}",
                age_hours=_age_hours(rec.occurred_at, now),
                detected_at=rec.occurred_at,
                updated_at=rec.occurred_at,
                next_action="Verify consent/contact preference and authorize retry or phone outreach.",
                source=ExceptionSourceRef(
                    source_type="communication_event",
                    source_id=rec.comm_id,
                    source_link=f"/api/v1/daily-ops/failed-communications/{rec.comm_id}",
                ),
            )
            exceptions.append(self._apply_override(exc))
        return exceptions

    def _build_advisory_ai_summary(
        self,
        brief_date: date,
        counts: DailyBriefCounts,
        exceptions: List[ExceptionItem],
    ) -> AdvisoryAISummary:
        """Build a strictly advisory summary grounded in deterministic counts and source IDs."""
        source_ids = [exc.source.source_id for exc in exceptions]
        summary_text = (
            f"[Advisory Summary — {brief_date.isoformat()}] "
            f"{counts.scheduled_distributions} scheduled distribution(s), "
            f"{counts.total_open_exceptions} open exception(s) "
            f"(urgent/unassigned={counts.urgent_unassigned_requests}, "
            f"low_stock={counts.low_stock_items}, "
            f"expiry/holds={counts.expiry_or_hold_lots}, "
            f"volunteer_gaps={counts.volunteer_gaps}, "
            f"overdue_followups={counts.overdue_followups}, "
            f"failed_comms={counts.failed_communications}). "
            "Deterministic counts and linked source records remain authoritative."
        )
        return AdvisoryAISummary(
            advisory_only=True,
            replaces_deterministic_counts=False,
            ai_enabled=True,
            summary_text=summary_text,
            referenced_source_ids=source_ids,
        )

    def build_daily_brief(
        self,
        *,
        brief_date: Optional[date] = None,
        include_resolved: bool = False,
        include_ai_summary: bool = False,
        category: Optional[ExceptionCategory] = None,
        severity: Optional[ExceptionSeverity] = None,
        owner: Optional[str] = None,
    ) -> DailyOperationsBrief:
        """Compile the deterministic daily operations brief and exception queue."""
        target_date = brief_date or _utc_now().date()
        now = _utc_now()

        scheduled = self._collect_scheduled_distributions(target_date)
        all_exceptions: List[ExceptionItem] = []
        all_exceptions.extend(self._collect_case_exceptions(now))
        all_exceptions.extend(self._collect_inventory_exceptions(now))
        all_exceptions.extend(self._collect_food_safety_exceptions(target_date, now))
        all_exceptions.extend(self._collect_volunteer_exceptions(target_date, now))
        all_exceptions.extend(self._collect_failed_comm_exceptions(now))

        open_exceptions = [
            e for e in all_exceptions if e.status != ExceptionStatus.RESOLVED
        ]
        counts = DailyBriefCounts(
            scheduled_distributions=len(scheduled),
            urgent_unassigned_requests=sum(
                1
                for e in open_exceptions
                if e.category == ExceptionCategory.URGENT_UNASSIGNED_REQUEST
            ),
            low_stock_items=sum(
                1
                for e in open_exceptions
                if e.category == ExceptionCategory.LOW_STOCK
            ),
            expiry_or_hold_lots=sum(
                1
                for e in open_exceptions
                if e.category == ExceptionCategory.EXPIRY_OR_HOLD
            ),
            volunteer_gaps=sum(
                1
                for e in open_exceptions
                if e.category == ExceptionCategory.VOLUNTEER_GAP
            ),
            overdue_followups=sum(
                1
                for e in open_exceptions
                if e.category == ExceptionCategory.OVERDUE_FOLLOWUP
            ),
            failed_communications=sum(
                1
                for e in open_exceptions
                if e.category == ExceptionCategory.FAILED_COMMUNICATION
            ),
            total_open_exceptions=len(open_exceptions),
        )

        filtered = (
            all_exceptions if include_resolved else list(open_exceptions)
        )
        if category is not None:
            filtered = [e for e in filtered if e.category == category]
        if severity is not None:
            filtered = [e for e in filtered if e.severity == severity]
        if owner is not None:
            filtered = [e for e in filtered if (e.owner or "") == owner]

        filtered.sort(key=lambda e: (_SEVERITY_RANK[e.severity], -e.age_hours, e.exception_id))

        ai_summary = (
            self._build_advisory_ai_summary(target_date, counts, filtered)
            if include_ai_summary
            else None
        )

        return DailyOperationsBrief(
            brief_date=target_date,
            generated_at=now,
            deterministic=True,
            counts=counts,
            scheduled_distributions=scheduled,
            exceptions=filtered,
            ai_summary=ai_summary,
        )

    def update_exception(
        self,
        exception_id: str,
        payload: ExceptionUpdateRequest,
        *,
        brief_date: Optional[date] = None,
    ) -> ExceptionItem:
        """Assign owner, update status, or set next action on an exception with audit logging."""
        self._require_authorized(payload.actor_role, "update exceptions")
        brief = self.build_daily_brief(brief_date=brief_date, include_resolved=True)
        target = next(
            (e for e in brief.exceptions if e.exception_id == exception_id), None
        )
        if target is None:
            raise DailyOpsError(
                f"Exception '{exception_id}' not found.", status_code=404
            )

        now = _utc_now()
        override = dict(self._exception_overrides.get(exception_id, {}))
        changes: List[str] = []

        if payload.owner is not None:
            override["owner"] = payload.owner.strip() or None
            changes.append(f"owner={override['owner']}")
        if payload.status is not None:
            override["status"] = payload.status
            changes.append(f"status={payload.status.value}")
        if payload.next_action is not None:
            override["next_action"] = payload.next_action.strip()
            changes.append("next_action updated")
        if payload.resolution_note is not None:
            override["resolution_note"] = payload.resolution_note.strip()
            changes.append("resolution_note updated")

        if not changes:
            raise DailyOpsError("No exception fields provided to update.", status_code=400)

        override["updated_at"] = now
        self._exception_overrides[exception_id] = override

        if (
            exception_id.startswith("exc:failed_comm:")
            and payload.status == ExceptionStatus.RESOLVED
        ):
            comm_id = exception_id.replace("exc:failed_comm:", "", 1)
            if comm_id in self._failed_comms:
                self._failed_comms[comm_id].resolved = True

        self._record_audit(
            exception_id=exception_id,
            action="exception_updated",
            actor=payload.actor.strip(),
            actor_role=payload.actor_role,
            detail="; ".join(changes),
        )
        return self._apply_override(target)

    def list_audit(
        self, exception_id: Optional[str] = None
    ) -> List[ExceptionAuditEntry]:
        if exception_id is None:
            return list(self._audit)
        return [a for a in self._audit if a.exception_id == exception_id]


daily_ops_service = DailyOperationsService()
