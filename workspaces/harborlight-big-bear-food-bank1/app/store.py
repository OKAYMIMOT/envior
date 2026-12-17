"""In-memory store and business logic for Household & Walk-In Intake (PR QA-25)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from app.models import (
    CorrectionEntry,
    DuplicateCheckRequest,
    DuplicateMatch,
    HouseholdCorrectionRequest,
    HouseholdCreate,
    HouseholdRecord,
    IntakeHistoryEvent,
    IntakeMethod,
    IntakeRequestCreate,
    IntakeRequestRecord,
    IntakeStatus,
    MissingInfoRequest,
    ResolveMissingInfoRequest,
    StaffReviewRequest,
)


def _normalize_phone(phone: Optional[str]) -> str:
    if not phone:
        return ""
    return re.sub(r"\D+", "", phone)


def _normalize_text(value: Optional[str]) -> str:
    if not value:
        return ""
    return " ".join(value.strip().lower().split())


class IntakeStore:
    """Thread-safe-enough in-memory store for households and intake requests."""

    def __init__(self) -> None:
        self._households: dict[str, HouseholdRecord] = {}
        self._requests: dict[str, IntakeRequestRecord] = {}
        self._hh_seq = 0
        self._req_seq = 0

    def reset(self) -> None:
        self._households.clear()
        self._requests.clear()
        self._hh_seq = 0
        self._req_seq = 0

    def _next_household_id(self) -> str:
        self._hh_seq += 1
        return f"HH-{self._hh_seq:04d}"

    def _next_request_id(self) -> str:
        self._req_seq += 1
        return f"INT-{self._req_seq:04d}"

    def find_duplicates(self, payload: DuplicateCheckRequest) -> list[DuplicateMatch]:
        norm_name = _normalize_text(payload.primary_contact_name)
        norm_phone = _normalize_phone(payload.phone)
        norm_email = _normalize_text(payload.email)
        norm_zip = _normalize_text(payload.zip_code)

        matches: list[DuplicateMatch] = []
        for hh in self._households.values():
            reasons: list[str] = []
            score = 0.0

            if norm_phone and norm_phone == _normalize_phone(hh.phone):
                reasons.append("exact_phone_match")
                score += 0.65

            if norm_email and norm_email == _normalize_text(hh.email):
                reasons.append("exact_email_match")
                score += 0.65

            hh_name = _normalize_text(hh.primary_contact_name)
            if norm_name and hh_name:
                if norm_name == hh_name:
                    reasons.append("exact_name_match")
                    score += 0.45
                    if norm_zip and norm_zip == _normalize_text(hh.zip_code):
                        reasons.append("same_zip_code")
                        score += 0.30
                elif norm_name in hh_name or hh_name in norm_name:
                    if norm_zip and norm_zip == _normalize_text(hh.zip_code):
                        reasons.append("partial_name_and_zip_match")
                        score += 0.50

            if reasons and score >= 0.45:
                matches.append(
                    DuplicateMatch(
                        household_id=hh.id,
                        primary_contact_name=hh.primary_contact_name,
                        household_size=hh.household_size,
                        match_score=round(min(score, 1.0), 2),
                        match_reasons=reasons,
                    )
                )

        matches.sort(key=lambda m: m.match_score, reverse=True)
        return matches

    def create_household(self, payload: HouseholdCreate) -> HouseholdRecord:
        now = datetime.now(timezone.utc)
        hh = HouseholdRecord(
            id=self._next_household_id(),
            primary_contact_name=payload.primary_contact_name.strip(),
            household_size=payload.household_size,
            adults_count=payload.adults_count,
            children_count=payload.children_count,
            seniors_count=payload.seniors_count,
            phone=payload.phone.strip() if payload.phone else None,
            email=payload.email.strip().lower() if payload.email else None,
            zip_code=payload.zip_code.strip() if payload.zip_code else None,
            preferred_language=payload.preferred_language.strip() or "en",
            dietary_notes=payload.dietary_notes.strip() if payload.dietary_notes else None,
            consent=payload.consent,
            created_at=now,
            updated_at=now,
        )
        self._households[hh.id] = hh
        return hh

    def get_household(self, household_id: str) -> Optional[HouseholdRecord]:
        return self._households.get(household_id)

    def lookup_households(
        self, q: Optional[str] = None, zip_code: Optional[str] = None
    ) -> list[HouseholdRecord]:
        results = list(self._households.values())
        if zip_code:
            nz = _normalize_text(zip_code)
            results = [h for h in results if _normalize_text(h.zip_code) == nz]
        if q:
            nq = _normalize_text(q)
            nq_digits = _normalize_phone(q)
            filtered: list[HouseholdRecord] = []
            for h in results:
                if (
                    nq in h.id.lower()
                    or nq in _normalize_text(h.primary_contact_name)
                    or (h.email and nq in h.email.lower())
                    or (h.zip_code and nq in h.zip_code.lower())
                    or (nq_digits and nq_digits in _normalize_phone(h.phone))
                ):
                    filtered.append(h)
            results = filtered
        return sorted(results, key=lambda h: h.created_at, reverse=True)

    def correct_household(
        self, household_id: str, payload: HouseholdCorrectionRequest
    ) -> Optional[HouseholdRecord]:
        hh = self._households.get(household_id)
        if not hh:
            return None

        update_fields = (
            "primary_contact_name",
            "household_size",
            "adults_count",
            "children_count",
            "seniors_count",
            "phone",
            "email",
            "zip_code",
            "preferred_language",
            "dietary_notes",
            "consent",
        )
        now = datetime.now(timezone.utc)
        for field in update_fields:
            new_val = getattr(payload, field)
            if new_val is not None:
                old_val = getattr(hh, field)
                if old_val != new_val:
                    hh.correction_history.append(
                        CorrectionEntry(
                            field=field,
                            old_value=old_val.model_dump() if hasattr(old_val, "model_dump") else old_val,
                            new_value=new_val.model_dump() if hasattr(new_val, "model_dump") else new_val,
                            reason=payload.reason,
                            corrected_by=payload.corrected_by,
                            corrected_at=now,
                        )
                    )
                    setattr(hh, field, new_val)

        hh.updated_at = now
        return hh

    def create_intake_request(self, payload: IntakeRequestCreate) -> Optional[IntakeRequestRecord]:
        hh = self._households.get(payload.household_id)
        if not hh:
            return None

        now = datetime.now(timezone.utc)
        size = payload.household_size_at_intake or hh.household_size
        initial_status = (
            IntakeStatus.PENDING_REVIEW
            if payload.intake_method == IntakeMethod.WALK_IN
            else IntakeStatus.SUBMITTED
        )
        req = IntakeRequestRecord(
            id=self._next_request_id(),
            household_id=hh.id,
            intake_method=payload.intake_method,
            status=initial_status,
            household_size_at_intake=size,
            notes=payload.notes,
            created_at=now,
            updated_at=now,
            history=[
                IntakeHistoryEvent(
                    action="created",
                    actor=payload.submitted_by,
                    status=initial_status,
                    note=f"Intake submitted via {payload.intake_method.value}",
                    timestamp=now,
                )
            ],
        )
        self._requests[req.id] = req
        return req

    def get_intake_request(self, request_id: str) -> Optional[IntakeRequestRecord]:
        return self._requests.get(request_id)

    def list_intake_requests(
        self,
        status: Optional[IntakeStatus] = None,
        method: Optional[IntakeMethod] = None,
        household_id: Optional[str] = None,
    ) -> list[IntakeRequestRecord]:
        items = list(self._requests.values())
        if status:
            items = [r for r in items if r.status == status]
        if method:
            items = [r for r in items if r.intake_method == method]
        if household_id:
            items = [r for r in items if r.household_id == household_id]
        return sorted(items, key=lambda r: r.created_at, reverse=True)

    def review_intake_request(
        self, request_id: str, payload: StaffReviewRequest
    ) -> Optional[IntakeRequestRecord]:
        req = self._requests.get(request_id)
        if not req:
            return None
        now = datetime.now(timezone.utc)
        req.status = payload.decision
        req.staff_reviewer = payload.reviewer
        req.review_notes = payload.review_notes
        req.updated_at = now
        req.history.append(
            IntakeHistoryEvent(
                action="staff_review",
                actor=payload.reviewer,
                status=payload.decision,
                note=payload.review_notes,
                timestamp=now,
            )
        )
        return req

    def request_missing_info(
        self, request_id: str, payload: MissingInfoRequest
    ) -> Optional[IntakeRequestRecord]:
        req = self._requests.get(request_id)
        if not req:
            return None
        now = datetime.now(timezone.utc)
        req.status = IntakeStatus.NEEDS_INFO
        req.missing_info_fields = list(payload.missing_fields)
        req.missing_info_note = payload.note
        req.updated_at = now
        req.history.append(
            IntakeHistoryEvent(
                action="missing_info_requested",
                actor=payload.requested_by,
                status=IntakeStatus.NEEDS_INFO,
                note=f"Missing: {', '.join(payload.missing_fields)} — {payload.note}",
                timestamp=now,
            )
        )
        return req

    def resolve_missing_info(
        self, request_id: str, payload: ResolveMissingInfoRequest
    ) -> Optional[IntakeRequestRecord]:
        req = self._requests.get(request_id)
        if not req:
            return None
        now = datetime.now(timezone.utc)
        req.status = IntakeStatus.PENDING_REVIEW
        req.missing_info_fields = []
        req.missing_info_note = None
        req.updated_at = now
        req.history.append(
            IntakeHistoryEvent(
                action="missing_info_resolved",
                actor=payload.resolved_by,
                status=IntakeStatus.PENDING_REVIEW,
                note=payload.resolution_note,
                timestamp=now,
            )
        )
        return req


intake_store = IntakeStore()
