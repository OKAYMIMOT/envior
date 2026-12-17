"""API routes for PR QA-25 — Household and Walk-In Intake Improvements."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status

from app.models import (
    DuplicateCheckRequest,
    DuplicateCheckResponse,
    HouseholdCorrectionRequest,
    HouseholdCreate,
    HouseholdRecord,
    IntakeMethod,
    IntakeRequestCreate,
    IntakeRequestRecord,
    IntakeStatus,
    MissingInfoRequest,
    ResolveMissingInfoRequest,
    StaffReviewRequest,
    WalkInIntakeCreate,
)
from app.store import intake_store

router = APIRouter(prefix="/api/v1", tags=["intake"])


@router.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "module": "intake-qa-25"}


@router.post("/households/check-duplicates", response_model=DuplicateCheckResponse)
def check_duplicates(payload: DuplicateCheckRequest) -> DuplicateCheckResponse:
    matches = intake_store.find_duplicates(payload)
    return DuplicateCheckResponse(has_duplicates=bool(matches), matches=matches)


@router.get("/households", response_model=list[HouseholdRecord])
def lookup_households(
    q: Optional[str] = Query(default=None, description="Search by name, phone, email, zip, or ID"),
    zip_code: Optional[str] = Query(default=None, description="Filter by zip code"),
) -> list[HouseholdRecord]:
    return intake_store.lookup_households(q=q, zip_code=zip_code)


@router.post("/households", response_model=HouseholdRecord, status_code=status.HTTP_201_CREATED)
def create_household(payload: HouseholdCreate) -> HouseholdRecord:
    if not payload.allow_duplicate:
        matches = intake_store.find_duplicates(
            DuplicateCheckRequest(
                primary_contact_name=payload.primary_contact_name,
                phone=payload.phone,
                email=payload.email,
                zip_code=payload.zip_code,
            )
        )
        if matches:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": "Potential duplicate household detected. Confirm existing record or set allow_duplicate=true.",
                    "duplicates": [m.model_dump() for m in matches],
                },
            )
    return intake_store.create_household(payload)


@router.get("/households/{household_id}", response_model=HouseholdRecord)
def get_household(household_id: str) -> HouseholdRecord:
    hh = intake_store.get_household(household_id)
    if not hh:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Household not found")
    return hh


@router.patch("/households/{household_id}/correct", response_model=HouseholdRecord)
def correct_household(household_id: str, payload: HouseholdCorrectionRequest) -> HouseholdRecord:
    hh = intake_store.correct_household(household_id, payload)
    if not hh:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Household not found")
    return hh


@router.get("/households/{household_id}/requests", response_model=list[IntakeRequestRecord])
def household_request_history(household_id: str) -> list[IntakeRequestRecord]:
    if not intake_store.get_household(household_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Household not found")
    return intake_store.list_intake_requests(household_id=household_id)


@router.post("/intake/walk-in", status_code=status.HTTP_201_CREATED)
def walk_in_intake(payload: WalkInIntakeCreate) -> dict[str, object]:
    """Approved walk-in intake workflow (no ID or unnecessary documentation required)."""
    if payload.household_id:
        hh = intake_store.get_household(payload.household_id)
        if not hh:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Household not found")
    else:
        if not payload.allow_duplicate:
            matches = intake_store.find_duplicates(
                DuplicateCheckRequest(
                    primary_contact_name=payload.primary_contact_name,
                    phone=payload.phone,
                    email=payload.email,
                    zip_code=payload.zip_code,
                )
            )
            if matches:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "message": "Potential duplicate household detected during walk-in intake.",
                        "duplicates": [m.model_dump() for m in matches],
                    },
                )
        hh = intake_store.create_household(
            HouseholdCreate(
                primary_contact_name=payload.primary_contact_name or "",
                household_size=payload.household_size or 1,
                adults_count=payload.adults_count,
                children_count=payload.children_count,
                seniors_count=payload.seniors_count,
                phone=payload.phone,
                email=payload.email,
                zip_code=payload.zip_code,
                preferred_language=payload.preferred_language,
                dietary_notes=payload.dietary_notes,
                consent=payload.consent,
                allow_duplicate=payload.allow_duplicate,
            )
        )

    req = intake_store.create_intake_request(
        IntakeRequestCreate(
            household_id=hh.id,
            intake_method=IntakeMethod.WALK_IN,
            household_size_at_intake=payload.household_size or hh.household_size,
            notes=payload.notes,
            submitted_by=payload.submitted_by,
        )
    )
    assert req is not None
    return {"household": hh.model_dump(mode="json"), "intake_request": req.model_dump(mode="json")}


@router.post("/intake/requests", response_model=IntakeRequestRecord, status_code=status.HTTP_201_CREATED)
def create_intake_request(payload: IntakeRequestCreate) -> IntakeRequestRecord:
    req = intake_store.create_intake_request(payload)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Household not found")
    return req


@router.get("/intake/requests", response_model=list[IntakeRequestRecord])
def list_intake_requests(
    status_filter: Optional[IntakeStatus] = Query(default=None, alias="status"),
    method: Optional[IntakeMethod] = Query(default=None),
) -> list[IntakeRequestRecord]:
    return intake_store.list_intake_requests(status=status_filter, method=method)


@router.get("/intake/requests/{request_id}", response_model=IntakeRequestRecord)
def get_intake_request(request_id: str) -> IntakeRequestRecord:
    req = intake_store.get_intake_request(request_id)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Intake request not found")
    return req


@router.post("/intake/requests/{request_id}/review", response_model=IntakeRequestRecord)
def review_intake_request(request_id: str, payload: StaffReviewRequest) -> IntakeRequestRecord:
    req = intake_store.review_intake_request(request_id, payload)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Intake request not found")
    return req


@router.post("/intake/requests/{request_id}/request-info", response_model=IntakeRequestRecord)
def request_missing_info(request_id: str, payload: MissingInfoRequest) -> IntakeRequestRecord:
    req = intake_store.request_missing_info(request_id, payload)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Intake request not found")
    return req


@router.post("/intake/requests/{request_id}/resolve-info", response_model=IntakeRequestRecord)
def resolve_missing_info(request_id: str, payload: ResolveMissingInfoRequest) -> IntakeRequestRecord:
    req = intake_store.resolve_missing_info(request_id, payload)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Intake request not found")
    return req
