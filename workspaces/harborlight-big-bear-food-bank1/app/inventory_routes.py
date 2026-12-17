"""FastAPI routes for Advanced Food Inventory and Traceability (PR QA-26)."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.inventory_models import (
    AdjustmentRequest,
    AllocationRequest,
    AllocationResult,
    DamageRequest,
    InventoryLotCreate,
    InventoryLotResponse,
    ItemCategory,
    LotStatus,
    MovementType,
    QuarantineOrRecallRequest,
    ReconcileRequest,
    Reservation,
    ReservationRequest,
    StockCountRecord,
    StockCountRequest,
    StockMovement,
    TransferRequest,
)
from app.inventory_service import InventoryError, inventory_service

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])


def _handle(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except InventoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/lots", response_model=InventoryLotResponse, status_code=201)
def receive_lot(payload: InventoryLotCreate) -> InventoryLotResponse:
    lot = _handle(inventory_service.receive_lot, payload)
    return InventoryLotResponse.from_lot(lot)


@router.get("/lots", response_model=List[InventoryLotResponse])
def list_lots(
    sku: Optional[str] = Query(default=None),
    category: Optional[ItemCategory] = Query(default=None),
    storage_location: Optional[str] = Query(default=None),
    status: Optional[LotStatus] = Query(default=None),
    include_depleted: bool = Query(default=True),
) -> List[InventoryLotResponse]:
    lots = inventory_service.list_lots(
        sku=sku,
        category=category,
        storage_location=storage_location,
        status=status,
        include_depleted=include_depleted,
    )
    return [InventoryLotResponse.from_lot(lot) for lot in lots]


@router.get("/lots/{lot_id}", response_model=InventoryLotResponse)
def get_lot(lot_id: str) -> InventoryLotResponse:
    lot = _handle(inventory_service.get_lot, lot_id)
    return InventoryLotResponse.from_lot(lot)


@router.post("/lots/{lot_id}/adjust", response_model=InventoryLotResponse)
def adjust_lot(lot_id: str, payload: AdjustmentRequest) -> InventoryLotResponse:
    lot = _handle(inventory_service.adjust_lot, lot_id, payload)
    return InventoryLotResponse.from_lot(lot)


@router.post("/lots/{lot_id}/damage", response_model=InventoryLotResponse)
def record_damage(lot_id: str, payload: DamageRequest) -> InventoryLotResponse:
    lot = _handle(inventory_service.record_damage, lot_id, payload)
    return InventoryLotResponse.from_lot(lot)


@router.post("/lots/{lot_id}/transfer")
def transfer_stock(lot_id: str, payload: TransferRequest) -> Dict[str, Any]:
    source, dest = _handle(inventory_service.transfer_stock, lot_id, payload)
    return {
        "source_lot": InventoryLotResponse.from_lot(source),
        "destination_lot": InventoryLotResponse.from_lot(dest),
    }


@router.post("/lots/{lot_id}/quarantine", response_model=InventoryLotResponse)
def quarantine_lot(lot_id: str, payload: QuarantineOrRecallRequest) -> InventoryLotResponse:
    lot = _handle(inventory_service.quarantine_lot, lot_id, payload)
    return InventoryLotResponse.from_lot(lot)


@router.post("/lots/{lot_id}/recall", response_model=InventoryLotResponse)
def recall_lot(lot_id: str, payload: QuarantineOrRecallRequest) -> InventoryLotResponse:
    lot = _handle(inventory_service.recall_lot, lot_id, payload)
    return InventoryLotResponse.from_lot(lot)


@router.get("/fefo/{sku}", response_model=List[InventoryLotResponse])
def get_fefo_eligible(
    sku: str,
    as_of_date: Optional[date] = Query(default=None),
) -> List[InventoryLotResponse]:
    lots = inventory_service.get_fefo_eligible(sku=sku, as_of_date=as_of_date)
    return [InventoryLotResponse.from_lot(lot) for lot in lots]


@router.post("/reservations", response_model=Reservation, status_code=201)
def create_reservation(payload: ReservationRequest) -> Reservation:
    return _handle(inventory_service.create_reservation, payload)


@router.post("/reservations/{reservation_id}/release", response_model=Reservation)
def release_reservation(
    reservation_id: str,
    actor: str = Query(default="staff"),
    reason: str = Query(default="Reservation released"),
) -> Reservation:
    return _handle(inventory_service.release_reservation, reservation_id, actor, reason)


@router.post("/reservations/{reservation_id}/allocate", response_model=AllocationResult)
def allocate_from_reservation(
    reservation_id: str,
    actor: str = Query(default="staff"),
) -> AllocationResult:
    return _handle(inventory_service.allocate_from_reservation, reservation_id, actor)


@router.post("/allocations", response_model=AllocationResult, status_code=201)
def allocate_fefo(payload: AllocationRequest) -> AllocationResult:
    return _handle(inventory_service.allocate_fefo, payload)


@router.post("/stock-counts", response_model=StockCountRecord, status_code=201)
def record_stock_count(payload: StockCountRequest) -> StockCountRecord:
    return _handle(inventory_service.record_stock_count, payload)


@router.post("/stock-counts/{count_id}/reconcile", response_model=StockCountRecord)
def reconcile_stock_count(count_id: str, payload: ReconcileRequest) -> StockCountRecord:
    return _handle(inventory_service.reconcile_stock_count, count_id, payload)


@router.get("/history", response_model=List[StockMovement])
def get_history(
    lot_id: Optional[str] = Query(default=None),
    sku: Optional[str] = Query(default=None),
    movement_type: Optional[MovementType] = Query(default=None),
) -> List[StockMovement]:
    return inventory_service.get_history(lot_id=lot_id, sku=sku, movement_type=movement_type)
