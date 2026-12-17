"""Service layer for PR QA-30 — Staff and Volunteer Training Management."""

from __future__ import annotations

import os
from datetime import date, datetime, timezone
from typing import Optional
from uuid import uuid4

from app.training_models import (
    AdminTrainingReport,
    AssignmentCreate,
    AssignmentRecord,
    AttendanceCheckIn,
    AttendanceCheckOut,
    AttendanceRecord,
    AttendanceStatus,
    CertificationCreate,
    CertificationRecord,
    OperationalRole,
    PersonType,
    PersonnelCreate,
    PersonnelPublicSummary,
    PersonnelReadinessView,
    PersonnelRecord,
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

# Role-based required training categories for operational readiness
ROLE_REQUIRED_TRAININGS: dict[OperationalRole, list[TrainingCategory]] = {
    OperationalRole.ADMIN: [TrainingCategory.ORIENTATION, TrainingCategory.CIVIL_RIGHTS],
    OperationalRole.COORDINATOR: [
        TrainingCategory.ORIENTATION,
        TrainingCategory.CIVIL_RIGHTS,
        TrainingCategory.FOOD_SAFETY,
    ],
    OperationalRole.INTAKE_VOLUNTEER: [
        TrainingCategory.ORIENTATION,
        TrainingCategory.CIVIL_RIGHTS,
        TrainingCategory.INTAKE_PRIVACY,
    ],
    OperationalRole.INVENTORY_SPECIALIST: [
        TrainingCategory.ORIENTATION,
        TrainingCategory.FOOD_SAFETY,
        TrainingCategory.INVENTORY_FEFO,
    ],
    OperationalRole.FOOD_SAFETY_LEAD: [
        TrainingCategory.ORIENTATION,
        TrainingCategory.FOOD_SAFETY,
        TrainingCategory.SAFETY_EMERGENCY,
    ],
    OperationalRole.DISTRIBUTION_VOLUNTEER: [
        TrainingCategory.ORIENTATION,
        TrainingCategory.FOOD_SAFETY,
    ],
    OperationalRole.AUDITOR: [TrainingCategory.ORIENTATION, TrainingCategory.CIVIL_RIGHTS],
}

ALLOWED_DOCUMENT_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "text/plain",
}


def compute_training_status(
    expiration_date: Optional[date],
    *,
    as_of: Optional[date] = None,
    expiring_within_days: int = 30,
) -> TrainingStatus:
    if expiration_date is None:
        return TrainingStatus.NO_EXPIRATION
    today = as_of or date.today()
    days_left = (expiration_date - today).days
    if days_left < 0:
        return TrainingStatus.EXPIRED
    if days_left <= expiring_within_days:
        return TrainingStatus.EXPIRING_SOON
    return TrainingStatus.CURRENT


def _to_public_summary(person: PersonnelRecord) -> PersonnelPublicSummary:
    return PersonnelPublicSummary(
        person_id=person.person_id,
        display_name=person.display_name,
        person_type=person.person_type,
        role=person.role,
        active=person.active,
    )


