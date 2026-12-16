"""FastAPI routes and operational UI for PR 1.6 (6.3 Inventory ledger)."""

from __future__ import annotations

from html import escape
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.inventory_ledger import (
    InventoryError,
    InventoryLedgerService,
    MovementType,
    ReasonCode,
)


class CreateItemRequest(BaseModel):
    sku: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=120)
    category: str = Field(..., min_length=2, max_length=64)
    unit: str = Field(..., min_length=1, max_length=32)
    location: str = Field(..., min_length=2, max_length=80)
    min_threshold: int = Field(default=0, ge=0, le=100000)
    initial_on_hand: int = Field(default=0, ge=0, le=1000000)
    actor_id: str = Field(default="staff-bigbear", min_length=2, max_length=80)
    reason_code: ReasonCode = ReasonCode.DONATION_RECEIPT
    note: str = Field(default="Initial stock balance", max_length=250)


class RecordMovementRequest(BaseModel):
    item_id: str = Field(..., min_length=3, max_length=64)
    movement_type: MovementType
    quantity: int = Field(..., ge=-1000000, le=1000000)
    actor_id: str = Field(..., min_length=2, max_length=80)
    reason_code: ReasonCode | None = None
    note: str = Field(default="", max_length=300)
    reference_id: str | None = Field(default=None, max_length=80)
    from_reservation: bool = False
    idempotency_key: str | None = Field(default=None, max_length=120)


class TransferStockRequest(BaseModel):
    source_item_id: str = Field(..., min_length=3, max_length=64)
    destination_location: str = Field(..., min_length=2, max_length=80)
    quantity: int = Field(..., gt=0, le=1000000)
    actor_id: str = Field(..., min_length=2, max_length=80)
    reason_code: ReasonCode = ReasonCode.LOCATION_TRANSFER
    note: str = Field(default="", max_length=300)
    idempotency_key: str | None = Field(default=None, max_length=120)


