"""API routes and operational UI for PR 1.8 — 6.5 Donation Receiving and Purchasing."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.donations_purchasing import (
    DonationPurchasingError,
    DonationStatus,
    DonorType,
    FINANCE_BOUNDARY_NOTICE,
    donation_purchasing_service,
)

router = APIRouter(prefix="/api/v1", tags=["donations-purchasing"])
ui_router = APIRouter(tags=["donations-purchasing-ui"])

STAFF_ROLES = {"staff", "receiving", "coordinator", "director", "admin"}
APPROVER_ROLES = {"director", "admin"}


def _require_role(role: str, allowed: set[str], action: str) -> None:
    if role.strip().lower() not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized to {action}",
        )


def _handle_domain_error(exc: DonationPurchasingError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class DonationItemInput(BaseModel):
    item_code: str
    item_name: str
    unit: str = "each"
    quantity_pledged: float
    condition: str = "unknown"
    lot_code: str | None = None
    expiry_date: str | None = None
    restrictions: str = ""


class CreateDonationRequest(BaseModel):
    donor_name: str
    donor_type: DonorType = DonorType.INDIVIDUAL
    donation_date: str
    items: list[DonationItemInput]
    restrictions: str = ""
    scheduled_for: str | None = None
    notes: str = ""


class ScheduleDonationRequest(BaseModel):
    scheduled_for: str
    notes: str = ""


class ReceiveDonationRequest(BaseModel):
    received_quantities: dict[str, float] | None = None
    notes: str = ""


class InspectLineInput(BaseModel):
    line_id: str
    quantity_accepted: float
    quantity_rejected: float = 0.0
    condition: str | None = None
    lot_code: str | None = None
    expiry_date: str | None = None


class InspectDonationRequest(BaseModel):
    inspections: list[InspectLineInput]
    notes: str = ""


class PostInventoryRequest(BaseModel):
    idempotency_key: str | None = None


class MonetaryDonationRequest(BaseModel):
    donor_name: str
    donor_type: DonorType = DonorType.INDIVIDUAL
    amount_usd: float
    received_date: str
    payment_method: str = "check"
    purpose_restriction: str = ""
    reference_number: str = ""


class SupplierRequest(BaseModel):
    name: str
    contact_name: str = ""
    contact_email: str = ""
    categories: list[str] = Field(default_factory=list)


class PurchaseOrderLineInput(BaseModel):
    item_code: str
    item_name: str
    unit: str = "each"
    quantity_ordered: float
    unit_cost_usd: float = 0.0


class CreatePurchaseOrderRequest(BaseModel):
    supplier_id: str
    lines: list[PurchaseOrderLineInput]
    submit_for_approval: bool = True
    notes: str = ""


class ApprovePurchaseOrderRequest(BaseModel):
    reason: str = ""


class ReceivePOLineInput(BaseModel):
    line_id: str
    quantity_received: float
    lot_code: str | None = None
    expiry_date: str | None = None


class ReceivePurchaseOrderRequest(BaseModel):
    invoice_reference: str
    received_lines: list[ReceivePOLineInput] | None = None


class ThresholdRequest(BaseModel):
    item_code: str
    min_quantity: float
    item_name: str = ""
    unit: str = "each"


# ------------------------------------------------------------------
# In-Kind Donation Endpoints
# ------------------------------------------------------------------
@router.post("/donations", status_code=201)
def create_donation(
    payload: CreateDonationRequest,
    x_actor_id: str = Header(default="staff-receiver"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "create donations")
    try:
        record = donation_purchasing_service.create_donation(
            donor_name=payload.donor_name,
            donor_type=payload.donor_type,
            donation_date=payload.donation_date,
            items=[item.model_dump() for item in payload.items],
            actor=x_actor_id,
            restrictions=payload.restrictions,
            scheduled_for=payload.scheduled_for,
            notes=payload.notes,
        )
        return record.to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/donations")
def list_donations(
    status: DonationStatus | None = None,
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "list donations")
    records = donation_purchasing_service.list_donations(status=status)
    return {"donations": [r.to_dict() for r in records], "count": len(records)}


@router.get("/donations/{donation_id}")
def get_donation(
    donation_id: str,
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "view donation")
    try:
        return donation_purchasing_service.get_donation(donation_id).to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/donations/{donation_id}/schedule")
def schedule_donation(
    donation_id: str,
    payload: ScheduleDonationRequest,
    x_actor_id: str = Header(default="staff-receiver"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "schedule donation")
    try:
        return donation_purchasing_service.schedule_donation(
            donation_id,
            scheduled_for=payload.scheduled_for,
            actor=x_actor_id,
            notes=payload.notes,
        ).to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/donations/{donation_id}/receive")
def receive_donation(
    donation_id: str,
    payload: ReceiveDonationRequest,
    x_actor_id: str = Header(default="staff-receiver"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "receive donation")
    try:
        return donation_purchasing_service.receive_donation(
            donation_id,
            receiver=x_actor_id,
            received_quantities=payload.received_quantities,
            notes=payload.notes,
        ).to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/donations/{donation_id}/inspect")
def inspect_donation(
    donation_id: str,
    payload: InspectDonationRequest,
    x_actor_id: str = Header(default="staff-inspector"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "inspect donation")
    try:
        return donation_purchasing_service.inspect_donation(
            donation_id,
            inspector=x_actor_id,
            inspections=[line.model_dump(exclude_none=True) for line in payload.inspections],
            notes=payload.notes,
        ).to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/donations/{donation_id}/post-inventory")
def post_donation_inventory(
    donation_id: str,
    payload: PostInventoryRequest | None = None,
    x_actor_id: str = Header(default="staff-receiver"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "post donation to inventory")
    try:
        return donation_purchasing_service.post_donation_to_inventory(
            donation_id,
            actor=x_actor_id,
            idempotency_key=payload.idempotency_key if payload else None,
        )
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/donations/{donation_id}/acknowledge")
def acknowledge_donation(
    donation_id: str,
    x_actor_id: str = Header(default="staff-coordinator"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "acknowledge donation")
    try:
        return donation_purchasing_service.acknowledge_donation(
            donation_id, actor=x_actor_id
        )
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


# ------------------------------------------------------------------
# Monetary Donation Operational Log
# ------------------------------------------------------------------
@router.post("/monetary-donations", status_code=201)
def record_monetary_donation(
    payload: MonetaryDonationRequest,
    x_actor_id: str = Header(default="staff-coordinator"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "record monetary donation")
    try:
        return donation_purchasing_service.record_monetary_donation(
            donor_name=payload.donor_name,
            donor_type=payload.donor_type,
            amount_usd=payload.amount_usd,
            received_date=payload.received_date,
            payment_method=payload.payment_method,
            recorded_by=x_actor_id,
            purpose_restriction=payload.purpose_restriction,
            reference_number=payload.reference_number,
        ).to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/monetary-donations")
def list_monetary_donations(
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "list monetary donations")
    records = donation_purchasing_service.list_monetary_donations()
    return {
        "monetary_donations": [r.to_dict() for r in records],
        "count": len(records),
        "accounting_boundary_notice": FINANCE_BOUNDARY_NOTICE,
    }


# ------------------------------------------------------------------
# Suppliers, Purchase Orders & Restocking
# ------------------------------------------------------------------
@router.post("/suppliers", status_code=201)
def create_supplier(
    payload: SupplierRequest,
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "create supplier")
    try:
        return donation_purchasing_service.create_supplier(
            name=payload.name,
            contact_name=payload.contact_name,
            contact_email=payload.contact_email,
            categories=payload.categories,
        ).to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/suppliers")
def list_suppliers(
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "list suppliers")
    records = donation_purchasing_service.list_suppliers()
    return {"suppliers": [r.to_dict() for r in records], "count": len(records)}


@router.post("/purchase-orders", status_code=201)
def create_purchase_order(
    payload: CreatePurchaseOrderRequest,
    x_actor_id: str = Header(default="staff-buyer"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "create purchase order")
    try:
        return donation_purchasing_service.create_purchase_order(
            supplier_id=payload.supplier_id,
            lines=[line.model_dump() for line in payload.lines],
            requested_by=x_actor_id,
            submit_for_approval=payload.submit_for_approval,
            notes=payload.notes,
        ).to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/purchase-orders")
def list_purchase_orders(
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "list purchase orders")
    records = donation_purchasing_service.list_purchase_orders()
    return {"purchase_orders": [r.to_dict() for r in records], "count": len(records)}


@router.post("/purchase-orders/{po_id}/approve")
def approve_purchase_order(
    po_id: str,
    payload: ApprovePurchaseOrderRequest | None = None,
    x_actor_id: str = Header(default="director-1"),
    x_actor_role: str = Header(default="director"),
) -> dict[str, Any]:
    _require_role(x_actor_role, APPROVER_ROLES, "approve purchase order")
    try:
        return donation_purchasing_service.approve_purchase_order(
            po_id,
            approver=x_actor_id,
            reason=payload.reason if payload else "",
        ).to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/purchase-orders/{po_id}/receive")
def receive_purchase_order(
    po_id: str,
    payload: ReceivePurchaseOrderRequest,
    x_actor_id: str = Header(default="staff-receiver"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "receive purchase order")
    try:
        return donation_purchasing_service.receive_purchase_order(
            po_id,
            receiver=x_actor_id,
            invoice_reference=payload.invoice_reference,
            received_lines=(
                [line.model_dump(exclude_none=True) for line in payload.received_lines]
                if payload.received_lines
                else None
            ),
        ).to_dict()
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/purchase-orders/{po_id}/post-inventory")
def post_purchase_order_inventory(
    po_id: str,
    payload: PostInventoryRequest | None = None,
    x_actor_id: str = Header(default="staff-receiver"),
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "post purchase order to inventory")
    try:
        return donation_purchasing_service.post_purchase_order_to_inventory(
            po_id,
            actor=x_actor_id,
            idempotency_key=payload.idempotency_key if payload else None,
        )
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.post("/donations-purchasing/inventory/thresholds")
def set_inventory_threshold(
    payload: ThresholdRequest,
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "configure inventory thresholds")
    try:
        return donation_purchasing_service.set_min_threshold(
            item_code=payload.item_code,
            min_quantity=payload.min_quantity,
            item_name=payload.item_name,
            unit=payload.unit,
        )
    except DonationPurchasingError as exc:
        raise _handle_domain_error(exc) from exc


@router.get("/donations-purchasing/inventory/reorder-suggestions")
def get_reorder_suggestions(
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "view reorder suggestions")
    suggestions = donation_purchasing_service.get_reorder_suggestions()
    return {
        "suggestions": suggestions,
        "count": len(suggestions),
        "advisory_only": True,
    }


@router.get("/donations-purchasing/inventory/reconcile")
def reconcile_inventory(
    x_actor_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_role(x_actor_role, STAFF_ROLES, "reconcile inventory")
    return donation_purchasing_service.reconcile_inventory()


# ------------------------------------------------------------------
# Operational UI View (/ui/donations)
# ------------------------------------------------------------------
@ui_router.get("/ui/donations", response_class=HTMLResponse)
def donations_purchasing_ui() -> HTMLResponse:
    donations = donation_purchasing_service.list_donations()
    monetary = donation_purchasing_service.list_monetary_donations()
    pos = donation_purchasing_service.list_purchase_orders()
    reconcile = donation_purchasing_service.reconcile_inventory()
    suggestions = donation_purchasing_service.get_reorder_suggestions()

    donation_rows = "".join(
        f"<tr><td><code>{d.receipt_number}</code></td><td>{d.donor_name}</td>"
        f"<td>{d.donor_type.value}</td><td><strong>{d.status.value}</strong></td>"
        f"<td>{len(d.items)} item(s)</td></tr>"
        for d in donations
    ) or "<tr><td colspan='5'>No in-kind donations recorded yet.</td></tr>"

    po_rows = "".join(
        f"<tr><td><code>{p.po_number}</code></td><td>{p.supplier_id}</td>"
        f"<td><strong>{p.status.value}</strong></td><td>{p.approved_by or 'Pending'}</td>"
        f"<td>{p.invoice_reference or '-'}</td></tr>"
        for p in pos
    ) or "<tr><td colspan='5'>No purchase orders recorded yet.</td></tr>"

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Donations &amp; Purchasing (PR 1.8)</title>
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
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    header {{
      background: var(--accent);
      color: #fff;
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    .scope {{ font-size: 0.9rem; opacity: 0.9; }}
    main {{
      max-width: 1120px;
      margin: 1.25rem auto;
      padding: 0 1rem;
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 1.25rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem 1.25rem;
    }}
    .card h2 {{ margin: 0 0 0.75rem 0; font-size: 1.1rem; }}
    .callout {{
      background: var(--accent-soft);
      border-left: 4px solid var(--accent);
      padding: 0.65rem 0.85rem;
      border-radius: 6px;
      font-size: 0.9rem;
      margin-bottom: 0.75rem;
    }}
    .warn {{
      background: var(--warn-soft);
      border-left: 4px solid var(--warn);
      color: var(--warn);
      padding: 0.65rem 0.85rem;
      border-radius: 6px;
      font-size: 0.9rem;
      margin-bottom: 0.75rem;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
    th, td {{ text-align: left; padding: 0.45rem; border-bottom: 1px solid var(--border); }}
    .meta {{ color: var(--muted); font-size: 0.85rem; }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <span class="scope">PR 1.8 &middot; 6.5 Donation Receiving &amp; Purchasing</span>
  </header>
  <main>
    <section class="card">
      <h2>In-Kind Donation Receiving</h2>
      <div class="callout">
        Accepted quantities post to inventory exactly once. Rejected items never enter available stock.
      </div>
      <table>
        <thead><tr><th>Receipt</th><th>Donor</th><th>Type</th><th>Status</th><th>Items</th></tr></thead>
        <tbody>{donation_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Purchasing &amp; Supplier Restocking</h2>
      <div class="warn">
        Explicit human director approval is required before any purchase order can be received or posted.
      </div>
      <table>
        <thead><tr><th>PO #</th><th>Supplier</th><th>Status</th><th>Approved By</th><th>Invoice</th></tr></thead>
        <tbody>{po_rows}</tbody>
      </table>
      <p class="meta">Advisory reorder suggestions active: <strong>{len(suggestions)}</strong></p>
    </section>

    <section class="card">
      <h2>Monetary Log &amp; Inventory Reconciliation</h2>
      <div class="warn">{FINANCE_BOUNDARY_NOTICE}</div>
      <p>Monetary donations logged: <strong>{len(monetary)}</strong> (0 physical inventory impact)</p>
      <p>Ledger reconciled: <strong>{"YES" if reconcile["reconciled"] else "NO"}</strong>
         ({reconcile["movement_count"]} stock movements,
          {reconcile["rejected_quantity_excluded_from_stock"]} rejected units excluded)</p>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=html)