class TrainingService:
    """In-memory operational store for staff/volunteer training, shifts, and hours."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._personnel: dict[str, PersonnelRecord] = {}
        self._training_records: dict[str, TrainingRecord] = {}
        self._certifications: dict[str, CertificationRecord] = {}
        self._documents: dict[str, TrainingDocumentRecord] = {}
        self._shifts: dict[str, ShiftRecord] = {}
        self._assignments: dict[str, AssignmentRecord] = {}
        self._attendance: dict[str, AttendanceRecord] = {}

    # --- Personnel ---

    def create_person(self, payload: PersonnelCreate) -> PersonnelPublicSummary:
        person_id = f"per-{uuid4().hex[:8]}"
        record = PersonnelRecord(
            person_id=person_id,
            display_name=payload.display_name.strip(),
            person_type=payload.person_type,
            role=payload.role,
            active=payload.active,
            email=payload.email,
            phone=payload.phone,
            emergency_contact=payload.emergency_contact,
            created_at=datetime.now(timezone.utc),
        )
        self._personnel[person_id] = record
        return _to_public_summary(record)

    def list_personnel(
        self,
        *,
        person_type: Optional[PersonType] = None,
        role: Optional[OperationalRole] = None,
        active_only: bool = False,
    ) -> list[PersonnelPublicSummary]:
        results: list[PersonnelPublicSummary] = []
        for person in self._personnel.values():
            if person_type and person.person_type != person_type:
                continue
            if role and person.role != role:
                continue
            if active_only and not person.active:
                continue
            results.append(_to_public_summary(person))
        return results

    def _require_person(self, person_id: str) -> PersonnelRecord:
        person = self._personnel.get(person_id)
        if not person:
            raise KeyError(f"Personnel '{person_id}' not found")
        return person

    # --- Training Records ---

    def create_training_record(
        self,
        payload: TrainingRecordCreate,
        *,
        as_of: Optional[date] = None,
    ) -> TrainingRecord:
        self._require_person(payload.person_id)
        if payload.expiration_date and payload.expiration_date < payload.completion_date:
            raise ValueError("expiration_date cannot be earlier than completion_date")
        record_id = f"trn-{uuid4().hex[:8]}"
        status = compute_training_status(payload.expiration_date, as_of=as_of)
        record = TrainingRecord(
            record_id=record_id,
            person_id=payload.person_id,
            title=payload.title.strip(),
            category=payload.category,
            completion_date=payload.completion_date,
            expiration_date=payload.expiration_date,
            provider=payload.provider,
            acknowledged=payload.acknowledged,
            notes=payload.notes,
            status=status,
            created_at=datetime.now(timezone.utc),
        )
        self._training_records[record_id] = record
        return record

    def list_training_records(
        self,
        *,
        person_id: Optional[str] = None,
        category: Optional[TrainingCategory] = None,
        status: Optional[TrainingStatus] = None,
        as_of: Optional[date] = None,
    ) -> list[TrainingRecord]:
        results: list[TrainingRecord] = []
        for rec in self._training_records.values():
            refreshed = rec.model_copy(
                update={"status": compute_training_status(rec.expiration_date, as_of=as_of)}
            )
            if person_id and refreshed.person_id != person_id:
                continue
            if category and refreshed.category != category:
                continue
            if status and refreshed.status != status:
                continue
            results.append(refreshed)
        return results

    # --- Certifications ---

    def create_certification(
        self,
        payload: CertificationCreate,
        *,
        as_of: Optional[date] = None,
    ) -> CertificationRecord:
        self._require_person(payload.person_id)
        if payload.expiration_date and payload.expiration_date < payload.issued_date:
            raise ValueError("expiration_date cannot be earlier than issued_date")
        cert_id = f"crt-{uuid4().hex[:8]}"
        status = compute_training_status(payload.expiration_date, as_of=as_of)
        cert = CertificationRecord(
            certification_id=cert_id,
            person_id=payload.person_id,
            name=payload.name.strip(),
            issuer=payload.issuer.strip(),
            certificate_number=payload.certificate_number,
            issued_date=payload.issued_date,
            expiration_date=payload.expiration_date,
            category=payload.category,
            status=status,
            created_at=datetime.now(timezone.utc),
        )
        self._certifications[cert_id] = cert
        return cert

    def list_certifications(
        self,
        *,
        person_id: Optional[str] = None,
        as_of: Optional[date] = None,
    ) -> list[CertificationRecord]:
        results: list[CertificationRecord] = []
        for cert in self._certifications.values():
            refreshed = cert.model_copy(
                update={"status": compute_training_status(cert.expiration_date, as_of=as_of)}
            )
            if person_id and refreshed.person_id != person_id:
                continue
            results.append(refreshed)
        return results

    # --- Documentation Uploads ---

    def upload_document(
        self,
        record_id: str,
        payload: TrainingDocumentUpload,
        *,
        uploaded_by: str,
    ) -> TrainingDocumentRecord:
        record = self._training_records.get(record_id)
        if not record:
            raise KeyError(f"Training record '{record_id}' not found")
        if payload.content_type not in ALLOWED_DOCUMENT_TYPES:
            raise ValueError(
                f"Unsupported content_type '{payload.content_type}'. Allowed: {sorted(ALLOWED_DOCUMENT_TYPES)}"
            )
        safe_name = os.path.basename(payload.filename.strip())
        if not safe_name or safe_name in {".", ".."}:
            raise ValueError("Invalid filename")
        doc_id = f"doc-{uuid4().hex[:8]}"
        doc = TrainingDocumentRecord(
            document_id=doc_id,
            record_id=record_id,
            person_id=record.person_id,
            filename=safe_name,
            content_type=payload.content_type,
            size_bytes=payload.size_bytes,
            description=payload.description,
            uploaded_by=uploaded_by,
            uploaded_at=datetime.now(timezone.utc),
        )
        self._documents[doc_id] = doc
        return doc

    def list_documents(self, record_id: str) -> list[TrainingDocumentRecord]:
        if record_id not in self._training_records:
            raise KeyError(f"Training record '{record_id}' not found")
        return [d for d in self._documents.values() if d.record_id == record_id]

    # --- Scheduling & Assignments ---

    def create_shift(self, payload: ShiftCreate) -> ShiftRecord:
        if payload.end_time <= payload.start_time:
            raise ValueError("end_time must be after start_time")
        shift_id = f"shf-{uuid4().hex[:8]}"
        shift = ShiftRecord(
            shift_id=shift_id,
            title=payload.title.strip(),
            site_name=payload.site_name.strip(),
            shift_date=payload.shift_date,
            start_time=payload.start_time,
            end_time=payload.end_time,
            required_role=payload.required_role,
            capacity=payload.capacity,
            assigned_count=0,
            created_at=datetime.now(timezone.utc),
        )
        self._shifts[shift_id] = shift
        return shift

    def list_shifts(self, *, shift_date: Optional[date] = None) -> list[ShiftRecord]:
        results: list[ShiftRecord] = []
        for shift in self._shifts.values():
            if shift_date and shift.shift_date != shift_date:
                continue
            results.append(shift)
        return sorted(results, key=lambda s: (s.shift_date, s.start_time))

    def create_assignment(self, payload: AssignmentCreate) -> AssignmentRecord:
        shift = self._shifts.get(payload.shift_id)
        if not shift:
            raise KeyError(f"Shift '{payload.shift_id}' not found")
        person = self._require_person(payload.person_id)
        if not person.active:
            raise ValueError(f"Personnel '{payload.person_id}' is inactive")
        for existing in self._assignments.values():
            if existing.shift_id == payload.shift_id and existing.person_id == payload.person_id:
                raise ValueError("Person is already assigned to this shift")
        if shift.assigned_count >= shift.capacity:
            raise ValueError(f"Shift '{payload.shift_id}' is at capacity ({shift.capacity})")

        assignment_id = f"asg-{uuid4().hex[:8]}"
        assignment = AssignmentRecord(
            assignment_id=assignment_id,
            shift_id=payload.shift_id,
            person_id=payload.person_id,
            display_name=person.display_name,
            role=person.role,
            station=payload.station.strip(),
            assigned_at=datetime.now(timezone.utc),
        )
        self._assignments[assignment_id] = assignment
        self._shifts[payload.shift_id] = shift.model_copy(
            update={"assigned_count": shift.assigned_count + 1}
        )
        return assignment

    def list_assignments(
        self,
        *,
        shift_id: Optional[str] = None,
        person_id: Optional[str] = None,
    ) -> list[AssignmentRecord]:
        results: list[AssignmentRecord] = []
        for asg in self._assignments.values():
            if shift_id and asg.shift_id != shift_id:
                continue
            if person_id and asg.person_id != person_id:
                continue
            results.append(asg)
        return results

    # --- Attendance & Volunteer Hours ---

    def check_in(self, payload: AttendanceCheckIn) -> AttendanceRecord:
        if payload.shift_id not in self._shifts:
            raise KeyError(f"Shift '{payload.shift_id}' not found")
        person = self._require_person(payload.person_id)
        attendance_id = f"att-{uuid4().hex[:8]}"
        now = payload.check_in_time or datetime.now(timezone.utc)
        rec = AttendanceRecord(
            attendance_id=attendance_id,
            shift_id=payload.shift_id,
            person_id=payload.person_id,
            display_name=person.display_name,
            status=AttendanceStatus.CHECKED_IN,
            check_in_time=now,
            check_out_time=None,
            hours_logged=0.0,
        )
        self._attendance[attendance_id] = rec
        return rec

    def check_out(
        self,
        attendance_id: str,
        payload: AttendanceCheckOut,
    ) -> AttendanceRecord:
        rec = self._attendance.get(attendance_id)
        if not rec:
            raise KeyError(f"Attendance record '{attendance_id}' not found")
        out_time = payload.check_out_time or datetime.now(timezone.utc)
        if payload.hours_override is not None:
            hours = round(payload.hours_override, 2)
        elif rec.check_in_time is not None:
            delta_seconds = (out_time - rec.check_in_time).total_seconds()
            if delta_seconds < 0:
                raise ValueError("check_out_time cannot be earlier than check_in_time")
            hours = round(delta_seconds / 3600.0, 2)
        else:
            hours = 0.0

        updated = rec.model_copy(
            update={
                "status": payload.status,
                "check_out_time": out_time,
                "hours_logged": hours,
            }
        )
        self._attendance[attendance_id] = updated
        return updated

    def list_attendance(
        self,
        *,
        shift_id: Optional[str] = None,
        person_id: Optional[str] = None,
    ) -> list[AttendanceRecord]:
        results: list[AttendanceRecord] = []
        for rec in self._attendance.values():
            if shift_id and rec.shift_id != shift_id:
                continue
            if person_id and rec.person_id != person_id:
                continue
            results.append(rec)
        return results

    def get_volunteer_hours(
        self,
        *,
        person_id: Optional[str] = None,
    ) -> list[VolunteerHoursSummary]:
        summaries: list[VolunteerHoursSummary] = []
        for person in self._personnel.values():
            if person_id and person.person_id != person_id:
                continue
            records = [
                a
                for a in self._attendance.values()
                if a.person_id == person.person_id and a.status == AttendanceStatus.COMPLETED
            ]
            total_hours = round(sum(a.hours_logged for a in records), 2)
            summaries.append(
                VolunteerHoursSummary(
                    person_id=person.person_id,
                    display_name=person.display_name,
                    person_type=person.person_type,
                    role=person.role,
                    completed_shifts=len(records),
                    total_hours=total_hours,
                )
            )
        return summaries

    # --- Readiness, Reminders & Admin Reports ---

    def get_personnel_readiness(
        self,
        person_id: str,
        *,
        as_of: Optional[date] = None,
    ) -> PersonnelReadinessView:
        person = self._require_person(person_id)
        required = ROLE_REQUIRED_TRAININGS.get(person.role, [TrainingCategory.ORIENTATION])
        records = self.list_training_records(person_id=person_id, as_of=as_of)
        certs = self.list_certifications(person_id=person_id, as_of=as_of)
        assignments = self.list_assignments(person_id=person_id)

        valid_categories: set[TrainingCategory] = set()
        for rec in records:
            if rec.status != TrainingStatus.EXPIRED:
                valid_categories.add(rec.category)
        for cert in certs:
            if cert.status != TrainingStatus.EXPIRED:
                valid_categories.add(cert.category)

        missing = [cat for cat in required if cat not in valid_categories]
        hours_list = self.get_volunteer_hours(person_id=person_id)
        total_hours = hours_list[0].total_hours if hours_list else 0.0

        return PersonnelReadinessView(
            person=_to_public_summary(person),
            required_categories=required,
            completed_categories=sorted(valid_categories, key=lambda c: c.value),
            missing_categories=missing,
            training_records=records,
            certifications=certs,
            active_assignments=assignments,
            total_hours=total_hours,
            is_ready=person.active and len(missing) == 0,
        )

    def get_training_reminders(
        self,
        *,
        as_of: Optional[date] = None,
        expiring_within_days: int = 30,
    ) -> list[TrainingReminder]:
        today = as_of or date.today()
        reminders: list[TrainingReminder] = []

        for person in self._personnel.values():
            if not person.active:
                continue
            records = self.list_training_records(person_id=person.person_id, as_of=today)
            valid_categories: set[TrainingCategory] = set()

            for rec in records:
                status = compute_training_status(
                    rec.expiration_date,
                    as_of=today,
                    expiring_within_days=expiring_within_days,
                )
                if status == TrainingStatus.EXPIRED:
                    days_rem = (rec.expiration_date - today).days if rec.expiration_date else None
                    reminders.append(
                        TrainingReminder(
                            person_id=person.person_id,
                            display_name=person.display_name,
                            role=person.role,
                            reminder_type="expired",
                            category=rec.category,
                            title=rec.title,
                            expiration_date=rec.expiration_date,
                            days_remaining=days_rem,
                        )
                    )
                elif status == TrainingStatus.EXPIRING_SOON:
                    valid_categories.add(rec.category)
                    days_rem = (rec.expiration_date - today).days if rec.expiration_date else None
                    reminders.append(
                        TrainingReminder(
                            person_id=person.person_id,
                            display_name=person.display_name,
                            role=person.role,
                            reminder_type="expiring_soon",
                            category=rec.category,
                            title=rec.title,
                            expiration_date=rec.expiration_date,
                            days_remaining=days_rem,
                        )
                    )
                else:
                    valid_categories.add(rec.category)

            certs = self.list_certifications(person_id=person.person_id, as_of=today)
            for cert in certs:
                if cert.status != TrainingStatus.EXPIRED:
                    valid_categories.add(cert.category)

            required = ROLE_REQUIRED_TRAININGS.get(person.role, [TrainingCategory.ORIENTATION])
            for req_cat in required:
                if req_cat not in valid_categories:
                    reminders.append(
                        TrainingReminder(
                            person_id=person.person_id,
                            display_name=person.display_name,
                            role=person.role,
                            reminder_type="missing_required",
                            category=req_cat,
                            title=f"Required training: {req_cat.value.replace('_', ' ').title()}",
                            expiration_date=None,
                            days_remaining=None,
                        )
                    )

        return reminders

    def get_admin_report(self, *, as_of: Optional[date] = None) -> AdminTrainingReport:
        today = as_of or date.today()
        all_people = list(self._personnel.values())
        active_staff = sum(
            1 for p in all_people if p.active and p.person_type == PersonType.STAFF
        )
        active_volunteers = sum(
            1 for p in all_people if p.active and p.person_type == PersonType.VOLUNTEER
        )

        ready_count = 0
        for p in all_people:
            if self.get_personnel_readiness(p.person_id, as_of=today).is_ready:
                ready_count += 1

        total_personnel = len(all_people)
        readiness_rate = round((ready_count / total_personnel) * 100.0, 1) if total_personnel else 0.0

        all_records = self.list_training_records(as_of=today)
        expired_count = sum(1 for r in all_records if r.status == TrainingStatus.EXPIRED)
        expiring_count = sum(1 for r in all_records if r.status == TrainingStatus.EXPIRING_SOON)
        reminders = self.get_training_reminders(as_of=today)

        total_hours = round(
            sum(
                a.hours_logged
                for a in self._attendance.values()
                if a.status == AttendanceStatus.COMPLETED
            ),
            2,
        )

        return AdminTrainingReport(
            generated_at=datetime.now(timezone.utc),
            total_personnel=total_personnel,
            active_staff=active_staff,
            active_volunteers=active_volunteers,
            ready_personnel_count=ready_count,
            readiness_rate_pct=readiness_rate,
            total_training_records=len(all_records),
            expired_records_count=expired_count,
            expiring_soon_count=expiring_count,
            total_certifications=len(self._certifications),
            total_shifts=len(self._shifts),
            total_assignments=len(self._assignments),
            total_volunteer_hours=total_hours,
            reminders_count=len(reminders),
            personnel_status=[_to_public_summary(p) for p in all_people],
        )


training_service = TrainingService()
