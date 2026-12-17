"""FastAPI API routes for Lot, Expiration, Food Safety, and Recall (PR 1.7 — 6.4)."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.food_safety import (
    FoodSafetyError,
    InspectionCondition,
    LotState,
    food_safety_service,
)

router = APIRouter(prefix="/api/v1/food-safety", tags=["food-safety"])


class CreateLotRequest(BaseModel):
    sku: str = Field(..., min_length=1)
    item_name: str = Field(..., min_length=1)
    quantity: int = Field(..., ge=0)
    unit: str = Field(..., min_length=1)
    storage_location: str = Field(..., min_length=1)
    received_by: str = Field(..., min_length=1)
    batch_code: str | None = None
    best_by_date: date | None = None
    expiration_date: date | None = None
    source_ref: str | None = None
    initial_state: LotState = LotState.AVAILABLE
    as_of: date | None = None


class StateTransitionRequest(BaseModel):
    new_state: LotState
    actor: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
    as_of: date | None = None


class ExpirationSweepRequest(BaseModel):
    actor: str = Field(..., min_length=1)
    as_of: date | None = None


class ReserveLotRequest(BaseModel):
    quantity: int = Field(..., gt=0)
    reference_id: str = Field(..., min_length=1)
    actor: str = Field(..., min_length=1)
    household_ref: str | None = None
    as_of: date | None = None


class DistributeLotRequest(BaseModel):
    quantity: int = Field(..., gt=0)
    reference_id: str = Field(..., min_length=1)
    actor: str = Field(..., min_length=1)
    household_ref: str | None = None
    reservation_id: str | None = None
    as_of: date | None = None


class RecallSimulateRequest(BaseModel):
    lot_ids: list[str] | None = None
    batch_code: str | None = None
    sku: str | None = None


class RecallInitiateRequest(BaseModel):
    reason: str = Field(..., min_length=1)
    initiated_by: str = Field(..., min_length=1)
    lot_ids: list[str] | None = None
    batch_code: str | None = None
    sku: str | None = None
    notice_ref: str | None = None


class InspectionRequest(BaseModel):
    inspector: str = Field(..., min_length=1)
    condition: InspectionCondition
    passed: bool
    notes: str = ""
    temperature_c: float | None = None
    auto_hold_on_fail: bool = True


class TemperatureLogRequest(BaseModel):
    storage_location: str = Field(..., min_length=1)
    temperature_c: float
    recorded_by: str = Field(..., min_length=1)
    min_c: float | None = None
    max_c: float | None = None
    notes: str = ""


def _raise_http(exc: FoodSafetyError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/lots", status_code=201)
def create_lot(payload: CreateLotRequest) -> dict[str, Any]:
    try:
        lot = food_safety_service.create_lot(
            sku=payload.sku,
            item_name=payload.item_name,
            quantity=payload.quantity,
            unit=payload.unit,
            storage_location=payload.storage_location,
            received_by=payload.received_by,
            batch_code=payload.batch_code,
            best_by_date=payload.best_by_date,
            expiration_date=payload.expiration_date,
            source_ref=payload.source_ref,
            initial_state=payload.initial_state,
            as_of=payload.as_of,
        )
        return lot.to_dict(as_of=payload.as_of)
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.get("/lots")
def list_lots(
    sku: str | None = Query(default=None),
    state: LotState | None = Query(default=None),
    batch_code: str | None = Query(default=None),
    as_of: date | None = Query(default=None),
) -> dict[str, Any]:
    lots = food_safety_service.list_lots(sku=sku, state=state, batch_code=batch_code)
    return {
        "count": len(lots),
        "lots": [lot.to_dict(as_of=as_of) for lot in lots],
    }


@router.get("/lots/{lot_id}")
def get_lot(lot_id: str, as_of: date | None = Query(default=None)) -> dict[str, Any]:
    try:
        lot = food_safety_service.get_lot(lot_id)
        data = lot.to_dict(as_of=as_of)
        data["audit_log"] = [asdict(entry) for entry in lot.audit_log]
        return data
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.post("/lots/{lot_id}/state")
def transition_lot_state(lot_id: str, payload: StateTransitionRequest) -> dict[str, Any]:
    try:
        lot = food_safety_service.transition_lot_state(
            lot_id,
            new_state=payload.new_state,
            actor=payload.actor,
            reason=payload.reason,
            as_of=payload.as_of,
        )
        return lot.to_dict(as_of=payload.as_of)
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.post("/lots/sweep-expired")
def sweep_expired_lots(payload: ExpirationSweepRequest) -> dict[str, Any]:
    expired = food_safety_service.sweep_expired_lots(actor=payload.actor, as_of=payload.as_of)
    return {
        "expired_count": len(expired),
        "expired_lot_ids": [l.lot_id for l in expired],
    }


@router.get("/fefo")
def fefo_recommendations(
    sku: str = Query(..., min_length=1),
    quantity_needed: int = Query(..., gt=0),
    as_of: date | None = Query(default=None),
) -> dict[str, Any]:
    try:
        return food_safety_service.fefo_recommendations(
            sku=sku,
            quantity_needed=quantity_needed,
            as_of=as_of,
        )
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.post("/lots/{lot_id}/reserve", status_code=201)
def reserve_from_lot(lot_id: str, payload: ReserveLotRequest) -> dict[str, Any]:
    try:
        res = food_safety_service.reserve_from_lot(
            lot_id=lot_id,
            quantity=payload.quantity,
            reference_id=payload.reference_id,
            actor=payload.actor,
            household_ref=payload.household_ref,
            as_of=payload.as_of,
        )
        return asdict(res)
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.post("/lots/{lot_id}/distribute", status_code=201)
def distribute_from_lot(lot_id: str, payload: DistributeLotRequest) -> dict[str, Any]:
    try:
        dist = food_safety_service.distribute_from_lot(
            lot_id=lot_id,
            quantity=payload.quantity,
            reference_id=payload.reference_id,
            actor=payload.actor,
            household_ref=payload.household_ref,
            reservation_id=payload.reservation_id,
            as_of=payload.as_of,
        )
        return asdict(dist)
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.post("/recalls/simulate")
def simulate_recall(payload: RecallSimulateRequest) -> dict[str, Any]:
    try:
        return food_safety_service.simulate_recall(
            lot_ids=payload.lot_ids,
            batch_code=payload.batch_code,
            sku=payload.sku,
        )
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.post("/recalls", status_code=201)
def initiate_recall(payload: RecallInitiateRequest) -> dict[str, Any]:
    try:
        record = food_safety_service.initiate_recall(
            reason=payload.reason,
            initiated_by=payload.initiated_by,
            lot_ids=payload.lot_ids,
            batch_code=payload.batch_code,
            sku=payload.sku,
            notice_ref=payload.notice_ref,
        )
        return asdict(record)
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.get("/recalls")
def list_recalls() -> dict[str, Any]:
    recalls = food_safety_service.list_recalls()
    return {
        "count": len(recalls),
        "recalls": [asdict(r) for r in recalls],
    }


@router.post("/lots/{lot_id}/inspections", status_code=201)
def record_inspection(lot_id: str, payload: InspectionRequest) -> dict[str, Any]:
    try:
        rec = food_safety_service.record_inspection(
            lot_id=lot_id,
            inspector=payload.inspector,
            condition=payload.condition,
            passed=payload.passed,
            notes=payload.notes,
            temperature_c=payload.temperature_c,
            auto_hold_on_fail=payload.auto_hold_on_fail,
        )
        data = asdict(rec)
        data["condition"] = rec.condition.value
        return data
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.get("/inspections")
def list_inspections(lot_id: str | None = Query(default=None)) -> dict[str, Any]:
    items = food_safety_service.list_inspections(lot_id=lot_id)
    return {
        "count": len(items),
        "inspections": [{**asdict(i), "condition": i.condition.value} for i in items],
    }


@router.post("/temperature-logs", status_code=201)
def record_temperature_log(payload: TemperatureLogRequest) -> dict[str, Any]:
    log = food_safety_service.record_temperature_log(
        storage_location=payload.storage_location,
        temperature_c=payload.temperature_c,
        recorded_by=payload.recorded_by,
        min_c=payload.min_c,
        max_c=payload.max_c,
        notes=payload.notes,
    )
    return asdict(log)


@router.get("/temperature-logs")
def list_temperature_logs(storage_location: str | None = Query(default=None)) -> dict[str, Any]:
    logs = food_safety_service.list_temperature_logs(storage_location=storage_location)
    return {
        "count": len(logs),
        "temperature_logs": [asdict(t) for t in logs],
    }


class ReleaseReservationRequest(BaseModel):
    actor: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)


@router.post("/reservations/{reservation_id}/release")
def release_reservation(reservation_id: str, payload: ReleaseReservationRequest) -> dict[str, Any]:
    try:
        res = food_safety_service.release_reservation(
            reservation_id,
            actor=payload.actor,
            reason=payload.reason,
        )
        return asdict(res)
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.get("/expiring-soon")
def list_expiring_soon(
    within_days: int = Query(default=7, ge=0),
    as_of: date | None = Query(default=None),
) -> dict[str, Any]:
    try:
        return food_safety_service.list_expiring_soon(within_days=within_days, as_of=as_of)
    except FoodSafetyError as exc:
        _raise_http(exc)


@router.get("/lots/{lot_id}/traceability")
def get_lot_traceability(
    lot_id: str,
    as_of: date | None = Query(default=None),
) -> dict[str, Any]:
    try:
        return food_safety_service.get_lot_traceability(lot_id, as_of=as_of)
    except FoodSafetyError as exc:
        _raise_http(exc)
