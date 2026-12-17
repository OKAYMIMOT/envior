"""Pydantic models for PR QA-30 — Staff and Volunteer Training Management."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class PersonType(str, Enum):
    STAFF = "staff"
    VOLUNTEER = "volunteer"


class OperationalRole(str, Enum):
    ADMIN = "admin"
    COORDINATOR = "coordinator"
    INTAKE_VOLUNTEER = "intake_volunteer"
    INVENTORY_SPECIALIST = "inventory_specialist"
    FOOD_SAFETY_LEAD = "food_safety_lead"
    DISTRIBUTION_VOLUNTEER = "distribution_volunteer"
    AUDITOR = "auditor"


class TrainingCategory(str, Enum):
    FOOD_SAFETY = "food_safety"
    CIVIL_RIGHTS = "civil_rights"
    INTAKE_PRIVACY = "intake_privacy"
    INVENTORY_FEFO = "inventory_fefo"
    SAFETY_EMERGENCY = "safety_emergency"
    ORIENTATION = "orientation"
    OTHER = "other"


class TrainingStatus(str, Enum):
    CURRENT = "current"
    EXPIRING_SOON = "expiring_soon"
    EXPIRED = "expired"
    NO_EXPIRATION = "no_expiration"


class AttendanceStatus(str, Enum):
    SCHEDULED = "scheduled"
    CHECKED_IN = "checked_in"
    COMPLETED = "completed"
    NO_SHOW = "no_show"
    EXCUSED = "excused"


# --- Personnel ---


class PersonnelCreate(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=120)
    person_type: PersonType
    role: OperationalRole
    active: bool = True
    # Optional restricted PII fields — never returned on operational status views
    email: Optional[str] = Field(default=None, max_length=160)
    phone: Optional[str] = Field(default=None, max_length=40)
    emergency_contact: Optional[str] = Field(default=None, max_length=160)


class PersonnelRecord(BaseModel):
    person_id: str
    display_name: str
    person_type: PersonType
    role: OperationalRole
    active: bool = True
    email: Optional[str] = None
    phone: Optional[str] = None
    emergency_contact: Optional[str] = None
    created_at: datetime


class PersonnelPublicSummary(BaseModel):
    """Privacy-minimized view: excludes email, phone, and emergency contact."""

    person_id: str
    display_name: str
    person_type: PersonType
    role: OperationalRole
    active: bool


# --- Training Records ---


class TrainingRecordCreate(BaseModel):
    person_id: str
    title: str = Field(..., min_length=1, max_length=160)
    category: TrainingCategory
    completion_date: date
    expiration_date: Optional[date] = None
    provider: Optional[str] = Field(default=None, max_length=120)
    acknowledged: bool = True
    notes: Optional[str] = Field(default=None, max_length=500)


class TrainingRecord(BaseModel):
    record_id: str
    person_id: str
    title: str
    category: TrainingCategory
    completion_date: date
    expiration_date: Optional[date] = None
    provider: Optional[str] = None
    acknowledged: bool = True
    notes: Optional[str] = None
    status: TrainingStatus
    created_at: datetime


# --- Certifications ---


class CertificationCreate(BaseModel):
    person_id: str
    name: str = Field(..., min_length=1, max_length=160)
    issuer: str = Field(..., min_length=1, max_length=120)
    certificate_number: Optional[str] = Field(default=None, max_length=80)
    issued_date: date
    expiration_date: Optional[date] = None
    category: TrainingCategory = TrainingCategory.FOOD_SAFETY


class CertificationRecord(BaseModel):
    certification_id: str
    person_id: str
    name: str
    issuer: str
    certificate_number: Optional[str] = None
    issued_date: date
    expiration_date: Optional[date] = None
    category: TrainingCategory
    status: TrainingStatus
    created_at: datetime


# --- Documentation Uploads ---


class TrainingDocumentUpload(BaseModel):
    filename: str = Field(..., min_length=1, max_length=200)
    content_type: str = Field(..., min_length=3, max_length=100)
    size_bytes: int = Field(..., gt=0, le=10 * 1024 * 1024)
    description: Optional[str] = Field(default=None, max_length=300)


class TrainingDocumentRecord(BaseModel):
    document_id: str
    record_id: str
    person_id: str
    filename: str
    content_type: str
    size_bytes: int
    description: Optional[str] = None
    uploaded_by: str
    uploaded_at: datetime


# --- Scheduling & Assignments ---


class ShiftCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=140)
    site_name: str = Field(default="Big Bear Main Pantry", min_length=1, max_length=120)
    shift_date: date
    start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    required_role: OperationalRole
    capacity: int = Field(default=4, ge=1, le=100)


class ShiftRecord(BaseModel):
    shift_id: str
    title: str
    site_name: str
    shift_date: date
    start_time: str
    end_time: str
    required_role: OperationalRole
    capacity: int
    assigned_count: int = 0
    created_at: datetime


class AssignmentCreate(BaseModel):
    shift_id: str
    person_id: str
    station: str = Field(default="General", min_length=1, max_length=100)


class AssignmentRecord(BaseModel):
    assignment_id: str
    shift_id: str
    person_id: str
    display_name: str
    role: OperationalRole
    station: str
    assigned_at: datetime


# --- Attendance & Volunteer Hours ---


class AttendanceCheckIn(BaseModel):
    shift_id: str
    person_id: str
    check_in_time: Optional[datetime] = None


class AttendanceCheckOut(BaseModel):
    check_out_time: Optional[datetime] = None
    hours_override: Optional[float] = Field(default=None, ge=0.0, le=24.0)
    status: AttendanceStatus = AttendanceStatus.COMPLETED


class AttendanceRecord(BaseModel):
    attendance_id: str
    shift_id: str
    person_id: str
    display_name: str
    status: AttendanceStatus
    check_in_time: Optional[datetime] = None
    check_out_time: Optional[datetime] = None
    hours_logged: float = 0.0


class VolunteerHoursSummary(BaseModel):
    person_id: str
    display_name: str
    person_type: PersonType
    role: OperationalRole
    completed_shifts: int
    total_hours: float


# --- Readiness, Reminders & Admin Reports ---


class TrainingReminder(BaseModel):
    person_id: str
    display_name: str
    role: OperationalRole
    reminder_type: str  # "expired" | "expiring_soon" | "missing_required"
    category: TrainingCategory
    title: str
    expiration_date: Optional[date] = None
    days_remaining: Optional[int] = None


class PersonnelReadinessView(BaseModel):
    """Privacy-minimized readiness view for authorized staff."""

    person: PersonnelPublicSummary
    required_categories: list[TrainingCategory]
    completed_categories: list[TrainingCategory]
    missing_categories: list[TrainingCategory]
    training_records: list[TrainingRecord]
    certifications: list[CertificationRecord]
    active_assignments: list[AssignmentRecord]
    total_hours: float
    is_ready: bool


class AdminTrainingReport(BaseModel):
    generated_at: datetime
    total_personnel: int
    active_staff: int
    active_volunteers: int
    ready_personnel_count: int
    readiness_rate_pct: float
    total_training_records: int
    expired_records_count: int
    expiring_soon_count: int
    total_certifications: int
    total_shifts: int
    total_assignments: int
    total_volunteer_hours: float
    reminders_count: int
    personnel_status: list[PersonnelPublicSummary]
