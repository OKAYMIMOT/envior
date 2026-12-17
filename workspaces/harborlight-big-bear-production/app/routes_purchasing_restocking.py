"""FastAPI routes for PR 1.38 — PR 09 Purchasing, suppliers, and restocking (conditional)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.purchasing_restocking import (
    FINANCE_BOUNDARY_POLICY,
    PurchaseOrderStatus,
    PurchasingError,
    STAFF_ROLES,
    purchasing_restocking_service,
)

router = APIRouter(prefix="/api/v1/purchasing", tags=["purchasing-restocking-pr1.38"])


def _require_staff(role: str, action: str) -> None:
    if role.strip().lower() not in STAFF_ROLES:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized to {action}.",
        )


def _to_http(exc: PurchasingError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


class DiscoveryGateRequest(BaseModel):
    enabled: bool
    notes: str = ""


class CreateSupplierRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    contact_name: str = ""
    contact_email: str = ""
    contact_phone: str = ""
    categories: list[str] = Field(default_factory=list)
    lead_time_days: int = Field(default=3, ge=0, le=365)
    notes: str = ""


class UpdateSupplierRequest(BaseModel):
    name: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    categories: list[str] | None = None
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    notes: str | None = None
    active: bool | None = None


class ReorderThresholdRequest(BaseModel):
    item_name: str = Field(..., min_length=1, max_length=160)
    unit: str = Field(default="each", min_length=1, max_length=40)
    min_level: float = Field(..., ge=0)
    target_level: float = Field(..., ge=0)
    preferred_supplier_id: str | None = None


class PurchaseOrderLineInput(BaseModel):
    item_code: str = Field(..., min_length=1, max_length=64)
    item_name: str = Field(..., min_length=1, max_length=160)
    unit: str = "each"
    quantity_ordered: float = Field(..., gt=0)
    unit_cost_usd: float = Field(default=0.0, ge=0)


class CreatePurchaseOrderRequest(BaseModel):
    supplier_id: str
    lines: list[PurchaseOrderLineInput] = Field(..., min_length=1)
    submit_for_approval: bool = True
    notes: str = ""


class ApprovePurchaseOrderRequest(BaseModel):
    explicit_authorization: bool = False
    authorization_note: str = ""


class CancelPurchaseOrderRequest(BaseModel):
    reason: str = ""


class ReceivePurchaseOrderRequest(BaseModel):
    invoice_reference: str = Field(..., min_length=1, max_length=120)
    received_quantities: dict[str, float] | None = None
    lot_codes: dict[str, str] | None = None
    expiry_dates: dict[str, str] | None = None
    notes: str = ""


class PostInventoryRequest(BaseModel):
    idempotency_key: str | None = None


# ------------------------------------------------------------------
# Status, Discovery Gate & Finance Boundary
# ------------------------------------------------------------------
@router.get("/status")
def get_purchasing_status() -> dict[str, Any]:
    return purchasing_restocking_service.get_status()


@router.get("/finance-boundary")
def get_finance_boundary() -> dict[str, Any]:
    return FINANCE_BOUNDARY_POLICY


@router.put("/discovery-gate")
def update_discovery_gate(
    req: DiscoveryGateRequest,
    x_actor: str = Header(default="pantry-director"),
    x_role: str = Header(default="director"),
) -> dict[str, Any]:
    try:
        return purchasing_restocking_service.set_discovery_gate(
            enabled=req.enabled,
            actor=x_actor,
            actor_role=x_role,
            notes=req.notes,
        )
    except PurchasingError as exc:
        raise _to_http(exc) from exc


# ------------------------------------------------------------------
# Supplier Directory
# ------------------------------------------------------------------
@router.get("/suppliers")
def list_suppliers(active_only: bool = Query(default=False)) -> dict[str, Any]:
    suppliers = purchasing_restocking_service.list_suppliers(active_only=active_only)
    return {"suppliers": [s.to_dict() for s in suppliers], "count": len(suppliers)}


@router.post("/suppliers", status_code=status.HTTP_201_CREATED)
def create_supplier(
    req: CreateSupplierRequest,
    x_actor: str = Header(default="staff-user"),
    x_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_staff(x_role, "create suppliers")
    try:
        supplier = purchasing_restocking_service.create_supplier(
            name=req.name,
            actor=x_actor,
            contact_name=req.contact_name,
            contact_email=req.contact_email,
            contact_phone=req.contact_phone,
            categories=req.categories,
            lead_time_days=req.lead_time_days,
            notes=req.notes,
        )
        return supplier.to_dict()
    except PurchasingError as exc:
        raise _to_http(exc) from exc


@router.patch("/suppliers/{supplier_id}")
def update_supplier(
    supplier_id: str,
    req: UpdateSupplierRequest,
    x_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_staff(x_role, "update suppliers")
    try:
        supplier = purchasing_restocking_service.update_supplier(
            supplier_id=supplier_id,
            name=req.name,
            contact_name=req.contact_name,
            contact_email=req.contact_email,
            contact_phone=req.contact_phone,
            categories=req.categories,
            lead_time_days=req.lead_time_days,
            notes=req.notes,
            active=req.active,
        )
        return supplier.to_dict()
    except PurchasingError as exc:
        raise _to_http(exc) from exc


# ------------------------------------------------------------------
# Configurable Minimum Levels & Advisory Reorder Suggestions
# ------------------------------------------------------------------
@router.get("/reorder/thresholds")
def list_reorder_thresholds() -> dict[str, Any]:
    thresholds = purchasing_restocking_service.list_reorder_thresholds()
    return {"thresholds": [t.to_dict() for t in thresholds], "count": len(thresholds)}


@router.put("/reorder/thresholds/{item_code}")
def set_reorder_threshold(
    item_code: str,
    req: ReorderThresholdRequest,
    x_actor: str = Header(default="staff-user"),
    x_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_staff(x_role, "configure reorder thresholds")
    try:
        threshold = purchasing_restocking_service.set_reorder_threshold(
            item_code=item_code,
            item_name=req.item_name,
            unit=req.unit,
            min_level=req.min_level,
            target_level=req.target_level,
            actor=x_actor,
            preferred_supplier_id=req.preferred_supplier_id,
        )
        return threshold.to_dict()
    except PurchasingError as exc:
        raise _to_http(exc) from exc


@router.get("/reorder/suggestions")
def get_reorder_suggestions() -> dict[str, Any]:
    suggestions = purchasing_restocking_service.get_reorder_suggestions()
    return {
        "advisory_only": True,
        "auto_purchase_permitted": False,
        "requires_explicit_authorization": True,
        "suggestions": suggestions,
        "count": len(suggestions),
    }


# ------------------------------------------------------------------
# Purchase Orders, Approval, Receiving & One-Time Stock Posting
# ------------------------------------------------------------------
@router.get("/orders")
def list_purchase_orders(
    supplier_id: str | None = Query(default=None),
    po_status: PurchaseOrderStatus | None = Query(default=None, alias="status"),
) -> dict[str, Any]:
    orders = purchasing_restocking_service.list_purchase_orders(
        supplier_id=supplier_id,
        status=po_status,
    )
    return {"orders": [po.to_dict() for po in orders], "count": len(orders)}


@router.post("/orders", status_code=status.HTTP_201_CREATED)
def create_purchase_order(
    req: CreatePurchaseOrderRequest,
    x_actor: str = Header(default="staff-user"),
    x_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_staff(x_role, "create purchase orders")
    try:
        po = purchasing_restocking_service.create_purchase_order(
            supplier_id=req.supplier_id,
            lines=[line.model_dump() for line in req.lines],
            actor=x_actor,
            submit_for_approval=req.submit_for_approval,
            notes=req.notes,
        )
        return po.to_dict()
    except PurchasingError as exc:
        raise _to_http(exc) from exc


@router.get("/orders/{po_id}")
def get_purchase_order(po_id: str) -> dict[str, Any]:
    try:
        return purchasing_restocking_service.get_purchase_order(po_id).to_dict()
    except PurchasingError as exc:
        raise _to_http(exc) from exc


@router.post("/orders/{po_id}/submit")
def submit_purchase_order(
    po_id: str,
    x_actor: str = Header(default="staff-user"),
    x_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_staff(x_role, "submit purchase orders")
    try:
        return purchasing_restocking_service.submit_purchase_order(po_id, actor=x_actor).to_dict()
    except PurchasingError as exc:
        raise _to_http(exc) from exc


@router.post("/orders/{po_id}/approve")
def approve_purchase_order(
    po_id: str,
    req: ApprovePurchaseOrderRequest,
    x_actor: str = Header(default="pantry-director"),
    x_role: str = Header(default="director"),
) -> dict[str, Any]:
    try:
        return purchasing_restocking_service.approve_purchase_order(
            po_id=po_id,
            approver=x_actor,
            approver_role=x_role,
            explicit_authorization=req.explicit_authorization,
            authorization_note=req.authorization_note,
        ).to_dict()
    except PurchasingError as exc:
        raise _to_http(exc) from exc


@router.post("/orders/{po_id}/cancel")
def cancel_purchase_order(
    po_id: str,
    req: CancelPurchaseOrderRequest,
    x_actor: str = Header(default="staff-user"),
    x_role: str = Header(default="staff"),
) -> dict[str, Any]:
    _require_staff(x_role, "cancel purchase orders")
    try:
        return purchasing_restocking_service.cancel_purchase_order(
            po_id=po_id,
            actor=x_actor,
            reason=req.reason,
        ).to_dict()
    except PurchasingError as exc:
        raise _to_http(exc) from exc


@router.post("/orders/{po_id}/receive")
def receive_purchase_order(
    po_id: str,
    req: ReceivePurchaseOrderRequest,
    x_actor: str = Header(default="receiving-staff"),
    x_role: str = Header(default="receiving"),
) -> dict[str, Any]:
    _require_staff(x_role, "receive purchase orders")
    try:
        return purchasing_restocking_service.receive_purchase_order(
            po_id=po_id,
            receiver=x_actor,
            invoice_reference=req.invoice_reference,
            received_quantities=req.received_quantities,
            lot_codes=req.lot_codes,
            expiry_dates=req.expiry_dates,
            notes=req.notes,
        ).to_dict()
    except PurchasingError as exc:
        raise _to_http(exc) from exc


@router.post("/orders/{po_id}/post-inventory")
def post_purchase_order_inventory(
    po_id: str,
    req: PostInventoryRequest | None = None,
    x_actor: str = Header(default="receiving-staff"),
    x_role: str = Header(default="receiving"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    _require_staff(x_role, "post purchase orders to inventory")
    effective_key = idempotency_key or (req.idempotency_key if req else None)
    try:
        return purchasing_restocking_service.post_purchase_order_to_inventory(
            po_id=po_id,
            actor=x_actor,
            idempotency_key=effective_key,
        )
    except PurchasingError as exc:
        raise _to_http(exc) from exc


@router.get("/orders/{po_id}/traceability")
def get_po_traceability(po_id: str) -> dict[str, Any]:
    try:
        return purchasing_restocking_service.get_po_traceability(po_id)
    except PurchasingError as exc:
        raise _to_http(exc) from exc
