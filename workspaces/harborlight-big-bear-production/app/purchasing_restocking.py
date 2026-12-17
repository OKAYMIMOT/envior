"""PR 1.38 — PR 09 Purchasing, suppliers, and restocking (conditional).

Implements conditional purchasing & restocking workflows enabled only when
discovery confirms need:
- Supplier directory management
- Purchase order lifecycle with explicit human authorization (no automatic purchasing)
- Receiving with mandatory invoice/reference capture
- Idempotent, one-time stock posting with full purchase/receiving traceability
- Configurable minimum stock levels and advisory-only reorder suggestions
- Explicitly documented finance & accounting boundary
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from threading import RLock
from typing import Any
from uuid import uuid4


FINANCE_BOUNDARY_POLICY: dict[str, Any] = {
    "boundary_version": "1.0",
    "summary": (
        "Operational purchasing and stock-receiving log only. Harborlight does not "
        "perform accounting-grade general ledger bookkeeping, accounts payable "
        "disbursements, tax filings, or automated financial purchasing."
    ),
    "in_scope": [
        "Supplier directory and contact metadata",
        "Purchase order drafting, submission, and explicit human authorization",
        "Receiving verification with invoice/reference number capture",
        "One-time, idempotent inventory stock posting and traceability",
        "Advisory reorder suggestions from configurable minimum levels",
    ],
    "out_of_scope": [
        "General ledger accounting and double-entry bookkeeping",
        "Automated vendor payments, ACH/check disbursement, or bank reconciliation",
        "Tax reporting, audit-grade financial statements, or grant accounting",
        "Automatic purchasing without explicit human authorization",
    ],
}

STAFF_ROLES = {"staff", "receiving", "coordinator", "director", "admin"}
APPROVER_ROLES = {"director", "admin"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PurchasingError(Exception):
    """Domain error with HTTP status code."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class PurchaseOrderStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    RECEIVED = "received"
    POSTED = "posted"
    CANCELLED = "cancelled"


VALID_PO_TRANSITIONS: dict[PurchaseOrderStatus, set[PurchaseOrderStatus]] = {
    PurchaseOrderStatus.DRAFT: {
        PurchaseOrderStatus.PENDING_APPROVAL,
        PurchaseOrderStatus.CANCELLED,
    },
    PurchaseOrderStatus.PENDING_APPROVAL: {
        PurchaseOrderStatus.APPROVED,
        PurchaseOrderStatus.CANCELLED,
    },
    PurchaseOrderStatus.APPROVED: {
        PurchaseOrderStatus.RECEIVED,
        PurchaseOrderStatus.CANCELLED,
    },
    PurchaseOrderStatus.RECEIVED: {PurchaseOrderStatus.POSTED},
    PurchaseOrderStatus.POSTED: set(),
    PurchaseOrderStatus.CANCELLED: set(),
}


@dataclass
class AuditEntry:
    event_id: str
    timestamp: str
    actor: str
    action: str
    from_status: str | None
    to_status: str | None
    reason: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "actor": self.actor,
            "action": self.action,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "reason": self.reason,
            "details": self.details,
        }


@dataclass
class SupplierRecord:
    supplier_id: str
    name: str
    contact_name: str = ""
    contact_email: str = ""
    contact_phone: str = ""
    categories: list[str] = field(default_factory=list)
    lead_time_days: int = 3
    notes: str = ""
    active: bool = True
    created_by: str = "system"
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "supplier_id": self.supplier_id,
            "name": self.name,
            "contact_name": self.contact_name,
            "contact_email": self.contact_email,
            "contact_phone": self.contact_phone,
            "categories": list(self.categories),
            "lead_time_days": self.lead_time_days,
            "notes": self.notes,
            "active": self.active,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ReorderThreshold:
    item_code: str
    item_name: str
    unit: str
    min_level: float
    target_level: float
    preferred_supplier_id: str | None = None
    updated_by: str = "system"
    updated_at: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_code": self.item_code,
            "item_name": self.item_name,
            "unit": self.unit,
            "min_level": self.min_level,
            "target_level": self.target_level,
            "preferred_supplier_id": self.preferred_supplier_id,
            "updated_by": self.updated_by,
            "updated_at": self.updated_at,
        }


