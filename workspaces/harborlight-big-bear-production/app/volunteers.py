"""Volunteer scheduling, attendance, roster, and privacy-restricted directory (PR 1.10 / Roadmap 6.7)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class ActorRole(str, Enum):
    COORDINATOR = "coordinator"
    ADMIN = "admin"
    STAFF = "staff"
    VOLUNTEER = "volunteer"
    VIEWER = "viewer"


PRIVILEGED_ROLES = {ActorRole.COORDINATOR, ActorRole.ADMIN}


class ShiftStatus(str, Enum):
    SCHEDULED = "scheduled"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class AssignmentStatus(str, Enum):
    ASSIGNED = "assigned"
    CANCELLED = "cancelled"
    CHECKED_IN = "checked_in"
    COMPLETED = "completed"
    NO_SHOW = "no_show"


class VolunteerError(Exception):
    """Domain error with HTTP status code for volunteer operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class VolunteerAuditEntry(BaseModel):
    audit_id: str
    timestamp: str
    actor: str
    actor_role: ActorRole
    action: str
    target_type: str
    target_id: str
    detail: str


class VolunteerCreateRequest(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=120)
    contact_phone: Optional[str] = Field(default=None, max_length=40)
    contact_email: Optional[str] = Field(default=None, max_length=120)
    skills: List[str] = Field(default_factory=list)
    availability: List[str] = Field(default_factory=list)
    training_completed: List[str] = Field(default_factory=list)
    actor: str = Field(..., min_length=1, max_length=80)
    actor_role: ActorRole


class VolunteerRecord(BaseModel):
    volunteer_id: str
    display_name: str
    contact_phone: Optional[str] = None
    contact_email: Optional[str] = None
    contact_redacted: bool = False
    skills: List[str] = Field(default_factory=list)
    availability: List[str] = Field(default_factory=list)
    training_completed: List[str] = Field(default_factory=list)
    active: bool = True
    created_at: str


class ShiftCreateRequest(BaseModel):
    shift_date: date
    start_time: str = Field(..., min_length=4, max_length=10)
    end_time: str = Field(..., min_length=4, max_length=10)
    title: str = Field(..., min_length=1, max_length=120)
    required_role: str = Field(default="general", max_length=60)
    min_volunteers: int = Field(default=1, ge=1, le=100)
    capacity: int = Field(default=4, ge=1, le=100)
    location: str = Field(default="Big Bear Main Pantry", max_length=120)
    actor: str = Field(..., min_length=1, max_length=80)
    actor_role: ActorRole


class ShiftRecord(BaseModel):
    shift_id: str
    shift_date: date
    start_time: str
    end_time: str
    title: str
    required_role: str
    min_volunteers: int
    capacity: int
    location: str
    status: ShiftStatus = ShiftStatus.SCHEDULED
    created_at: str


class ShiftActionRequest(BaseModel):
    actor: str = Field(..., min_length=1, max_length=80)
    actor_role: ActorRole
    reason: str = Field(default="", max_length=300)


class AssignmentCreateRequest(BaseModel):
    volunteer_id: str = Field(..., min_length=1)
    actor: str = Field(..., min_length=1, max_length=80)
    actor_role: ActorRole
    notes: str = Field(default="", max_length=300)


class AssignmentRecord(BaseModel):
    assignment_id: str
    shift_id: str
    volunteer_id: str
    volunteer_name: str
    status: AssignmentStatus = AssignmentStatus.ASSIGNED
    check_in_at: Optional[str] = None
    check_out_at: Optional[str] = None
    hours_logged: float = 0.0
    notes: str = ""
    created_at: str


class AttendanceRequest(BaseModel):
    status: AssignmentStatus
    hours_logged: Optional[float] = Field(default=None, ge=0.0, le=24.0)
    actor: str = Field(..., min_length=1, max_length=80)
    actor_role: ActorRole
    notes: str = Field(default="", max_length=300)


class RosterShiftEntry(BaseModel):
    shift: ShiftRecord
    assigned_count: int
    capacity: int
    min_volunteers: int
    is_understaffed: bool
    staffing_gap: int
    assignments: List[AssignmentRecord]


class DailyRosterResponse(BaseModel):
    roster_date: date
    total_shifts: int
    understaffed_count: int
    understaffed_warnings: List[str]
    shifts: List[RosterShiftEntry]