def _render_inventory_ui(service: InventoryLedgerService) -> str:
    items = service.list_items()
    movements = service.list_movements(limit=25)
    recon = service.reconcile()

    item_rows = ""
    for item in items:
        low_badge = (
            '<span class="badge badge-warn">Low Stock</span>'
            if item.low_stock
            else '<span class="badge badge-ok">Healthy</span>'
        )
        item_rows += (
            "<tr>"
            f"<td><code>{escape(item.sku)}</code></td>"
            f"<td>{escape(item.name)}</td>"
            f"<td>{escape(item.category)}</td>"
            f"<td>{escape(item.location)}</td>"
            f"<td><strong>{item.on_hand}</strong> {escape(item.unit)}</td>"
            f"<td>{item.reserved}</td>"
            f"<td><strong>{item.available}</strong></td>"
            f"<td>{item.min_threshold}</td>"
            f"<td>{low_badge}</td>"
            "</tr>"
        )
    if not item_rows:
        item_rows = (
            '<tr><td colspan="9" class="muted">No inventory items recorded yet.</td></tr>'
        )

    mov_rows = ""
    for m in movements:
        mov_rows += (
            "<tr>"
            f"<td><code>{escape(m.movement_id)}</code></td>"
            f"<td><code>{escape(m.item_id)}</code></td>"
            f"<td>{escape(m.movement_type.value)}</td>"
            f"<td>{m.delta_on_hand:+d}</td>"
            f"<td>{m.delta_reserved:+d}</td>"
            f"<td>{escape(m.reason_code.value)}</td>"
            f"<td>{escape(m.actor_id)}</td>"
            "</tr>"
        )
    if not mov_rows:
        mov_rows = (
            '<tr><td colspan="7" class="muted">No stock movements recorded yet.</td></tr>'
        )

    recon_badge = (
        '<span class="badge badge-ok">Reconciled (0 discrepancies)</span>'
        if recon["reconciled"]
        else f'<span class="badge badge-warn">{recon["discrepancies"]} discrepancies</span>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear — Inventory Ledger (PR 1.6)</title>
  <style>
    :root {{
      --bg: #f6f7f5;
      --surface: #ffffff;
      --border: #d8dfd6;
      --text: #1c241e;
      --muted: #526157;
      --accent: #1f5c3a;
      --accent-soft: #e6f2eb;
      --warn: #9a5b00;
      --warn-soft: #fff5e5;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    header {{
      background: var(--accent);
      color: #ffffff;
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.75rem;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    main {{ max-width: 1180px; margin: 1.25rem auto; padding: 0 1rem 2rem; display: grid; gap: 1.25rem; }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.15rem;
    }}
    .card h2 {{ margin: 0 0 0.75rem; font-size: 1.1rem; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 0.55rem 0.6rem; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .badge {{ display: inline-block; padding: 0.15rem 0.55rem; border-radius: 6px; font-size: 0.8rem; font-weight: 600; }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
    .muted {{ color: var(--muted); }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <span>PR 1.6 &middot; 6.3 Inventory Ledger &amp; Reconciliation</span>
  </header>
  <main>
    <section class="card" aria-label="Reconciliation Status">
      <h2>Ledger Reconciliation</h2>
      <p>Checked <strong>{recon["checked_items"]}</strong> inventory item(s): {recon_badge}</p>
    </section>
    <section class="card" aria-label="Canonical Inventory Balances">
      <h2>Canonical Stock Balances (On Hand / Reserved / Available)</h2>
      <table>
        <thead>
          <tr>
            <th>SKU</th><th>Item</th><th>Category</th><th>Location</th>
            <th>On Hand</th><th>Reserved</th><th>Available</th><th>Min</th><th>Status</th>
          </tr>
        </thead>
        <tbody>{item_rows}</tbody>
      </table>
    </section>
    <section class="card" aria-label="Recent Stock Movements">
      <h2>Recent Stock Movement History</h2>
      <table>
        <thead>
          <tr>
            <th>Movement ID</th><th>Item ID</th><th>Type</th>
            <th>&Delta; On Hand</th><th>&Delta; Reserved</th><th>Reason</th><th>Actor</th>
          </tr>
        </thead>
        <tbody>{mov_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""


def create_inventory_router(
    service: InventoryLedgerService | None = None,
) -> tuple[APIRouter, InventoryLedgerService]:
    ledger = service or InventoryLedgerService()
    router = APIRouter(tags=["inventory-ledger-pr1.6"])

    @router.post("/api/v1/inventory/items", status_code=status.HTTP_201_CREATED)
    def create_item(req: CreateItemRequest) -> dict[str, Any]:
        try:
            item = ledger.create_item(
                sku=req.sku,
                name=req.name,
                category=req.category,
                unit=req.unit,
                location=req.location,
                min_threshold=req.min_threshold,
                initial_on_hand=req.initial_on_hand,
                actor_id=req.actor_id,
                reason_code=req.reason_code,
                note=req.note,
            )
            return item.to_dict()
        except InventoryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.get("/api/v1/inventory/items")
    def list_items(
        category: str | None = Query(default=None),
        location: str | None = Query(default=None),
        low_stock_only: bool = Query(default=False),
    ) -> dict[str, Any]:
        items = ledger.list_items(
            category=category,
            location=location,
            low_stock_only=low_stock_only,
        )
        return {"count": len(items), "items": [i.to_dict() for i in items]}

    @router.get("/api/v1/inventory/items/{item_id}")
    def get_item(item_id: str) -> dict[str, Any]:
        try:
            return ledger.get_item(item_id).to_dict()
        except InventoryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.post("/api/v1/inventory/movements")
    def record_movement(
        req: RecordMovementRequest,
        idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        effective_key = idempotency_key_header or req.idempotency_key
        try:
            return ledger.record_movement(
                item_id=req.item_id,
                movement_type=req.movement_type,
                quantity=req.quantity,
                actor_id=req.actor_id,
                reason_code=req.reason_code,
                note=req.note,
                idempotency_key=effective_key,
                reference_id=req.reference_id,
                from_reservation=req.from_reservation,
            )
        except InventoryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.post("/api/v1/inventory/transfers")
    def transfer_stock(
        req: TransferStockRequest,
        idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        effective_key = idempotency_key_header or req.idempotency_key
        try:
            return ledger.transfer_stock(
                source_item_id=req.source_item_id,
                destination_location=req.destination_location,
                quantity=req.quantity,
                actor_id=req.actor_id,
                reason_code=req.reason_code,
                note=req.note,
                idempotency_key=effective_key,
            )
        except InventoryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.get("/api/v1/inventory/movements")
    def list_movements(
        item_id: str | None = Query(default=None),
        movement_type: MovementType | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        movements = ledger.list_movements(
            item_id=item_id,
            movement_type=movement_type,
            limit=limit,
        )
        return {"count": len(movements), "movements": [m.to_dict() for m in movements]}

    @router.get("/api/v1/inventory/reconcile")
    def reconcile_inventory(item_id: str | None = Query(default=None)) -> dict[str, Any]:
        try:
            return ledger.reconcile(item_id=item_id)
        except InventoryError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.get("/ui/inventory", response_class=HTMLResponse)
    def inventory_ui() -> HTMLResponse:
        return HTMLResponse(content=_render_inventory_ui(ledger))

    return router, ledger
