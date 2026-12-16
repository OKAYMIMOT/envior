"""PR 1.8 — 6.5 Donation Receiving, Inventory Posting, Monetary Log, and Purchasing.

Implements:
- In-kind donation lifecycle:
  announced -> scheduled (optional) -> received -> inspected ->
  accepted / partially_accepted / rejected -> posted -> acknowledged
- Idempotent, exactly-once inventory posting for accepted quantities only
  (rejected quantities never enter available stock).
- Traceable stock movements linking donation/receipt/lot/PO/invoice and ledger reconciliation.
- Monetary donation operational log explicitly separated from accounting-grade finance.
- Supplier directory, purchase order approval workflow (human authorization required),
  receiving with invoice reference, one-time stock posting, and advisory reorder suggestions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from threading import RLock
from typing import Any
from uuid import uuid4


FINANCE_BOUNDARY_NOTICE = (
    "Operational record only: Harborlight does not perform accounting-grade financial "
    "management, general ledger bookkeeping, or tax-deductibility determination."
)


class DonationStatus(str, Enum):
    ANNOUNCED = "announced"
    SCHEDULED = "scheduled"
    RECEIVED = "received"
    INSPECTED = "inspected"
    ACCEPTED = "accepted"
    PARTIALLY_ACCEPTED = "partially_accepted"
    REJECTED = "rejected"
    POSTED = "posted"
    ACKNOWLEDGED = "acknowledged"


class DonorType(str, Enum):
    INDIVIDUAL = "individual"
    GROCERY_PARTNER = "grocery_partner"
    COMMUNITY_DRIVE = "community_drive"
    FOOD_BANK = "food_bank"
    ORGANIZATION = "organization"
    OTHER = "other"


class ItemCondition(str, Enum):
    GOOD = "good"
    DAMAGED = "damaged"
    EXPIRED = "expired"
    PERISHABLE = "perishable"
    UNKNOWN = "unknown"


class PurchaseOrderStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    RECEIVED = "received"
    POSTED = "posted"
    CANCELLED = "cancelled"


VALID_DONATION_TRANSITIONS: dict[DonationStatus, set[DonationStatus]] = {
    DonationStatus.ANNOUNCED: {DonationStatus.SCHEDULED, DonationStatus.RECEIVED},
    DonationStatus.SCHEDULED: {DonationStatus.RECEIVED},
    DonationStatus.RECEIVED: {DonationStatus.INSPECTED},
    DonationStatus.INSPECTED: {
        DonationStatus.ACCEPTED,
        DonationStatus.PARTIALLY_ACCEPTED,
        DonationStatus.REJECTED,
    },
    DonationStatus.ACCEPTED: {DonationStatus.POSTED},
    DonationStatus.PARTIALLY_ACCEPTED: {DonationStatus.POSTED},
    DonationStatus.REJECTED: {DonationStatus.ACKNOWLEDGED},
    DonationStatus.POSTED: {DonationStatus.ACKNOWLEDGED},
    DonationStatus.ACKNOWLEDGED: set(),
}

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


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AuditEvent:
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
class DonationLineItem:
    line_id: str
    item_code: str
    item_name: str
    unit: str
    quantity_pledged: float
    quantity_received: float = 0.0
    quantity_accepted: float = 0.0
    quantity_rejected: float = 0.0
    condition: ItemCondition = ItemCondition.UNKNOWN
    lot_code: str | None = None
    expiry_date: str | None = None
    restrictions: str = ""
    disposition: str = "pending"

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_id": self.line_id,
            "item_code": self.item_code,
            "item_name": self.item_name,
            "unit": self.unit,
            "quantity_pledged": self.quantity_pledged,
            "quantity_received": self.quantity_received,
            "quantity_accepted": self.quantity_accepted,
            "quantity_rejected": self.quantity_rejected,
            "condition": self.condition.value,
            "lot_code": self.lot_code,
            "expiry_date": self.expiry_date,
            "restrictions": self.restrictions,
            "disposition": self.disposition,
        }


@dataclass
class DonationRecord:
    donation_id: str
    receipt_number: str
    donor_name: str
    donor_type: DonorType
    donation_date: str
    status: DonationStatus
    items: list[DonationLineItem]
    restrictions: str = ""
    receiver: str | None = None
    scheduled_for: str | None = None
    notes: str = ""
    posted_at: str | None = None
    posted_by: str | None = None
    posting_idempotency_key: str | None = None
    acknowledgement_id: str | None = None
    acknowledged_at: str | None = None
    created_at: str = field(default_factory=_utc_now)
    audit_log: list[AuditEvent] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "donation_id": self.donation_id,
            "receipt_number": self.receipt_number,
            "donor_name": self.donor_name,
            "donor_type": self.donor_type.value,
            "donation_date": self.donation_date,
            "status": self.status.value,
            "items": [item.to_dict() for item in self.items],
            "restrictions": self.restrictions,
            "receiver": self.receiver,
            "scheduled_for": self.scheduled_for,
            "notes": self.notes,
            "posted_at": self.posted_at,
            "posted_by": self.posted_by,
            "posting_idempotency_key": self.posting_idempotency_key,
            "acknowledgement_id": self.acknowledgement_id,
            "acknowledged_at": self.acknowledged_at,
            "created_at": self.created_at,
            "audit_log": [e.to_dict() for e in self.audit_log],
        }


@dataclass
class StockMovement:
    movement_id: str
    item_code: str
    item_name: str
    unit: str
    quantity: float
    source_type: str  # "donation" or "purchase_order"
    source_id: str
    receipt_reference: str
    lot_code: str | None
    expiry_date: str | None
    posted_by: str
    posted_at: str
    idempotency_key: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "movement_id": self.movement_id,
            "item_code": self.item_code,
            "item_name": self.item_name,
            "unit": self.unit,
            "quantity": self.quantity,
            "source_type": self.source_type,
            "source_id": self.source_id,
            "receipt_reference": self.receipt_reference,
            "lot_code": self.lot_code,
            "expiry_date": self.expiry_date,
            "posted_by": self.posted_by,
            "posted_at": self.posted_at,
            "idempotency_key": self.idempotency_key,
        }


@dataclass
class MonetaryDonationRecord:
    monetary_id: str
    donor_name: str
    donor_type: DonorType
    amount_usd: float
    received_date: str
    payment_method: str
    purpose_restriction: str
    recorded_by: str
    reference_number: str
    recorded_at: str = field(default_factory=_utc_now)
    accounting_boundary_notice: str = FINANCE_BOUNDARY_NOTICE

    def to_dict(self) -> dict[str, Any]:
        return {
            "monetary_id": self.monetary_id,
            "donor_name": self.donor_name,
            "donor_type": self.donor_type.value,
            "amount_usd": self.amount_usd,
            "received_date": self.received_date,
            "payment_method": self.payment_method,
            "purpose_restriction": self.purpose_restriction,
            "recorded_by": self.recorded_by,
            "reference_number": self.reference_number,
            "recorded_at": self.recorded_at,
            "accounting_boundary_notice": self.accounting_boundary_notice,
            "affects_physical_inventory": False,
        }


@dataclass
class SupplierRecord:
    supplier_id: str
    name: str
    contact_name: str
    contact_email: str
    categories: list[str]
    active: bool = True
    created_at: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "supplier_id": self.supplier_id,
            "name": self.name,
            "contact_name": self.contact_name,
            "contact_email": self.contact_email,
            "categories": list(self.categories),
            "active": self.active,
            "created_at": self.created_at,
        }


@dataclass
class PurchaseOrderLine:
    line_id: str
    item_code: str
    item_name: str
    unit: str
    quantity_ordered: float
    unit_cost_usd: float
    quantity_received: float = 0.0
    lot_code: str | None = None
    expiry_date: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_id": self.line_id,
            "item_code": self.item_code,
            "item_name": self.item_name,
            "unit": self.unit,
            "quantity_ordered": self.quantity_ordered,
            "unit_cost_usd": self.unit_cost_usd,
            "quantity_received": self.quantity_received,
            "lot_code": self.lot_code,
            "expiry_date": self.expiry_date,
        }


@dataclass
class PurchaseOrderRecord:
    po_id: str
    po_number: str
    supplier_id: str
    status: PurchaseOrderStatus
    lines: list[PurchaseOrderLine]
    requested_by: str
    approved_by: str | None = None
    approved_at: str | None = None
    invoice_reference: str | None = None
    received_by: str | None = None
    received_at: str | None = None
    posted_by: str | None = None
    posted_at: str | None = None
    posting_idempotency_key: str | None = None
    notes: str = ""
    created_at: str = field(default_factory=_utc_now)
    finance_boundary_notice: str = FINANCE_BOUNDARY_NOTICE
    audit_log: list[AuditEvent] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        total_estimated = round(
            sum(line.quantity_ordered * line.unit_cost_usd for line in self.lines), 2
        )
        return {
            "po_id": self.po_id,
            "po_number": self.po_number,
            "supplier_id": self.supplier_id,
            "status": self.status.value,
            "lines": [line.to_dict() for line in self.lines],
            "total_estimated_usd": total_estimated,
            "requested_by": self.requested_by,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "invoice_reference": self.invoice_reference,
            "received_by": self.received_by,
            "received_at": self.received_at,
            "posted_by": self.posted_by,
            "posted_at": self.posted_at,
            "posting_idempotency_key": self.posting_idempotency_key,
            "notes": self.notes,
            "created_at": self.created_at,
            "finance_boundary_notice": self.finance_boundary_notice,
            "audit_log": [e.to_dict() for e in self.audit_log],
        }


class DonationPurchasingError(ValueError):
    """Domain error with HTTP status code hint."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class DonationPurchasingService:
    """Thread-safe in-memory service for PR 1.8 donation receiving and purchasing."""

    def __init__(self) -> None:
        self._lock = RLock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._donations: dict[str, DonationRecord] = {}
            self._monetary: dict[str, MonetaryDonationRecord] = {}
            self._suppliers: dict[str, SupplierRecord] = {}
            self._purchase_orders: dict[str, PurchaseOrderRecord] = {}
            self._stock_balances: dict[str, float] = {}
            self._stock_metadata: dict[str, dict[str, str]] = {}
            self._min_thresholds: dict[str, float] = {}
            self._movements: list[StockMovement] = []
            self._idempotency_keys: dict[str, list[StockMovement]] = {}
            self._receipt_seq = 1000
            self._po_seq = 5000

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _next_receipt_number(self) -> str:
        self._receipt_seq += 1
        return f"DON-{self._receipt_seq}"

    def _next_po_number(self) -> str:
        self._po_seq += 1
        return f"PO-{self._po_seq}"

    def _record_audit(
        self,
        audit_log: list[AuditEvent],
        *,
        actor: str,
        action: str,
        from_status: str | None,
        to_status: str | None,
        reason: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        audit_log.append(
            AuditEvent(
                event_id=f"evt-{uuid4().hex[:10]}",
                timestamp=_utc_now(),
                actor=actor,
                action=action,
                from_status=from_status,
                to_status=to_status,
                reason=reason,
                details=details or {},
            )
        )

    def _get_donation(self, donation_id: str) -> DonationRecord:
        record = self._donations.get(donation_id)
        if not record:
            raise DonationPurchasingError(f"Donation '{donation_id}' not found", 404)
        return record

    def _get_po(self, po_id: str) -> PurchaseOrderRecord:
        record = self._purchase_orders.get(po_id)
        if not record:
            raise DonationPurchasingError(f"Purchase order '{po_id}' not found", 404)
        return record

    def _transition_donation(
        self, record: DonationRecord, target: DonationStatus, actor: str, action: str, reason: str = ""
    ) -> None:
        allowed = VALID_DONATION_TRANSITIONS[record.status]
        if target not in allowed:
            raise DonationPurchasingError(
                f"Invalid donation transition from '{record.status.value}' to '{target.value}'",
                409,
            )
        prev = record.status.value
        record.status = target
        self._record_audit(
            record.audit_log,
            actor=actor,
            action=action,
            from_status=prev,
            to_status=target.value,
            reason=reason,
        )

    def _transition_po(
        self, record: PurchaseOrderRecord, target: PurchaseOrderStatus, actor: str, action: str, reason: str = ""
    ) -> None:
        allowed = VALID_PO_TRANSITIONS[record.status]
        if target not in allowed:
            raise DonationPurchasingError(
                f"Invalid purchase order transition from '{record.status.value}' to '{target.value}'",
                409,
            )
        prev = record.status.value
        record.status = target
        self._record_audit(
            record.audit_log,
            actor=actor,
            action=action,
            from_status=prev,
            to_status=target.value,
            reason=reason,
        )

    # ------------------------------------------------------------------
    # In-Kind Donations
    # ------------------------------------------------------------------
    def create_donation(
        self,
        *,
        donor_name: str,
        donor_type: DonorType,
        donation_date: str,
        items: list[dict[str, Any]],
        actor: str,
        restrictions: str = "",
        scheduled_for: str | None = None,
        notes: str = "",
    ) -> DonationRecord:
        if not donor_name.strip():
            raise DonationPurchasingError("donor_name is required", 422)
        if not items:
            raise DonationPurchasingError("At least one donation line item is required", 422)

        parsed_items: list[DonationLineItem] = []
        for idx, raw in enumerate(items):
            qty = float(raw.get("quantity_pledged", 0))
            if qty <= 0:
                raise DonationPurchasingError(
                    f"Item {idx} quantity_pledged must be > 0", 422
                )
            item_code = str(raw.get("item_code", "")).strip()
            item_name = str(raw.get("item_name", "")).strip()
            unit = str(raw.get("unit", "each")).strip() or "each"
            if not item_code or not item_name:
                raise DonationPurchasingError(
                    f"Item {idx} requires item_code and item_name", 422
                )
            cond_raw = raw.get("condition", ItemCondition.UNKNOWN.value)
            try:
                condition = ItemCondition(cond_raw)
            except ValueError as exc:
                raise DonationPurchasingError(f"Invalid condition '{cond_raw}'", 422) from exc

            parsed_items.append(
                DonationLineItem(
                    line_id=f"dline-{uuid4().hex[:8]}",
                    item_code=item_code,
                    item_name=item_name,
                    unit=unit,
                    quantity_pledged=qty,
                    condition=condition,
                    lot_code=raw.get("lot_code"),
                    expiry_date=raw.get("expiry_date"),
                    restrictions=str(raw.get("restrictions", "")),
                )
            )

        with self._lock:
            initial_status = (
                DonationStatus.SCHEDULED if scheduled_for else DonationStatus.ANNOUNCED
            )
            record = DonationRecord(
                donation_id=f"don-{uuid4().hex[:10]}",
                receipt_number=self._next_receipt_number(),
                donor_name=donor_name.strip(),
                donor_type=donor_type,
                donation_date=donation_date,
                status=initial_status,
                items=parsed_items,
                restrictions=restrictions.strip(),
                scheduled_for=scheduled_for,
                notes=notes.strip(),
            )
            self._record_audit(
                record.audit_log,
                actor=actor,
                action="create_donation",
                from_status=None,
                to_status=initial_status.value,
                reason="Donation announced/scheduled",
            )
            self._donations[record.donation_id] = record
            return record

    def list_donations(self, status: DonationStatus | None = None) -> list[DonationRecord]:
        with self._lock:
            records = list(self._donations.values())
            if status is not None:
                records = [r for r in records if r.status == status]
            return records

    def get_donation(self, donation_id: str) -> DonationRecord:
        with self._lock:
            return self._get_donation(donation_id)

    def schedule_donation(
        self, donation_id: str, *, scheduled_for: str, actor: str, notes: str = ""
    ) -> DonationRecord:
        with self._lock:
            record = self._get_donation(donation_id)
            record.scheduled_for = scheduled_for
            if notes:
                record.notes = notes
            self._transition_donation(
                record, DonationStatus.SCHEDULED, actor, "schedule_donation", reason=scheduled_for
            )
            return record

    def receive_donation(
        self,
        donation_id: str,
        *,
        receiver: str,
        received_quantities: dict[str, float] | None = None,
        notes: str = "",
    ) -> DonationRecord:
        if not receiver.strip():
            raise DonationPurchasingError("receiver is required", 422)
        with self._lock:
            record = self._get_donation(donation_id)
            for item in record.items:
                if received_quantities and item.line_id in received_quantities:
                    qty = float(received_quantities[item.line_id])
                else:
                    qty = item.quantity_pledged
                if qty < 0:
                    raise DonationPurchasingError("quantity_received cannot be negative", 422)
                item.quantity_received = qty
            record.receiver = receiver.strip()
            if notes:
                record.notes = notes
            self._transition_donation(
                record, DonationStatus.RECEIVED, receiver.strip(), "receive_donation", reason=notes
            )
            return record

    def inspect_donation(
        self,
        donation_id: str,
        *,
        inspector: str,
        inspections: list[dict[str, Any]],
        notes: str = "",
    ) -> DonationRecord:
        """Inspect received items and decide accepted / partially_accepted / rejected."""
        if not inspector.strip():
            raise DonationPurchasingError("inspector is required", 422)
        with self._lock:
            record = self._get_donation(donation_id)
            if record.status != DonationStatus.RECEIVED:
                raise DonationPurchasingError(
                    f"Donation must be in 'received' status before inspection (current: '{record.status.value}')",
                    409,
                )

            by_line = {item.line_id: item for item in record.items}
            if not inspections:
                raise DonationPurchasingError("inspections list is required", 422)

            for entry in inspections:
                line_id = entry.get("line_id")
                if line_id not in by_line:
                    raise DonationPurchasingError(f"Unknown line_id '{line_id}'", 404)
                item = by_line[line_id]
                acc = float(entry.get("quantity_accepted", 0))
                rej = float(entry.get("quantity_rejected", 0))
                if acc < 0 or rej < 0:
                    raise DonationPurchasingError("Accepted and rejected quantities must be >= 0", 422)
                if round(acc + rej, 6) > round(item.quantity_received, 6):
                    raise DonationPurchasingError(
                        f"Accepted ({acc}) + rejected ({rej}) exceeds received ({item.quantity_received}) for {item.item_code}",
                        422,
                    )
                if "condition" in entry and entry["condition"]:
                    try:
                        item.condition = ItemCondition(entry["condition"])
                    except ValueError as exc:
                        raise DonationPurchasingError(
                            f"Invalid condition '{entry['condition']}'", 422
                        ) from exc
                if "lot_code" in entry:
                    item.lot_code = entry["lot_code"]
                if "expiry_date" in entry:
                    item.expiry_date = entry["expiry_date"]
                item.quantity_accepted = acc
                item.quantity_rejected = rej
                if acc > 0 and rej == 0:
                    item.disposition = "accepted"
                elif acc > 0 and rej > 0:
                    item.disposition = "partially_accepted"
                elif acc == 0 and rej > 0:
                    item.disposition = "rejected"
                else:
                    item.disposition = "no_stock"

            # Transition received -> inspected -> final disposition
            self._transition_donation(
                record, DonationStatus.INSPECTED, inspector.strip(), "inspect_donation", reason=notes
            )
            total_accepted = sum(i.quantity_accepted for i in record.items)
            total_rejected = sum(i.quantity_rejected for i in record.items)

            if total_accepted == 0:
                target = DonationStatus.REJECTED
            elif total_rejected > 0:
                target = DonationStatus.PARTIALLY_ACCEPTED
            else:
                target = DonationStatus.ACCEPTED

            self._transition_donation(
                record,
                target,
                inspector.strip(),
                "finalize_inspection",
                reason=f"accepted={total_accepted}, rejected={total_rejected}",
            )
            return record

    def post_donation_to_inventory(
        self,
        donation_id: str,
        *,
        actor: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Post accepted quantities to inventory exactly once. Rejected quantities never post."""
        with self._lock:
            record = self._get_donation(donation_id)
            effective_key = idempotency_key or f"donation-post:{donation_id}"

            # Idempotent replay check: if already posted, return existing movements without double posting
            if record.status in {DonationStatus.POSTED, DonationStatus.ACKNOWLEDGED}:
                existing = self._idempotency_keys.get(record.posting_idempotency_key or effective_key, [])
                return {
                    "donation": record.to_dict(),
                    "movements": [m.to_dict() for m in existing],
                    "idempotent_replay": True,
                }
            if effective_key in self._idempotency_keys:
                existing = self._idempotency_keys[effective_key]
                return {
                    "donation": record.to_dict(),
                    "movements": [m.to_dict() for m in existing],
                    "idempotent_replay": True,
                }

            if record.status == DonationStatus.REJECTED:
                raise DonationPurchasingError(
                    "Rejected donations cannot be posted to available inventory", 409
                )
            if record.status not in {DonationStatus.ACCEPTED, DonationStatus.PARTIALLY_ACCEPTED}:
                raise DonationPurchasingError(
                    f"Donation must be accepted or partially_accepted before posting (current: '{record.status.value}')",
                    409,
                )

            now = _utc_now()
            created_movements: list[StockMovement] = []
            for item in record.items:
                if item.quantity_accepted <= 0:
                    continue
                movement = StockMovement(
                    movement_id=f"mov-{uuid4().hex[:10]}",
                    item_code=item.item_code,
                    item_name=item.item_name,
                    unit=item.unit,
                    quantity=item.quantity_accepted,
                    source_type="donation",
                    source_id=record.donation_id,
                    receipt_reference=record.receipt_number,
                    lot_code=item.lot_code,
                    expiry_date=item.expiry_date,
                    posted_by=actor,
                    posted_at=now,
                    idempotency_key=effective_key,
                )
                self._movements.append(movement)
                created_movements.append(movement)
                self._stock_balances[item.item_code] = round(
                    self._stock_balances.get(item.item_code, 0.0) + item.quantity_accepted, 6
                )
                self._stock_metadata[item.item_code] = {
                    "item_name": item.item_name,
                    "unit": item.unit,
                }

            self._idempotency_keys[effective_key] = created_movements
            record.posted_at = now
            record.posted_by = actor
            record.posting_idempotency_key = effective_key
            self._transition_donation(
                record,
                DonationStatus.POSTED,
                actor,
                "post_donation_to_inventory",
                reason=f"Posted {len(created_movements)} accepted line(s)",
            )
            return {
                "donation": record.to_dict(),
                "movements": [m.to_dict() for m in created_movements],
                "idempotent_replay": False,
            }

    def acknowledge_donation(self, donation_id: str, *, actor: str) -> dict[str, Any]:
        with self._lock:
            record = self._get_donation(donation_id)
            if record.status == DonationStatus.ACKNOWLEDGED:
                return self._build_acknowledgement(record)
            self._transition_donation(
                record, DonationStatus.ACKNOWLEDGED, actor, "acknowledge_donation"
            )
            record.acknowledgement_id = f"ACK-{record.receipt_number}"
            record.acknowledged_at = _utc_now()
            return self._build_acknowledgement(record)

    def _build_acknowledgement(self, record: DonationRecord) -> dict[str, Any]:
        accepted_items = [
            {
                "item_code": i.item_code,
                "item_name": i.item_name,
                "unit": i.unit,
                "quantity_accepted": i.quantity_accepted,
            }
            for i in record.items
            if i.quantity_accepted > 0
        ]
        return {
            "acknowledgement_id": record.acknowledgement_id,
            "donation_id": record.donation_id,
            "receipt_number": record.receipt_number,
            "donor_name": record.donor_name,
            "donation_date": record.donation_date,
            "acknowledged_at": record.acknowledged_at,
            "accepted_items": accepted_items,
            "notice": FINANCE_BOUNDARY_NOTICE,
        }

    # ------------------------------------------------------------------
    # Monetary Donations (Distinct from Accounting-Grade Finance)
    # ------------------------------------------------------------------
    def record_monetary_donation(
        self,
        *,
        donor_name: str,
        donor_type: DonorType,
        amount_usd: float,
        received_date: str,
        payment_method: str,
        recorded_by: str,
        purpose_restriction: str = "",
        reference_number: str = "",
    ) -> MonetaryDonationRecord:
        if not donor_name.strip():
            raise DonationPurchasingError("donor_name is required", 422)
        if amount_usd <= 0:
            raise DonationPurchasingError("amount_usd must be > 0", 422)
        with self._lock:
            record = MonetaryDonationRecord(
                monetary_id=f"mon-{uuid4().hex[:10]}",
                donor_name=donor_name.strip(),
                donor_type=donor_type,
                amount_usd=round(float(amount_usd), 2),
                received_date=received_date,
                payment_method=payment_method.strip() or "unspecified",
                purpose_restriction=purpose_restriction.strip(),
                recorded_by=recorded_by.strip(),
                reference_number=reference_number.strip() or f"MON-{uuid4().hex[:6].upper()}",
            )
            self._monetary[record.monetary_id] = record
            return record

    def list_monetary_donations(self) -> list[MonetaryDonationRecord]:
        with self._lock:
            return list(self._monetary.values())

    # ------------------------------------------------------------------
    # Suppliers, Purchase Orders, and Reorder Suggestions
    # ------------------------------------------------------------------
    def create_supplier(
        self,
        *,
        name: str,
        contact_name: str,
        contact_email: str,
        categories: list[str] | None = None,
    ) -> SupplierRecord:
        if not name.strip():
            raise DonationPurchasingError("Supplier name is required", 422)
        with self._lock:
            record = SupplierRecord(
                supplier_id=f"sup-{uuid4().hex[:10]}",
                name=name.strip(),
                contact_name=contact_name.strip(),
                contact_email=contact_email.strip(),
                categories=[c.strip() for c in (categories or []) if c.strip()],
            )
            self._suppliers[record.supplier_id] = record
            return record

    def list_suppliers(self) -> list[SupplierRecord]:
        with self._lock:
            return list(self._suppliers.values())

    def create_purchase_order(
        self,
        *,
        supplier_id: str,
        lines: list[dict[str, Any]],
        requested_by: str,
        submit_for_approval: bool = True,
        notes: str = "",
    ) -> PurchaseOrderRecord:
        with self._lock:
            if supplier_id not in self._suppliers:
                raise DonationPurchasingError(f"Supplier '{supplier_id}' not found", 404)
            if not lines:
                raise DonationPurchasingError("Purchase order requires at least one line item", 422)
            parsed_lines: list[PurchaseOrderLine] = []
            for idx, raw in enumerate(lines):
                qty = float(raw.get("quantity_ordered", 0))
                cost = float(raw.get("unit_cost_usd", 0))
                if qty <= 0 or cost < 0:
                    raise DonationPurchasingError(
                        f"PO line {idx} requires quantity_ordered > 0 and unit_cost_usd >= 0", 422
                    )
                item_code = str(raw.get("item_code", "")).strip()
                item_name = str(raw.get("item_name", "")).strip()
                unit = str(raw.get("unit", "each")).strip() or "each"
                if not item_code or not item_name:
                    raise DonationPurchasingError(
                        f"PO line {idx} requires item_code and item_name", 422
                    )
                parsed_lines.append(
                    PurchaseOrderLine(
                        line_id=f"pol-{uuid4().hex[:8]}",
                        item_code=item_code,
                        item_name=item_name,
                        unit=unit,
                        quantity_ordered=qty,
                        unit_cost_usd=round(cost, 2),
                    )
                )

            initial_status = (
                PurchaseOrderStatus.PENDING_APPROVAL
                if submit_for_approval
                else PurchaseOrderStatus.DRAFT
            )
            po = PurchaseOrderRecord(
                po_id=f"po-{uuid4().hex[:10]}",
                po_number=self._next_po_number(),
                supplier_id=supplier_id,
                status=initial_status,
                lines=parsed_lines,
                requested_by=requested_by,
                notes=notes.strip(),
            )
            self._record_audit(
                po.audit_log,
                actor=requested_by,
                action="create_purchase_order",
                from_status=None,
                to_status=initial_status.value,
                reason="Created purchase order (explicit human approval required)",
            )
            self._purchase_orders[po.po_id] = po
            return po

    def list_purchase_orders(self) -> list[PurchaseOrderRecord]:
        with self._lock:
            return list(self._purchase_orders.values())

    def approve_purchase_order(
        self, po_id: str, *, approver: str, reason: str = ""
    ) -> PurchaseOrderRecord:
        if not approver.strip():
            raise DonationPurchasingError("Explicit human approver is required", 422)
        with self._lock:
            po = self._get_po(po_id)
            if po.status == PurchaseOrderStatus.DRAFT:
                self._transition_po(
                    po, PurchaseOrderStatus.PENDING_APPROVAL, approver.strip(), "submit_po"
                )
            self._transition_po(
                po, PurchaseOrderStatus.APPROVED, approver.strip(), "approve_po", reason=reason
            )
            po.approved_by = approver.strip()
            po.approved_at = _utc_now()
            return po

    def receive_purchase_order(
        self,
        po_id: str,
        *,
        receiver: str,
        invoice_reference: str,
        received_lines: list[dict[str, Any]] | None = None,
    ) -> PurchaseOrderRecord:
        if not invoice_reference.strip():
            raise DonationPurchasingError("invoice_reference is required for PO receiving", 422)
        with self._lock:
            po = self._get_po(po_id)
            if po.status != PurchaseOrderStatus.APPROVED or not po.approved_by:
                raise DonationPurchasingError(
                    "Purchase order must have explicit human approval before receiving", 409
                )
            by_line = {line.line_id: line for line in po.lines}
            if received_lines:
                for entry in received_lines:
                    line_id = entry.get("line_id")
                    if line_id not in by_line:
                        raise DonationPurchasingError(f"Unknown PO line_id '{line_id}'", 404)
                    line = by_line[line_id]
                    qty = float(entry.get("quantity_received", 0))
                    if qty < 0:
                        raise DonationPurchasingError("quantity_received must be >= 0", 422)
                    line.quantity_received = qty
                    if "lot_code" in entry:
                        line.lot_code = entry["lot_code"]
                    if "expiry_date" in entry:
                        line.expiry_date = entry["expiry_date"]
            else:
                for line in po.lines:
                    line.quantity_received = line.quantity_ordered

            po.invoice_reference = invoice_reference.strip()
            po.received_by = receiver.strip()
            po.received_at = _utc_now()
            self._transition_po(
                po,
                PurchaseOrderStatus.RECEIVED,
                receiver.strip(),
                "receive_purchase_order",
                reason=f"invoice={po.invoice_reference}",
            )
            return po

    def post_purchase_order_to_inventory(
        self,
        po_id: str,
        *,
        actor: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            po = self._get_po(po_id)
            effective_key = idempotency_key or f"po-post:{po_id}"

            if po.status == PurchaseOrderStatus.POSTED:
                existing = self._idempotency_keys.get(po.posting_idempotency_key or effective_key, [])
                return {
                    "purchase_order": po.to_dict(),
                    "movements": [m.to_dict() for m in existing],
                    "idempotent_replay": True,
                }
            if effective_key in self._idempotency_keys:
                existing = self._idempotency_keys[effective_key]
                return {
                    "purchase_order": po.to_dict(),
                    "movements": [m.to_dict() for m in existing],
                    "idempotent_replay": True,
                }
            if po.status != PurchaseOrderStatus.RECEIVED:
                raise DonationPurchasingError(
                    f"Purchase order must be received before posting (current: '{po.status.value}')",
                    409,
                )

            now = _utc_now()
            created_movements: list[StockMovement] = []
            for line in po.lines:
                if line.quantity_received <= 0:
                    continue
                movement = StockMovement(
                    movement_id=f"mov-{uuid4().hex[:10]}",
                    item_code=line.item_code,
                    item_name=line.item_name,
                    unit=line.unit,
                    quantity=line.quantity_received,
                    source_type="purchase_order",
                    source_id=po.po_id,
                    receipt_reference=po.invoice_reference or po.po_number,
                    lot_code=line.lot_code,
                    expiry_date=line.expiry_date,
                    posted_by=actor,
                    posted_at=now,
                    idempotency_key=effective_key,
                )
                self._movements.append(movement)
                created_movements.append(movement)
                self._stock_balances[line.item_code] = round(
                    self._stock_balances.get(line.item_code, 0.0) + line.quantity_received, 6
                )
                self._stock_metadata[line.item_code] = {
                    "item_name": line.item_name,
                    "unit": line.unit,
                }

            self._idempotency_keys[effective_key] = created_movements
            po.posted_by = actor
            po.posted_at = now
            po.posting_idempotency_key = effective_key
            self._transition_po(
                po,
                PurchaseOrderStatus.POSTED,
                actor,
                "post_purchase_order_to_inventory",
                reason=f"Posted {len(created_movements)} PO line(s)",
            )
            return {
                "purchase_order": po.to_dict(),
                "movements": [m.to_dict() for m in created_movements],
                "idempotent_replay": False,
            }

    # ------------------------------------------------------------------
    # Thresholds, Reorder Suggestions (Advisory), & Ledger Reconciliation
    # ------------------------------------------------------------------
    def set_min_threshold(self, item_code: str, min_quantity: float, item_name: str = "", unit: str = "each") -> dict[str, Any]:
        if min_quantity < 0:
            raise DonationPurchasingError("min_quantity must be >= 0", 422)
        with self._lock:
            code = item_code.strip()
            self._min_thresholds[code] = float(min_quantity)
            if code not in self._stock_metadata and item_name:
                self._stock_metadata[code] = {"item_name": item_name, "unit": unit}
            return {
                "item_code": code,
                "min_quantity": self._min_thresholds[code],
                "current_available": self._stock_balances.get(code, 0.0),
            }

    def get_reorder_suggestions(self) -> list[dict[str, Any]]:
        """Advisory reorder suggestions only; never creates or approves a PO automatically."""
        with self._lock:
            suggestions: list[dict[str, Any]] = []
            for item_code, min_qty in sorted(self._min_thresholds.items()):
                available = self._stock_balances.get(item_code, 0.0)
                if available < min_qty:
                    meta = self._stock_metadata.get(item_code, {"item_name": item_code, "unit": "each"})
                    suggestions.append(
                        {
                            "item_code": item_code,
                            "item_name": meta["item_name"],
                            "unit": meta["unit"],
                            "available_quantity": available,
                            "min_threshold": min_qty,
                            "suggested_order_quantity": round(min_qty - available, 6),
                            "advisory_only": True,
                            "requires_human_approval": True,
                        }
                    )
            return suggestions

    def reconcile_inventory(self) -> dict[str, Any]:
        """Prove that available stock balances match the exact sum of posted movements."""
        with self._lock:
            computed: dict[str, float] = {}
            for mov in self._movements:
                computed[mov.item_code] = round(computed.get(mov.item_code, 0.0) + mov.quantity, 6)

            all_codes = sorted(set(self._stock_balances.keys()) | set(computed.keys()))
            discrepancies: list[dict[str, Any]] = []
            items_summary: list[dict[str, Any]] = []
            for code in all_codes:
                bal = round(self._stock_balances.get(code, 0.0), 6)
                calc = round(computed.get(code, 0.0), 6)
                if bal != calc:
                    discrepancies.append({"item_code": code, "balance": bal, "ledger_sum": calc})
                meta = self._stock_metadata.get(code, {"item_name": code, "unit": "each"})
                items_summary.append(
                    {
                        "item_code": code,
                        "item_name": meta["item_name"],
                        "unit": meta["unit"],
                        "available_quantity": bal,
                        "ledger_sum": calc,
                    }
                )

            total_rejected = round(
                sum(
                    item.quantity_rejected
                    for don in self._donations.values()
                    for item in don.items
                ),
                6,
            )

            return {
                "reconciled": len(discrepancies) == 0,
                "discrepancies": discrepancies,
                "movement_count": len(self._movements),
                "items": items_summary,
                "rejected_quantity_excluded_from_stock": total_rejected,
            }


donation_purchasing_service = DonationPurchasingService()
