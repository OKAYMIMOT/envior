"""FastAPI routes for PR 1.35 (PR 06 — Inventory ledger and transaction integrity)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, status
from pydantic import BaseModel, Field

from app.inventory_integrity import BatchMovementSpec, InventoryIntegrityService
from app.inventory_ledger import (
    InventoryError,
    InventoryLedgerService,
    MovementType,
    ReasonCode,
)


class BatchMovementItemRequest(BaseModel):
    item_id: str = Field(..., min_length=3, max_length=64)
    movement_type: MovementType
    quantity: int = Field(..., ge=-1000000, le=1000000)
    reason_code: ReasonCode | None = None
    note: str = Field(default="", max_length=300)
    reference_id: str | None = Field(default=None, max_length=80)
    from_reservation: bool = False


class BatchMovementsRequest(BaseModel):
    actor_id: str = Field(..., min_length=2, max_length=80)
    movements: list[BatchMovementItemRequest] = Field(..., min_length=1, max_length=100)
    idempotency_key: str | None = Field(default=None, max_length=120)


class ReconcileReportRequest(BaseModel):
    actor_id: str = Field(..., min_length=2, max_length=80)
    item_id: str | None = Field(default=None, max_length=64)


def create_inventory_integrity_router(
    ledger: InventoryLedgerService,
) -> tuple[APIRouter, InventoryIntegrityService]:
    integrity_service = InventoryIntegrityService(ledger)
    router = APIRouter(tags=["inventory-integrity-pr1.35"])

    @router.get("/api/v1/inventory/integrity/audit")
    def audit_inventory_integrity() -> dict[str, Any]:
        return integrity_service.audit_integrity()

    @router.get("/api/v1/inventory/integrity/metadata")
    def inventory_integrity_metadata() -> dict[str, Any]:
        return integrity_service.get_metadata()

    @router.post(
        "/api/v1/inventory/integrity/batch",
        status_code=status.HTTP_200_OK,
    )
    def execute_batch_movements(
        req: BatchMovementsRequest,
        idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        effective_key = idempotency_key_header or req.idempotency_key
        specs = [
            BatchMovementSpec(
                item_id=m.item_id,
                movement_type=m.movement_type,
                quantity=m.quantity,
                reason_code=m.reason_code,
                note=m.note,
                reference_id=m.reference_id,
                from_reservation=m.from_reservation,
            )
            for m in req.movements
        ]
        try:
            return integrity_service.execute_batch(
                movements=specs,
                actor_id=req.actor_id,
                idempotency_key=effective_key,
            )
        except InventoryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.post("/api/v1/inventory/integrity/reconcile-report")
    def generate_reconcile_report(req: ReconcileReportRequest) -> dict[str, Any]:
        try:
            return integrity_service.generate_reconcile_report(
                actor_id=req.actor_id,
                item_id=req.item_id,
            )
        except InventoryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    return router, integrity_service