class VolunteerHoursSummary(BaseModel):
    volunteer_id: str
    display_name: str
    completed_shifts: int
    no_shows: int
    total_hours: float


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class VolunteerService:
    """In-memory volunteer scheduling, attendance, roster, and audit service."""

    def __init__(self) -> None:
        self._volunteers: Dict[str, VolunteerRecord] = {}
        self._shifts: Dict[str, ShiftRecord] = {}
        self._assignments: Dict[str, AssignmentRecord] = {}
        self._audit: List[VolunteerAuditEntry] = []

    def reset(self) -> None:
        self._volunteers.clear()
        self._shifts.clear()
        self._assignments.clear()
        self._audit.clear()

    def _require_privileged(self, role: ActorRole, action: str) -> None:
        if role not in PRIVILEGED_ROLES:
            raise VolunteerError(
                f"Role '{role.value}' is not authorized to {action}. Coordinator or admin role required.",
                status_code=403,
            )

    def _record_audit(
        self,
        actor: str,
        actor_role: ActorRole,
        action: str,
        target_type: str,
        target_id: str,
        detail: str,
    ) -> None:
        self._audit.append(
            VolunteerAuditEntry(
                audit_id=f"vaud-{uuid4().hex[:8]}",
                timestamp=_now_iso(),
                actor=actor,
                actor_role=actor_role,
                action=action,
                target_type=target_type,
                target_id=target_id,
                detail=detail,
            )
        )

    def _redact_volunteer(self, vol: VolunteerRecord, viewer_role: ActorRole) -> VolunteerRecord:
        if viewer_role in PRIVILEGED_ROLES:
            return vol.model_copy(update={"contact_redacted": False})
        return vol.model_copy(
            update={
                "contact_phone": None,
                "contact_email": None,
                "contact_redacted": True,
            }
        )

    # --- Volunteer Profiles ---

    def create_volunteer(self, payload: VolunteerCreateRequest) -> VolunteerRecord:
        self._require_privileged(payload.actor_role, "create volunteer profiles")
        vol_id = f"vol-{uuid4().hex[:8]}"
        record = VolunteerRecord(
            volunteer_id=vol_id,
            display_name=payload.display_name.strip(),
            contact_phone=payload.contact_phone.strip() if payload.contact_phone else None,
            contact_email=payload.contact_email.strip() if payload.contact_email else None,
            contact_redacted=False,
            skills=[s.strip().lower() for s in payload.skills if s.strip()],
            availability=[a.strip() for a in payload.availability if a.strip()],
            training_completed=[t.strip() for t in payload.training_completed if t.strip()],
            active=True,
            created_at=_now_iso(),
        )
        self._volunteers[vol_id] = record
        self._record_audit(
            actor=payload.actor,
            actor_role=payload.actor_role,
            action="volunteer.created",
            target_type="volunteer",
            target_id=vol_id,
            detail=f"Created volunteer profile '{record.display_name}'",
        )
        return record

    def list_volunteers(
        self,
        viewer_role: ActorRole = ActorRole.VIEWER,
        skill: Optional[str] = None,
        active_only: bool = False,
    ) -> List[VolunteerRecord]:
        results: List[VolunteerRecord] = []
        skill_norm = skill.strip().lower() if skill else None
        for vol in self._volunteers.values():
            if active_only and not vol.active:
                continue
            if skill_norm and skill_norm not in vol.skills:
                continue
            results.append(self._redact_volunteer(vol, viewer_role))
        return results

    def get_volunteer(
        self, volunteer_id: str, viewer_role: ActorRole = ActorRole.VIEWER
    ) -> VolunteerRecord:
        vol = self._volunteers.get(volunteer_id)
        if not vol:
            raise VolunteerError(f"Volunteer '{volunteer_id}' not found.", status_code=404)
        return self._redact_volunteer(vol, viewer_role)

    # --- Shifts ---

    def create_shift(self, payload: ShiftCreateRequest) -> ShiftRecord:
        self._require_privileged(payload.actor_role, "create shifts")
        if payload.min_volunteers > payload.capacity:
            raise VolunteerError(
                "min_volunteers cannot exceed shift capacity.",
                status_code=422,
            )
        shift_id = f"shf-{uuid4().hex[:8]}"
        record = ShiftRecord(
            shift_id=shift_id,
            shift_date=payload.shift_date,
            start_time=payload.start_time.strip(),
            end_time=payload.end_time.strip(),
            title=payload.title.strip(),
            required_role=payload.required_role.strip().lower(),
            min_volunteers=payload.min_volunteers,
            capacity=payload.capacity,
            location=payload.location.strip(),
            status=ShiftStatus.SCHEDULED,
            created_at=_now_iso(),
        )
        self._shifts[shift_id] = record
        self._record_audit(
            actor=payload.actor,
            actor_role=payload.actor_role,
            action="shift.created",
            target_type="shift",
            target_id=shift_id,
            detail=f"Scheduled shift '{record.title}' on {record.shift_date} (min={record.min_volunteers}, cap={record.capacity})",
        )
        return record

    def list_shifts(self, shift_date: Optional[date] = None) -> List[ShiftRecord]:
        shifts = list(self._shifts.values())
        if shift_date is not None:
            shifts = [s for s in shifts if s.shift_date == shift_date]
        return sorted(shifts, key=lambda s: (s.shift_date, s.start_time))

    def get_shift(self, shift_id: str) -> ShiftRecord:
        shift = self._shifts.get(shift_id)
        if not shift:
            raise VolunteerError(f"Shift '{shift_id}' not found.", status_code=404)
        return shift

    def cancel_shift(self, shift_id: str, payload: ShiftActionRequest) -> ShiftRecord:
        self._require_privileged(payload.actor_role, "cancel shifts")
        shift = self.get_shift(shift_id)
        if shift.status == ShiftStatus.CANCELLED:
            raise VolunteerError(f"Shift '{shift_id}' is already cancelled.", status_code=409)
        shift.status = ShiftStatus.CANCELLED
        for asgn in self._assignments.values():
            if asgn.shift_id == shift_id and asgn.status == AssignmentStatus.ASSIGNED:
                asgn.status = AssignmentStatus.CANCELLED
        self._record_audit(
            actor=payload.actor,
            actor_role=payload.actor_role,
            action="shift.cancelled",
            target_type="shift",
            target_id=shift_id,
            detail=payload.reason or "Shift cancelled",
        )
        return shift

    # --- Assignments & Attendance ---

    def _active_assignments_for_shift(self, shift_id: str) -> List[AssignmentRecord]:
        return [
            a
            for a in self._assignments.values()
            if a.shift_id == shift_id
            and a.status in {AssignmentStatus.ASSIGNED, AssignmentStatus.CHECKED_IN, AssignmentStatus.COMPLETED}
        ]

    def assign_volunteer(self, shift_id: str, payload: AssignmentCreateRequest) -> AssignmentRecord:
        self._require_privileged(payload.actor_role, "assign volunteers to shifts")
        shift = self.get_shift(shift_id)
        if shift.status != ShiftStatus.SCHEDULED:
            raise VolunteerError(
                f"Cannot assign volunteer to shift '{shift_id}' in status '{shift.status.value}'.",
                status_code=409,
            )
        vol = self._volunteers.get(payload.volunteer_id)
        if not vol:
            raise VolunteerError(f"Volunteer '{payload.volunteer_id}' not found.", status_code=404)
        if not vol.active:
            raise VolunteerError(f"Volunteer '{payload.volunteer_id}' is inactive.", status_code=409)

        active = self._active_assignments_for_shift(shift_id)
        if any(a.volunteer_id == payload.volunteer_id for a in active):
            raise VolunteerError(
                f"Volunteer '{payload.volunteer_id}' is already assigned to shift '{shift_id}'.",
                status_code=409,
            )
        if len(active) >= shift.capacity:
            raise VolunteerError(
                f"Shift '{shift_id}' is at full capacity ({shift.capacity}).",
                status_code=409,
            )

        asgn_id = f"asgn-{uuid4().hex[:8]}"
        record = AssignmentRecord(
            assignment_id=asgn_id,
            shift_id=shift_id,
            volunteer_id=vol.volunteer_id,
            volunteer_name=vol.display_name,
            status=AssignmentStatus.ASSIGNED,
            notes=payload.notes.strip(),
            created_at=_now_iso(),
        )
        self._assignments[asgn_id] = record
        self._record_audit(
            actor=payload.actor,
            actor_role=payload.actor_role,
            action="assignment.created",
            target_type="assignment",
            target_id=asgn_id,
            detail=f"Assigned {vol.volunteer_id} to shift {shift_id}",
        )
        return record

    def cancel_assignment(self, assignment_id: str, payload: ShiftActionRequest) -> AssignmentRecord:
        self._require_privileged(payload.actor_role, "cancel volunteer assignments")
        asgn = self._assignments.get(assignment_id)
        if not asgn:
            raise VolunteerError(f"Assignment '{assignment_id}' not found.", status_code=404)
        if asgn.status == AssignmentStatus.CANCELLED:
            raise VolunteerError(f"Assignment '{assignment_id}' is already cancelled.", status_code=409)
        if asgn.status == AssignmentStatus.COMPLETED:
            raise VolunteerError("Cannot cancel a completed assignment.", status_code=409)
        asgn.status = AssignmentStatus.CANCELLED
        self._record_audit(
            actor=payload.actor,
            actor_role=payload.actor_role,
            action="assignment.cancelled",
            target_type="assignment",
            target_id=assignment_id,
            detail=payload.reason or f"Cancelled assignment for {asgn.volunteer_id}",
        )
        return asgn

    def record_attendance(self, assignment_id: str, payload: AttendanceRequest) -> AssignmentRecord:
        self._require_privileged(payload.actor_role, "record volunteer attendance")
        asgn = self._assignments.get(assignment_id)
        if not asgn:
            raise VolunteerError(f"Assignment '{assignment_id}' not found.", status_code=404)
        if asgn.status == AssignmentStatus.CANCELLED:
            raise VolunteerError("Cannot record attendance on a cancelled assignment.", status_code=409)

        now = _now_iso()
        if payload.status == AssignmentStatus.CHECKED_IN:
            asgn.status = AssignmentStatus.CHECKED_IN
            asgn.check_in_at = asgn.check_in_at or now
        elif payload.status == AssignmentStatus.COMPLETED:
            if payload.hours_logged is None or payload.hours_logged <= 0:
                raise VolunteerError(
                    "hours_logged must be greater than 0 when marking attendance completed.",
                    status_code=422,
                )
            asgn.status = AssignmentStatus.COMPLETED
            asgn.check_in_at = asgn.check_in_at or now
            asgn.check_out_at = now
            asgn.hours_logged = round(payload.hours_logged, 2)
        elif payload.status == AssignmentStatus.NO_SHOW:
            asgn.status = AssignmentStatus.NO_SHOW
            asgn.hours_logged = 0.0
        else:
            raise VolunteerError(
                f"Unsupported attendance transition status '{payload.status.value}'.",
                status_code=422,
            )

        if payload.notes.strip():
            asgn.notes = payload.notes.strip()

        self._record_audit(
            actor=payload.actor,
            actor_role=payload.actor_role,
            action="attendance.recorded",
            target_type="assignment",
            target_id=assignment_id,
            detail=f"Marked {asgn.volunteer_id} as {asgn.status.value} (hours={asgn.hours_logged})",
        )
        return asgn

    # --- Daily Roster, Understaffing Warnings, Hours & Audit ---

    def get_daily_roster(self, roster_date: date) -> DailyRosterResponse:
        day_shifts = self.list_shifts(shift_date=roster_date)
        entries: List[RosterShiftEntry] = []
        warnings: List[str] = []

        for shift in day_shifts:
            active_asgns = self._active_assignments_for_shift(shift.shift_id)
            assigned_count = len(active_asgns)
            is_understaffed = (
                shift.status == ShiftStatus.SCHEDULED and assigned_count < shift.min_volunteers
            )
            gap = max(0, shift.min_volunteers - assigned_count) if is_understaffed else 0
            if is_understaffed:
                warnings.append(
                    f"Understaffed shift '{shift.title}' ({shift.start_time}-{shift.end_time}): "
                    f"{assigned_count}/{shift.min_volunteers} minimum volunteers assigned (need {gap} more)."
                )
            entries.append(
                RosterShiftEntry(
                    shift=shift,
                    assigned_count=assigned_count,
                    capacity=shift.capacity,
                    min_volunteers=shift.min_volunteers,
                    is_understaffed=is_understaffed,
                    staffing_gap=gap,
                    assignments=active_asgns,
                )
            )

        return DailyRosterResponse(
            roster_date=roster_date,
            total_shifts=len(entries),
            understaffed_count=len(warnings),
            understaffed_warnings=warnings,
            shifts=entries,
        )

    def get_hours_summary(self) -> List[VolunteerHoursSummary]:
        summaries: List[VolunteerHoursSummary] = []
        for vol in self._volunteers.values():
            vol_asgns = [a for a in self._assignments.values() if a.volunteer_id == vol.volunteer_id]
            completed = [a for a in vol_asgns if a.status == AssignmentStatus.COMPLETED]
            no_shows = [a for a in vol_asgns if a.status == AssignmentStatus.NO_SHOW]
            total_hours = round(sum(a.hours_logged for a in completed), 2)
            summaries.append(
                VolunteerHoursSummary(
                    volunteer_id=vol.volunteer_id,
                    display_name=vol.display_name,
                    completed_shifts=len(completed),
                    no_shows=len(no_shows),
                    total_hours=total_hours,
                )
            )
        return summaries

    def list_audit(self) -> List[VolunteerAuditEntry]:
        return list(self._audit)


volunteer_service = VolunteerService()