@dataclass
class PurchaseOrderLine:
    line_id: str
    item_code: str
    item_name: str
    unit: str
    quantity_ordered: float
    unit_cost_usd: float = 0.0
    quantity_received: float = 0.0
    lot_code: str | None = None
    expiry_date: str | None = None

    @property
    def ordered_total_usd(self) -> float:
        return round(self.quantity_ordered * self.unit_cost_usd, 2)

    @property
    def received_total_usd(self) -> float:
        return round(self.quantity_received * self.unit_cost_usd, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_id": self.line_id,
            "item_code": self.item_code,
            "item_name": self.item_name,
            "unit": self.unit,
            "quantity_ordered": self.quantity_ordered,
            "unit_cost_usd": self.unit_cost_usd,
            "ordered_total_usd": self.ordered_total_usd,
            "quantity_received": self.quantity_received,
            "received_total_usd": self.received_total_usd,
            "lot_code": self.lot_code,
            "expiry_date": self.expiry_date,
        }


@dataclass
class PurchaseOrderRecord:
    po_id: str
    supplier_id: str
    supplier_name: str
    status: PurchaseOrderStatus
    lines: list[PurchaseOrderLine]
    created_by: str
    created_at: str = field(default_factory=_utc_now)
    notes: str = ""
    approved_by: str | None = None
    approved_at: str | None = None
    authorization_note: str = ""
    received_by: str | None = None
    received_at: str | None = None
    invoice_reference: str | None = None
    receiving_notes: str = ""
    posted_by: str | None = None
    posted_at: str | None = None
    posting_idempotency_key: str | None = None
    audit_log: list[AuditEntry] = field(default_factory=list)

    @property
    def total_ordered_usd(self) -> float:
        return round(sum(line.ordered_total_usd for line in self.lines), 2)

    @property
    def total_received_usd(self) -> float:
        return round(sum(line.received_total_usd for line in self.lines), 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "po_id": self.po_id,
            "supplier_id": self.supplier_id,
            "supplier_name": self.supplier_name,
            "status": self.status.value,
            "lines": [line.to_dict() for line in self.lines],
            "total_ordered_usd": self.total_ordered_usd,
            "total_received_usd": self.total_received_usd,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "notes": self.notes,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "authorization_note": self.authorization_note,
            "received_by": self.received_by,
            "received_at": self.received_at,
            "invoice_reference": self.invoice_reference,
            "receiving_notes": self.receiving_notes,
            "posted_by": self.posted_by,
            "posted_at": self.posted_at,
            "posting_idempotency_key": self.posting_idempotency_key,
            "finance_boundary_notice": FINANCE_BOUNDARY_POLICY["summary"],
            "audit_log": [entry.to_dict() for entry in self.audit_log],
        }


@dataclass
class StockPostingRecord:
    posting_id: str
    po_id: str
    supplier_id: str
    invoice_reference: str
    item_code: str
    item_name: str
    unit: str
    quantity_posted: float
    lot_code: str | None
    expiry_date: str | None
    posted_by: str
    posted_at: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "posting_id": self.posting_id,
            "po_id": self.po_id,
            "supplier_id": self.supplier_id,
            "invoice_reference": self.invoice_reference,
            "item_code": self.item_code,
            "item_name": self.item_name,
            "unit": self.unit,
            "quantity_posted": self.quantity_posted,
            "lot_code": self.lot_code,
            "expiry_date": self.expiry_date,
            "posted_by": self.posted_by,
            "posted_at": self.posted_at,
        }


