"""FastAPI API routes for PR 1.34 — Phase 2: Inventory, food safety, and donations."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException

from app.phase2_inventory_safety_donations import (
    DonationPostingResult,
    LotReservationRecord,
    LotReservationRequest,
    LotStatusChangeRequest,
    MonetaryDonationRequest,
    Phase2Error,
    RecallSimulationRequest,
    ReceiveDonationAndPostRequest,
    phase2_service,
)


router = APIRouter(prefix="/api/v1/phase2", tags=["phase2-inventory-safety-donations"])


def _to_http_error(exc: Phase2Error) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/overview")
def phase2_overview() -> dict[str, Any]:
    return phase2_service.get_readiness_report()


@router.post("/donations/receive", response_model=DonationPostingResult, status_code=201)
def receive_donation_and_post(
    payload: ReceiveDonationAndPostRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> DonationPostingResult:
    try:
        return phase2_service.receive_donation_and_post(
            payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase2Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/inventory/fefo/{sku}")
def get_fefo_recommendations(sku: str) -> dict[str, Any]:
    lots = phase2_service.recommend_fefo_lots(sku)
    return {"sku": sku, "fefo_lots": lots, "count": len(lots)}


@router.post("/inventory/reserve", response_model=LotReservationRecord, status_code=201)
def reserve_stock(
    payload: LotReservationRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> LotReservationRecord:
    try:
        return phase2_service.reserve_stock(
            payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase2Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/lots/{lot_id}/state")
def update_lot_state(
    lot_id: str,
    payload: LotStatusChangeRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase2_service.update_lot_state(
            lot_id, payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase2Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/recalls/simulate")
def simulate_or_execute_recall(
    payload: RecallSimulationRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase2_service.simulate_or_execute_recall(
            payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase2Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/donations/monetary", status_code=201)
def record_monetary_donation(
    payload: MonetaryDonationRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase2_service.record_monetary_donation(
            payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase2Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/reconciliation")
def reconcile_ledger() -> dict[str, Any]:
    return phase2_service.reconcile_ledger()
