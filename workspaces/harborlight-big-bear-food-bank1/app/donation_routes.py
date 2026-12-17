"""FastAPI routes for Donor and Donation Management (PR QA-31)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.donation_models import (
    AcknowledgmentRequest,
    Donation,
    DonationCreate,
    DonationReceiveRequest,
    DonationReport,
    DonationSource,
    DonationStatus,
    DonationType,
    Donor,
    DonorAcknowledgment,
    DonorCreate,
    DonorType,
    DonorUpdate,
    InventoryConversionRequest,
)
from app.donation_service import DonationError, donation_service

router = APIRouter(prefix="/api/v1", tags=["donations"])


def _handle(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except DonationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


# ------------------------------------------------------------------
# Donor Endpoints (strictly separated from household records)
# ------------------------------------------------------------------


@router.post("/donors", response_model=Donor, status_code=201)
def create_donor(payload: DonorCreate) -> Donor:
    return _handle(donation_service.create_donor, payload)


@router.get("/donors", response_model=List[Donor])
def list_donors(
    donor_type: Optional[DonorType] = Query(default=None),
    authorized_for_reporting: Optional[bool] = Query(default=None),
) -> List[Donor]:
    return donation_service.list_donors(
        donor_type=donor_type,
        authorized_for_reporting=authorized_for_reporting,
    )


@router.get("/donors/{donor_id}", response_model=Donor)
def get_donor(donor_id: str) -> Donor:
    return _handle(donation_service.get_donor, donor_id)


@router.patch("/donors/{donor_id}", response_model=Donor)
def update_donor(donor_id: str, payload: DonorUpdate) -> Donor:
    return _handle(donation_service.update_donor, donor_id, payload)


@router.get("/donors/{donor_id}/history")
def get_donor_history(donor_id: str) -> Dict[str, Any]:
    return _handle(donation_service.get_donor_history, donor_id)


# ------------------------------------------------------------------
# Donation Endpoints
# ------------------------------------------------------------------


@router.post("/donations", response_model=Donation, status_code=201)
def create_donation(payload: DonationCreate) -> Donation:
    return _handle(donation_service.create_donation, payload)


@router.get("/donations", response_model=List[Donation])
def list_donations(
    donor_id: Optional[str] = Query(default=None),
    donation_type: Optional[DonationType] = Query(default=None),
    donation_source: Optional[DonationSource] = Query(default=None),
    status: Optional[DonationStatus] = Query(default=None),
) -> List[Donation]:
    return donation_service.list_donations(
        donor_id=donor_id,
        donation_type=donation_type,
        donation_source=donation_source,
        status=status,
    )


@router.get("/donations/report", response_model=DonationReport)
def get_donation_report() -> DonationReport:
    return donation_service.generate_report()


@router.get("/donations/{donation_id}", response_model=Donation)
def get_donation(donation_id: str) -> Donation:
    return _handle(donation_service.get_donation, donation_id)


@router.post("/donations/{donation_id}/receive", response_model=Donation)
def receive_donation(
    donation_id: str, payload: DonationReceiveRequest
) -> Donation:
    return _handle(donation_service.receive_donation, donation_id, payload)


@router.post("/donations/{donation_id}/convert-to-inventory", response_model=Donation)
def convert_donation_to_inventory(
    donation_id: str, payload: InventoryConversionRequest
) -> Donation:
    return _handle(donation_service.convert_to_inventory, donation_id, payload)


@router.post(
    "/donations/{donation_id}/acknowledgments",
    response_model=DonorAcknowledgment,
    status_code=201,
)
def issue_acknowledgment(
    donation_id: str, payload: AcknowledgmentRequest
) -> DonorAcknowledgment:
    return _handle(donation_service.issue_acknowledgment, donation_id, payload)


@router.get("/donations/{donation_id}/acknowledgments", response_model=List[DonorAcknowledgment])
def list_donation_acknowledgments(donation_id: str) -> List[DonorAcknowledgment]:
    _handle(donation_service.get_donation, donation_id)
    return donation_service.list_acknowledgments(donation_id=donation_id)
