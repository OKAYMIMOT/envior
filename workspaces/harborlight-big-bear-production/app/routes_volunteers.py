"""FastAPI routes for Volunteer Scheduling, Attendance, and Roster (PR 1.10 / Roadmap 6.7)."""

from __future__ import annotations

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.volunteers import (
    ActorRole,
    AssignmentCreateRequest,
    AssignmentRecord,
    AttendanceRequest,
    DailyRosterResponse,
    ShiftActionRequest,
    ShiftCreateRequest,
    ShiftRecord,
    VolunteerAuditEntry,
    VolunteerCreateRequest,
    VolunteerError,
    VolunteerHoursSummary,
    VolunteerRecord,
    volunteer_service,
)

router = APIRouter(prefix="/api/v1/volunteers", tags=["volunteers"])


@router.post("", response_model=VolunteerRecord, status_code=201)
def create_volunteer(payload: VolunteerCreateRequest) -> VolunteerRecord:
    """Create a volunteer profile with minimal contact details, skills, and availability."""
    try:
        return volunteer_service.create_volunteer(payload)
    except VolunteerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("", response_model=List[VolunteerRecord])
def list_volunteers(
    viewer_role: ActorRole = Query(default=ActorRole.VIEWER),
    skill: Optional[str] = Query(default=None),
    active_only: bool = Query(default=False),
) -> List[VolunteerRecord]:
    """List volunteers with personal contact details restricted to coordinator/admin roles."""
    return volunteer_service.list_volunteers(
        viewer_role=viewer_role,
        skill=skill,
        active_only=active_only,
    )


@router.get("/roster", response_model=DailyRosterResponse)
def get_daily_roster(roster_date: date = Query(...)) -> DailyRosterResponse:
    """Return the daily volunteer roster and understaffed shift warnings."""
    return volunteer_service.get_daily_roster(roster_date=roster_date)


@router.get("/hours", response_model=List[VolunteerHoursSummary])
def get_hours_summary() -> List[VolunteerHoursSummary]:
    """Return logged volunteer hours and attendance summary."""
    return volunteer_service.get_hours_summary()


@router.get("/audit", response_model=List[VolunteerAuditEntry])
def list_volunteer_audit() -> List[VolunteerAuditEntry]:
    """Return the immutable volunteer scheduling and attendance audit log."""
    return volunteer_service.list_audit()


@router.post("/shifts", response_model=ShiftRecord, status_code=201)
def create_shift(payload: ShiftCreateRequest) -> ShiftRecord:
    """Create a volunteer shift with capacity and minimum staffing thresholds."""
    try:
        return volunteer_service.create_shift(payload)
    except VolunteerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/shifts", response_model=List[ShiftRecord])
def list_shifts(shift_date: Optional[date] = Query(default=None)) -> List[ShiftRecord]:
    """List scheduled shifts, optionally filtered by date."""
    return volunteer_service.list_shifts(shift_date=shift_date)


@router.post("/shifts/{shift_id}/cancel", response_model=ShiftRecord)
def cancel_shift(shift_id: str, payload: ShiftActionRequest) -> ShiftRecord:
    """Cancel a shift and its active assignments."""
    try:
        return volunteer_service.cancel_shift(shift_id, payload)
    except VolunteerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/shifts/{shift_id}/assignments", response_model=AssignmentRecord, status_code=201)
def assign_volunteer(shift_id: str, payload: AssignmentCreateRequest) -> AssignmentRecord:
    """Assign a volunteer to a shift with server-side capacity and duplicate checks."""
    try:
        return volunteer_service.assign_volunteer(shift_id, payload)
    except VolunteerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/assignments/{assignment_id}/cancel", response_model=AssignmentRecord)
def cancel_assignment(assignment_id: str, payload: ShiftActionRequest) -> AssignmentRecord:
    """Cancel a volunteer assignment, freeing shift capacity."""
    try:
        return volunteer_service.cancel_assignment(assignment_id, payload)
    except VolunteerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/assignments/{assignment_id}/attendance", response_model=AssignmentRecord)
def record_attendance(assignment_id: str, payload: AttendanceRequest) -> AssignmentRecord:
    """Record check-in, completion with logged hours, or no-show for an assignment."""
    try:
        return volunteer_service.record_attendance(assignment_id, payload)
    except VolunteerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/{volunteer_id}", response_model=VolunteerRecord)
def get_volunteer(
    volunteer_id: str,
    viewer_role: ActorRole = Query(default=ActorRole.VIEWER),
) -> VolunteerRecord:
    """Retrieve a single volunteer profile with role-based contact redaction."""
    try:
        return volunteer_service.get_volunteer(volunteer_id, viewer_role=viewer_role)
    except VolunteerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