class PurchasingRestockingService:
    """In-memory thread-safe service for PR 1.38 purchasing, suppliers, and restocking."""

    def __init__(self, purchasing_enabled: bool = True) -> None:
        self._lock = RLock()
        self._purchasing_enabled = purchasing_enabled
        self._discovery_confirmed_by: str = "pantry-director" if purchasing_enabled else ""
        self._discovery_confirmed_at: str | None = _utc_now() if purchasing_enabled else None
        self._discovery_notes: str = (
            "Discovery confirmed supplemental pantry purchasing need."
            if purchasing_enabled
            else "Awaiting discovery confirmation."
        )
        self._suppliers: dict[str, SupplierRecord] = {}
        self._thresholds: dict[str, ReorderThreshold] = {}
        self._orders: dict[str, PurchaseOrderRecord] = {}
        self._postings: list[StockPostingRecord] = []
        self._stock_balances: dict[str, float] = {}
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        sup = SupplierRecord(
            supplier_id="sup-bigbear-wholesale",
            name="Big Bear Valley Wholesale Foods",
            contact_name="Maria Alvarez",
            contact_email="orders@bbvwholesale.example",
            contact_phone="909-555-0142",
            categories=["canned_goods", "grains", "produce"],
            lead_time_days=2,
            notes="Primary regional wholesale supplier for staple restocking.",
            active=True,
            created_by="system",
        )
        self._suppliers[sup.supplier_id] = sup
        self._thresholds["RICE-5LB"] = ReorderThreshold(
            item_code="RICE-5LB",
            item_name="Long Grain Rice (5 lb)",
            unit="bag",
            min_level=25.0,
            target_level=60.0,
            preferred_supplier_id=sup.supplier_id,
            updated_by="system",
        )
        self._thresholds["BEANS-15OZ"] = ReorderThreshold(
            item_code="BEANS-15OZ",
            item_name="Pinto Beans (15 oz can)",
            unit="can",
            min_level=40.0,
            target_level=100.0,
            preferred_supplier_id=sup.supplier_id,
            updated_by="system",
        )
        self._stock_balances["RICE-5LB"] = 12.0
        self._stock_balances["BEANS-15OZ"] = 55.0

    def reset(self, purchasing_enabled: bool = True, seed: bool = True) -> None:
        with self._lock:
            self._purchasing_enabled = purchasing_enabled
            self._discovery_confirmed_by = "pantry-director" if purchasing_enabled else ""
            self._discovery_confirmed_at = _utc_now() if purchasing_enabled else None
            self._discovery_notes = (
                "Discovery confirmed supplemental pantry purchasing need."
                if purchasing_enabled
                else "Awaiting discovery confirmation."
            )
            self._suppliers.clear()
            self._thresholds.clear()
            self._orders.clear()
            self._postings.clear()
            self._stock_balances.clear()
            if seed:
                self._seed_defaults()

    def _require_enabled(self) -> None:
        if not self._purchasing_enabled:
            raise PurchasingError(
                "Purchasing module is disabled until discovery confirms operational need.",
                status_code=403,
            )

    # ------------------------------------------------------------------
    # Discovery Gate & Finance Boundary
    # ------------------------------------------------------------------
    def get_status(self) -> dict[str, Any]:
        with self._lock:
            suggestions = self.get_reorder_suggestions()
            open_pos = [
                po
                for po in self._orders.values()
                if po.status
                not in {PurchaseOrderStatus.POSTED, PurchaseOrderStatus.CANCELLED}
            ]
            pending_approval = [
                po
                for po in self._orders.values()
                if po.status == PurchaseOrderStatus.PENDING_APPROVAL
            ]
            return {
                "purchasing_enabled": self._purchasing_enabled,
                "discovery_confirmed_by": self._discovery_confirmed_by,
                "discovery_confirmed_at": self._discovery_confirmed_at,
                "discovery_notes": self._discovery_notes,
                "auto_purchase_permitted": False,
                "finance_boundary": FINANCE_BOUNDARY_POLICY,
                "metrics": {
                    "active_suppliers": sum(1 for s in self._suppliers.values() if s.active),
                    "total_suppliers": len(self._suppliers),
                    "total_purchase_orders": len(self._orders),
                    "open_purchase_orders": len(open_pos),
                    "pending_approval_orders": len(pending_approval),
                    "posted_stock_records": len(self._postings),
                    "advisory_reorder_alerts": len(suggestions),
                },
            }

    def set_discovery_gate(
        self,
        enabled: bool,
        actor: str,
        actor_role: str,
        notes: str = "",
    ) -> dict[str, Any]:
        if actor_role.strip().lower() not in APPROVER_ROLES:
            raise PurchasingError(
                f"Role '{actor_role}' is not authorized to change discovery gate.",
                status_code=403,
            )
        if not actor.strip():
            raise PurchasingError("Actor is required.", status_code=400)
        with self._lock:
            self._purchasing_enabled = enabled
            self._discovery_confirmed_by = actor.strip()
            self._discovery_confirmed_at = _utc_now()
            self._discovery_notes = notes.strip() or (
                "Enabled after discovery confirmation."
                if enabled
                else "Disabled pending discovery confirmation."
            )
            return self.get_status()

    # ------------------------------------------------------------------
    # Supplier Directory
    # ------------------------------------------------------------------
    def create_supplier(
        self,
        name: str,
        actor: str,
        contact_name: str = "",
        contact_email: str = "",
        contact_phone: str = "",
        categories: list[str] | None = None,
        lead_time_days: int = 3,
        notes: str = "",
    ) -> SupplierRecord:
        self._require_enabled()
        if not name.strip():
            raise PurchasingError("Supplier name is required.", status_code=400)
        if lead_time_days < 0:
            raise PurchasingError("Lead time days cannot be negative.", status_code=400)
        with self._lock:
            supplier_id = f"sup-{uuid4().hex[:10]}"
            record = SupplierRecord(
                supplier_id=supplier_id,
                name=name.strip(),
                contact_name=contact_name.strip(),
                contact_email=contact_email.strip(),
                contact_phone=contact_phone.strip(),
                categories=[c.strip() for c in (categories or []) if c.strip()],
                lead_time_days=lead_time_days,
                notes=notes.strip(),
                active=True,
                created_by=actor.strip() or "staff",
            )
            self._suppliers[supplier_id] = record
            return record

    def update_supplier(
        self,
        supplier_id: str,
        *,
        name: str | None = None,
        contact_name: str | None = None,
        contact_email: str | None = None,
        contact_phone: str | None = None,
        categories: list[str] | None = None,
        lead_time_days: int | None = None,
        notes: str | None = None,
        active: bool | None = None,
    ) -> SupplierRecord:
        self._require_enabled()
        with self._lock:
            record = self._suppliers.get(supplier_id)
            if not record:
                raise PurchasingError(f"Supplier '{supplier_id}' not found.", status_code=404)
            if name is not None:
                if not name.strip():
                    raise PurchasingError("Supplier name cannot be empty.", status_code=400)
                record.name = name.strip()
            if contact_name is not None:
                record.contact_name = contact_name.strip()
            if contact_email is not None:
                record.contact_email = contact_email.strip()
            if contact_phone is not None:
                record.contact_phone = contact_phone.strip()
            if categories is not None:
                record.categories = [c.strip() for c in categories if c.strip()]
            if lead_time_days is not None:
                if lead_time_days < 0:
                    raise PurchasingError("Lead time days cannot be negative.", status_code=400)
                record.lead_time_days = lead_time_days
            if notes is not None:
                record.notes = notes.strip()
            if active is not None:
                record.active = active
            record.updated_at = _utc_now()
            return record

    def list_suppliers(self, active_only: bool = False) -> list[SupplierRecord]:
        with self._lock:
            items = list(self._suppliers.values())
            if active_only:
                items = [s for s in items if s.active]
            return sorted(items, key=lambda s: s.name.lower())

    def get_supplier(self, supplier_id: str) -> SupplierRecord:
        with self._lock:
            record = self._suppliers.get(supplier_id)
            if not record:
                raise PurchasingError(f"Supplier '{supplier_id}' not found.", status_code=404)
            return record

    # ------------------------------------------------------------------
    # Configurable Minimum Levels & Advisory Reorder Suggestions
    # ------------------------------------------------------------------
    def set_reorder_threshold(
        self,
        item_code: str,
        item_name: str,
        unit: str,
        min_level: float,
        target_level: float,
        actor: str,
        preferred_supplier_id: str | None = None,
    ) -> ReorderThreshold:
        self._require_enabled()
        code = item_code.strip().upper()
        if not code:
            raise PurchasingError("item_code is required.", status_code=400)
        if min_level < 0 or target_level < 0:
            raise PurchasingError("Threshold levels cannot be negative.", status_code=400)
        if target_level < min_level:
            raise PurchasingError("target_level must be >= min_level.", status_code=400)
        with self._lock:
            if preferred_supplier_id and preferred_supplier_id not in self._suppliers:
                raise PurchasingError(
                    f"Preferred supplier '{preferred_supplier_id}' not found.",
                    status_code=404,
                )
            threshold = ReorderThreshold(
                item_code=code,
                item_name=item_name.strip() or code,
                unit=unit.strip() or "each",
                min_level=float(min_level),
                target_level=float(target_level),
                preferred_supplier_id=preferred_supplier_id,
                updated_by=actor.strip() or "staff",
            )
            self._thresholds[code] = threshold
            return threshold

    def list_reorder_thresholds(self) -> list[ReorderThreshold]:
        with self._lock:
            return sorted(self._thresholds.values(), key=lambda t: t.item_code)

    def set_stock_balance(self, item_code: str, quantity: float) -> float:
        if quantity < 0:
            raise PurchasingError("Stock balance cannot be negative.", status_code=400)
        code = item_code.strip().upper()
        with self._lock:
            self._stock_balances[code] = float(quantity)
            return self._stock_balances[code]

    def get_stock_balance(self, item_code: str) -> float:
        with self._lock:
            return float(self._stock_balances.get(item_code.strip().upper(), 0.0))

    def get_reorder_suggestions(
        self,
        stock_overrides: dict[str, float] | None = None,
    ) -> list[dict[str, Any]]:
        """Return advisory-only reorder suggestions. Never creates or approves POs."""
        with self._lock:
            suggestions: list[dict[str, Any]] = []
            for code, threshold in sorted(self._thresholds.items()):
                if stock_overrides is not None and code in stock_overrides:
                    current_qty = float(stock_overrides[code])
                else:
                    current_qty = float(self._stock_balances.get(code, 0.0))
                if current_qty < threshold.min_level:
                    deficit = round(threshold.min_level - current_qty, 2)
                    suggested_qty = round(
                        max(threshold.target_level - current_qty, deficit), 2
                    )
                    supplier_name = None
                    if threshold.preferred_supplier_id:
                        sup = self._suppliers.get(threshold.preferred_supplier_id)
                        supplier_name = sup.name if sup else None
                    suggestions.append(
                        {
                            "item_code": threshold.item_code,
                            "item_name": threshold.item_name,
                            "unit": threshold.unit,
                            "current_on_hand": current_qty,
                            "min_level": threshold.min_level,
                            "target_level": threshold.target_level,
                            "deficit": deficit,
                            "suggested_order_qty": suggested_qty,
                            "preferred_supplier_id": threshold.preferred_supplier_id,
                            "preferred_supplier_name": supplier_name,
                            "advisory_only": True,
                            "auto_purchase_permitted": False,
                            "requires_explicit_authorization": True,
                        }
                    )
            return suggestions

    # ------------------------------------------------------------------
    # Purchase Orders, Explicit Authorization, Receiving & One-Time Posting
    # ------------------------------------------------------------------
    def _record_audit(
        self,
        po: PurchaseOrderRecord,
        actor: str,
        action: str,
        from_status: PurchaseOrderStatus | None,
        to_status: PurchaseOrderStatus | None,
        reason: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        po.audit_log.append(
            AuditEntry(
                event_id=f"evt-{uuid4().hex[:10]}",
                timestamp=_utc_now(),
                actor=actor,
                action=action,
                from_status=from_status.value if from_status else None,
                to_status=to_status.value if to_status else None,
                reason=reason,
                details=details or {},
            )
        )

    def _transition(self, po: PurchaseOrderRecord, target: PurchaseOrderStatus) -> None:
        if target not in VALID_PO_TRANSITIONS[po.status]:
            raise PurchasingError(
                f"Cannot transition purchase order '{po.po_id}' from "
                f"'{po.status.value}' to '{target.value}'.",
                status_code=409,
            )

    def create_purchase_order(
        self,
        supplier_id: str,
        lines: list[dict[str, Any]],
        actor: str,
        submit_for_approval: bool = True,
        notes: str = "",
    ) -> PurchaseOrderRecord:
        self._require_enabled()
        if not lines:
            raise PurchasingError("At least one purchase order line is required.", status_code=400)
        with self._lock:
            supplier = self._suppliers.get(supplier_id)
            if not supplier:
                raise PurchasingError(f"Supplier '{supplier_id}' not found.", status_code=404)
            if not supplier.active:
                raise PurchasingError(
                    f"Supplier '{supplier_id}' is inactive and cannot receive new orders.",
                    status_code=409,
                )
            po_lines: list[PurchaseOrderLine] = []
            for raw in lines:
                qty = float(raw.get("quantity_ordered", 0))
                cost = float(raw.get("unit_cost_usd", 0.0))
                code = str(raw.get("item_code", "")).strip().upper()
                name = str(raw.get("item_name", "")).strip() or code
                if not code:
                    raise PurchasingError("Line item_code is required.", status_code=400)
                if qty <= 0:
                    raise PurchasingError(
                        f"quantity_ordered for '{code}' must be > 0.", status_code=400
                    )
                if cost < 0:
                    raise PurchasingError(
                        f"unit_cost_usd for '{code}' cannot be negative.", status_code=400
                    )
                po_lines.append(
                    PurchaseOrderLine(
                        line_id=f"pol-{uuid4().hex[:8]}",
                        item_code=code,
                        item_name=name,
                        unit=str(raw.get("unit", "each")).strip() or "each",
                        quantity_ordered=qty,
                        unit_cost_usd=cost,
                    )
                )

            initial_status = (
                PurchaseOrderStatus.PENDING_APPROVAL
                if submit_for_approval
                else PurchaseOrderStatus.DRAFT
            )
            po_id = f"po-{uuid4().hex[:10]}"
            po = PurchaseOrderRecord(
                po_id=po_id,
                supplier_id=supplier.supplier_id,
                supplier_name=supplier.name,
                status=initial_status,
                lines=po_lines,
                created_by=actor.strip() or "staff",
                notes=notes.strip(),
            )
            self._record_audit(
                po,
                actor=po.created_by,
                action="po_created",
                from_status=None,
                to_status=initial_status,
                details={"line_count": len(po_lines), "total_ordered_usd": po.total_ordered_usd},
            )
            self._orders[po_id] = po
            return po

    def submit_purchase_order(self, po_id: str, actor: str) -> PurchaseOrderRecord:
        self._require_enabled()
        with self._lock:
            po = self._orders.get(po_id)
            if not po:
                raise PurchasingError(f"Purchase order '{po_id}' not found.", status_code=404)
            self._transition(po, PurchaseOrderStatus.PENDING_APPROVAL)
            prev = po.status
            po.status = PurchaseOrderStatus.PENDING_APPROVAL
            self._record_audit(
                po,
                actor=actor.strip() or "staff",
                action="po_submitted",
                from_status=prev,
                to_status=po.status,
            )
            return po

    def approve_purchase_order(
        self,
        po_id: str,
        approver: str,
        approver_role: str,
        explicit_authorization: bool = False,
        authorization_note: str = "",
    ) -> PurchaseOrderRecord:
        """Require explicit human authorization by an authorized role."""
        self._require_enabled()
        if approver_role.strip().lower() not in APPROVER_ROLES:
            raise PurchasingError(
                f"Role '{approver_role}' is not authorized to approve purchase orders.",
                status_code=403,
            )
        if not explicit_authorization:
            raise PurchasingError(
                "Explicit human authorization (explicit_authorization=true) is required; "
                "automatic purchasing is not permitted.",
                status_code=400,
            )
        if not approver.strip():
            raise PurchasingError("Approver identity is required.", status_code=400)
        with self._lock:
            po = self._orders.get(po_id)
            if not po:
                raise PurchasingError(f"Purchase order '{po_id}' not found.", status_code=404)
            self._transition(po, PurchaseOrderStatus.APPROVED)
            prev = po.status
            po.status = PurchaseOrderStatus.APPROVED
            po.approved_by = approver.strip()
            po.approved_at = _utc_now()
            po.authorization_note = authorization_note.strip()
            self._record_audit(
                po,
                actor=po.approved_by,
                action="po_approved",
                from_status=prev,
                to_status=po.status,
                reason=po.authorization_note,
                details={"explicit_authorization": True, "approver_role": approver_role},
            )
            return po

    def cancel_purchase_order(
        self, po_id: str, actor: str, reason: str = ""
    ) -> PurchaseOrderRecord:
        self._require_enabled()
        with self._lock:
            po = self._orders.get(po_id)
            if not po:
                raise PurchasingError(f"Purchase order '{po_id}' not found.", status_code=404)
            self._transition(po, PurchaseOrderStatus.CANCELLED)
            prev = po.status
            po.status = PurchaseOrderStatus.CANCELLED
            self._record_audit(
                po,
                actor=actor.strip() or "staff",
                action="po_cancelled",
                from_status=prev,
                to_status=po.status,
                reason=reason.strip(),
            )
            return po

    def receive_purchase_order(
        self,
        po_id: str,
        receiver: str,
        invoice_reference: str,
        received_quantities: dict[str, float] | None = None,
        lot_codes: dict[str, str] | None = None,
        expiry_dates: dict[str, str] | None = None,
        notes: str = "",
    ) -> PurchaseOrderRecord:
        self._require_enabled()
        if not invoice_reference.strip():
            raise PurchasingError(
                "invoice_reference is required when receiving a purchase order.",
                status_code=400,
            )
        with self._lock:
            po = self._orders.get(po_id)
            if not po:
                raise PurchasingError(f"Purchase order '{po_id}' not found.", status_code=404)
            self._transition(po, PurchaseOrderStatus.RECEIVED)

            qty_map = received_quantities or {}
            lot_map = lot_codes or {}
            exp_map = expiry_dates or {}

            for line in po.lines:
                raw_qty = qty_map.get(line.line_id, qty_map.get(line.item_code, line.quantity_ordered))
                qty_val = float(raw_qty)
                if qty_val < 0:
                    raise PurchasingError(
                        f"Received quantity for '{line.item_code}' cannot be negative.",
                        status_code=400,
                    )
                line.quantity_received = qty_val
                if line.line_id in lot_map or line.item_code in lot_map:
                    line.lot_code = lot_map.get(line.line_id, lot_map.get(line.item_code))
                if line.line_id in exp_map or line.item_code in exp_map:
                    line.expiry_date = exp_map.get(line.line_id, exp_map.get(line.item_code))

            prev = po.status
            po.status = PurchaseOrderStatus.RECEIVED
            po.received_by = receiver.strip() or "staff"
            po.received_at = _utc_now()
            po.invoice_reference = invoice_reference.strip()
            po.receiving_notes = notes.strip()
            self._record_audit(
                po,
                actor=po.received_by,
                action="po_received",
                from_status=prev,
                to_status=po.status,
                reason=po.receiving_notes,
                details={
                    "invoice_reference": po.invoice_reference,
                    "total_received_usd": po.total_received_usd,
                },
            )
            return po

    def post_purchase_order_to_inventory(
        self,
        po_id: str,
        actor: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Post received PO quantities to stock exactly once."""
        self._require_enabled()
        with self._lock:
            po = self._orders.get(po_id)
            if not po:
                raise PurchasingError(f"Purchase order '{po_id}' not found.", status_code=404)

            # Idempotent replay if already posted with the same key
            if po.status == PurchaseOrderStatus.POSTED:
                if idempotency_key and po.posting_idempotency_key == idempotency_key:
                    existing = [p.to_dict() for p in self._postings if p.po_id == po_id]
                    return {
                        "po": po.to_dict(),
                        "postings": existing,
                        "already_posted": True,
                    }
                raise PurchasingError(
                    f"Purchase order '{po_id}' has already been posted to inventory (one-time posting enforced).",
                    status_code=409,
                )

            self._transition(po, PurchaseOrderStatus.POSTED)
            created_postings: list[StockPostingRecord] = []
            for line in po.lines:
                if line.quantity_received > 0:
                    posting = StockPostingRecord(
                        posting_id=f"stk-{uuid4().hex[:10]}",
                        po_id=po.po_id,
                        supplier_id=po.supplier_id,
                        invoice_reference=po.invoice_reference or "",
                        item_code=line.item_code,
                        item_name=line.item_name,
                        unit=line.unit,
                        quantity_posted=line.quantity_received,
                        lot_code=line.lot_code,
                        expiry_date=line.expiry_date,
                        posted_by=actor.strip() or "staff",
                    )
                    self._postings.append(posting)
                    created_postings.append(posting)
                    self._stock_balances[line.item_code] = round(
                        self._stock_balances.get(line.item_code, 0.0) + line.quantity_received,
                        2,
                    )

            prev = po.status
            po.status = PurchaseOrderStatus.POSTED
            po.posted_by = actor.strip() or "staff"
            po.posted_at = _utc_now()
            po.posting_idempotency_key = idempotency_key
            self._record_audit(
                po,
                actor=po.posted_by,
                action="po_posted_to_inventory",
                from_status=prev,
                to_status=po.status,
                details={
                    "posting_count": len(created_postings),
                    "invoice_reference": po.invoice_reference,
                    "idempotency_key": idempotency_key,
                },
            )
            return {
                "po": po.to_dict(),
                "postings": [p.to_dict() for p in created_postings],
                "already_posted": False,
            }

    def list_purchase_orders(
        self,
        supplier_id: str | None = None,
        status: PurchaseOrderStatus | None = None,
    ) -> list[PurchaseOrderRecord]:
        with self._lock:
            items = list(self._orders.values())
            if supplier_id:
                items = [po for po in items if po.supplier_id == supplier_id]
            if status:
                items = [po for po in items if po.status == status]
            return sorted(items, key=lambda po: po.created_at, reverse=True)

    def get_purchase_order(self, po_id: str) -> PurchaseOrderRecord:
        with self._lock:
            po = self._orders.get(po_id)
            if not po:
                raise PurchasingError(f"Purchase order '{po_id}' not found.", status_code=404)
            return po

    def get_po_traceability(self, po_id: str) -> dict[str, Any]:
        with self._lock:
            po = self.get_purchase_order(po_id)
            postings = [p.to_dict() for p in self._postings if p.po_id == po_id]
            return {
                "po_id": po.po_id,
                "supplier_id": po.supplier_id,
                "supplier_name": po.supplier_name,
                "status": po.status.value,
                "invoice_reference": po.invoice_reference,
                "approved_by": po.approved_by,
                "approved_at": po.approved_at,
                "received_by": po.received_by,
                "received_at": po.received_at,
                "posted_by": po.posted_by,
                "posted_at": po.posted_at,
                "stock_postings": postings,
                "audit_trail": [e.to_dict() for e in po.audit_log],
                "finance_boundary": FINANCE_BOUNDARY_POLICY,
            }

    def list_stock_postings(self, po_id: str | None = None) -> list[StockPostingRecord]:
        with self._lock:
            if po_id:
                return [p for p in self._postings if p.po_id == po_id]
            return list(self._postings)


purchasing_restocking_service = PurchasingRestockingService()
