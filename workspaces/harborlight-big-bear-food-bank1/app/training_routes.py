"""FastAPI routes for PR QA-30 — Staff and Volunteer Training Management."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query, status

from app.training_models import (
    AdminTrainingReport,
    AssignmentCreate,
    AssignmentRecord,
    AttendanceCheckIn,
    AttendanceCheckOut,
    AttendanceRecord,
    CertificationCreate,
    CertificationRecord,
    OperationalRole,
    PersonType,
    PersonnelCreate,
    PersonnelPublicSummary,
    PersonnelReadinessView,
    ShiftCreate,
    ShiftRecord,
    TrainingCategory,
    TrainingDocumentRecord,
    TrainingDocumentUpload,
    TrainingRecord,
    TrainingRecordCreate,
    TrainingReminder,
    TrainingStatus,
    VolunteerHoursSummary,
)
from app.training_service import training_service

router = APIRouter(prefix="/api/v1/training", tags=["Staff & Volunteer Training"])

DOCUMENT_UPLOAD_ROLES = {"admin", "coordinator", "staff"}
ADMIN_REPORT_ROLES = {"admin", "coordinator"}


def _require_role(actor_role: str, allowed: set[str], action: str) -> str:
    normalized = actor_role.strip().lower()
    if normalized not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{actor_role}' is not authorized to {action}.",
        )
    return normalized


# --- Personnel ---


@router.post(
    "/personnel",
    response_model=PersonnelPublicSummary,
    status_code=status.HTTP_201_CREATED,
)
def create_personnel(payload: PersonnelCreate) -> PersonnelPublicSummary:
    return training_service.create_person(payload)


@router.get("/personnel", response_model=list[PersonnelPublicSummary])
def list_personnel(
    person_type: Optional[PersonType] = Query(default=None),
    role: Optional[OperationalRole] = Query(default=None),
    active_only: bool = Query(default=False),
) -> list[PersonnelPublicSummary]:
    return training_service.list_personnel(
        person_type=person_type, role=role, active_only=active_only
    )


@router.get("/personnel/{person_id}/readiness", response_model=PersonnelReadinessView)
def get_personnel_readiness(
    person_id: str,
    as_of: Optional[date] = Query(default=None),
) -> PersonnelReadinessView:
    try:
        return training_service.get_personnel_readiness(person_id, as_of=as_of)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


# --- Training Records ---


@router.post(
    "/records",
    response_model=TrainingRecord,
    status_code=status.HTTP_201_CREATED,
)
def create_training_record(payload: TrainingRecordCreate) -> TrainingRecord:
    try:
        return training_service.create_training_record(payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/records", response_model=list[TrainingRecord])
def list_training_records(
    person_id: Optional[str] = Query(default=None),
    category: Optional[TrainingCategory] = Query(default=None),
    record_status: Optional[TrainingStatus] = Query(default=None, alias="status"),
    as_of: Optional[date] = Query(default=None),
) -> list[TrainingRecord]:
    return training_service.list_training_records(
        person_id=person_id,
        category=category,
        status=record_status,
        as_of=as_of,
    )


# --- Certifications ---


@router.post(
    "/certifications",
    response_model=CertificationRecord,
    status_code=status.HTTP_201_CREATED,
)
def create_certification(payload: CertificationCreate) -> CertificationRecord:
    try:
        return training_service.create_certification(payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/certifications", response_model=list[CertificationRecord])
def list_certifications(
    person_id: Optional[str] = Query(default=None),
    as_of: Optional[date] = Query(default=None),
) -> list[CertificationRecord]:
    return training_service.list_certifications(person_id=person_id, as_of=as_of)


# --- Documentation Uploads ---


@router.post(
    "/records/{record_id}/documents",
    response_model=TrainingDocumentRecord,
    status_code=status.HTTP_201_CREATED,
)
def upload_training_document(
    record_id: str,
    payload: TrainingDocumentUpload,
    x_actor_role: str = Header(default="volunteer", alias="X-Actor-Role"),
    x_actor_id: str = Header(default="staff-user", alias="X-Actor-Id"),
) -> TrainingDocumentRecord:
    _require_role(x_actor_role, DOCUMENT_UPLOAD_ROLES, "upload training documentation")
    try:
        return training_service.upload_document(
            record_id, payload, uploaded_by=x_actor_id
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/records/{record_id}/documents", response_model=list[TrainingDocumentRecord])
def list_training_documents(record_id: str) -> list[TrainingDocumentRecord]:
    try:
        return training_service.list_documents(record_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


# --- Scheduling & Assignments ---


@router.post(
    "/shifts",
    response_model=ShiftRecord,
    status_code=status.HTTP_201_CREATED,
)
def create_shift(payload: ShiftCreate) -> ShiftRecord:
    try:
        return training_service.create_shift(payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/shifts", response_model=list[ShiftRecord])
def list_shifts(shift_date: Optional[date] = Query(default=None)) -> list[ShiftRecord]:
    return training_service.list_shifts(shift_date=shift_date)


@router.post(
    "/assignments",
    response_model=AssignmentRecord,
    status_code=status.HTTP_201_CREATED,
)
def create_assignment(payload: AssignmentCreate) -> AssignmentRecord:
    try:
        return training_service.create_assignment(payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/assignments", response_model=list[AssignmentRecord])
def list_assignments(
    shift_id: Optional[str] = Query(default=None),
    person_id: Optional[str] = Query(default=None),
) -> list[AssignmentRecord]:
    return training_service.list_assignments(shift_id=shift_id, person_id=person_id)


# --- Attendance & Volunteer Hours ---


@router.post(
    "/attendance/check-in",
    response_model=AttendanceRecord,
    status_code=status.HTTP_201_CREATED,
)
def attendance_check_in(payload: AttendanceCheckIn) -> AttendanceRecord:
    try:
        return training_service.check_in(payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/attendance/{attendance_id}/check-out",
    response_model=AttendanceRecord,
)
def attendance_check_out(
    attendance_id: str,
    payload: AttendanceCheckOut,
) -> AttendanceRecord:
    try:
        return training_service.check_out(attendance_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/attendance", response_model=list[AttendanceRecord])
def list_attendance(
    shift_id: Optional[str] = Query(default=None),
    person_id: Optional[str] = Query(default=None),
) -> list[AttendanceRecord]:
    return training_service.list_attendance(shift_id=shift_id, person_id=person_id)


@router.get("/hours", response_model=list[VolunteerHoursSummary])
def get_volunteer_hours(
    person_id: Optional[str] = Query(default=None),
) -> list[VolunteerHoursSummary]:
    return training_service.get_volunteer_hours(person_id=person_id)


# --- Reminders & Administrator Reports ---


@router.get("/reminders", response_model=list[TrainingReminder])
def get_training_reminders(
    as_of: Optional[date] = Query(default=None),
    expiring_within_days: int = Query(default=30, ge=1, le=365),
) -> list[TrainingReminder]:
    return training_service.get_training_reminders(
        as_of=as_of, expiring_within_days=expiring_within_days
    )


@router.get("/reports/admin", response_model=AdminTrainingReport)
def get_admin_report(
    as_of: Optional[date] = Query(default=None),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> AdminTrainingReport:
    _require_role(x_actor_role, ADMIN_REPORT_ROLES, "view administrator training reports")
    return training_service.get_admin_report(as_of=as_of)
