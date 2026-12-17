"""PR 1.37 (PR 08) — Donation receiving and inventory posting.

Implements:
- Donation lifecycle and receiving record:
  received -> inspected -> accepted / partially_accepted / rejected -> posted -> acknowledged
- Donor/source, date, items, units, quantities, condition, restrictions, receiver,
  and acceptance/rejection/partial acceptance decisions.
- Exactly-once posting of accepted quantities into the canonical InventoryLedger
  (rejected stock never becomes available; duplicates cannot post twice).
- Full traceability linking receipt, lot, InventoryLedger stock movements, and distribution.
- Acknowledgement output generated only when explicitly approved.
- Monetary donations recorded separately with an explicit non-accounting finance boundary.
- Ledger reconciliation between posted donation records and InventoryLedger movements.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from threading import RLock
from typing import Any
from uuid import uuid4

from app.inventory_ledger import (
    InventoryLedgerService,
    ItemNotFoundError,
    MovementType,
    ReasonCode,
)


MONETARY_FINANCE_BOUNDARY_NOTICE = (
    "Operational donation log only — NOT accounting-grade finance, general ledger "
    "bookkeeping, or a formal tax-deductible receipt."
)


class ReceivingStatus(str, Enum):
    RECEIVED = "received"
    INSPECTED = "inspected"
    ACCEPTED = "accepted"
    PARTIALLY_ACCEPTED = "partially_accepted"
    REJECTED = "rejected"
    POSTED = "posted"
    ACKNOWLEDGED = "acknowledged"


class LineDecision(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    PARTIALLY_ACCEPTED = "partially_accepted"
    REJECTED = "rejected"


class ItemCondition(str, Enum):
    GOOD = "good"
    FAIR = "fair"
    PERISHABLE = "perishable"
    DAMAGED = "damaged"
    EXPIRED = "expired"


class DonationReceivingError(Exception):
    """Domain error for donation receiving and inventory posting."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fingerprint(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class DonationLine:
    line_id: str
    item_id: str
    item_name: str
    sku: str
    category: str
    unit: str
    location: str
    received_qty: int
    condition: ItemCondition
    restrictions: str = ""
    lot_number: str = ""
    decision: LineDecision = LineDecision.PENDING
    accepted_qty: int = 0
    rejected_qty: int = 0
    decision_reason: str = ""
    movement_id: str | None = None
    distribution_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_id": self.line_id,
            "item_id": self.item_id,
            "item_name": self.item_name,
            "sku": self.sku,
            "category": self.category,
            "unit": self.unit,
            "location": self.location,
            "received_qty": self.received_qty,
            "condition": self.condition.value,
            "restrictions": self.restrictions,
            "lot_number": self.lot_number,
            "decision": self.decision.value,
            "accepted_qty": self.accepted_qty,
            "rejected_qty": self.rejected_qty,
            "decision_reason": self.decision_reason,
            "movement_id": self.movement_id,
            "distribution_ids": list(self.distribution_ids),
        }


@dataclass
class AuditEntry:
    event_id: str
    timestamp: str
    actor: str
    action: str
    from_status: str | None
    to_status: str | None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "actor": self.actor,
            "action": self.action,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "note": self.note,
        }


@dataclass
class DonationReceipt:
    receipt_id: str
    donor_name: str
    donor_source: str
    received_date: str
    receiver: str
    restrictions: str
    status: ReceivingStatus
    lines: list[DonationLine]
    created_at: str
    updated_at: str
    posted_at: str | None = None
    posted_by: str | None = None
    posting_idempotency_key: str | None = None
    acknowledgement_approved: bool = False
    acknowledgement_approved_by: str | None = None
    acknowledgement_text: str | None = None
    acknowledged_at: str | None = None
    audit_trail: list[AuditEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "receipt_id": self.receipt_id,
            "donor_name": self.donor_name,
            "donor_source": self.donor_source,
            "received_date": self.received_date,
            "receiver": self.receiver,
            "restrictions": self.restrictions,
            "status": self.status.value,
            "lines": [line.to_dict() for line in self.lines],
            "total_received_qty": sum(l.received_qty for l in self.lines),
            "total_accepted_qty": sum(l.accepted_qty for l in self.lines),
            "total_rejected_qty": sum(l.rejected_qty for l in self.lines),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "posted_at": self.posted_at,
            "posted_by": self.posted_by,
            "posting_idempotency_key": self.posting_idempotency_key,
            "acknowledgement_approved": self.acknowledgement_approved,
            "acknowledgement_approved_by": self.acknowledgement_approved_by,
            "acknowledgement_text": self.acknowledgement_text,
            "acknowledged_at": self.acknowledged_at,
            "audit_trail": [e.to_dict() for e in self.audit_trail],
        }


@dataclass
class MonetaryDonationRecord:
    monetary_id: str
    donor_name: str
    donor_source: str
    received_date: str
    amount_cents: int
    currency: str
    payment_method: str
    purpose_restriction: str
    recorded_by: str
    created_at: str
    accounting_grade: bool = False
    finance_boundary_notice: str = MONETARY_FINANCE_BOUNDARY_NOTICE

    def to_dict(self) -> dict[str, Any]:
        return {
            "monetary_id": self.monetary_id,
            "donor_name": self.donor_name,
            "donor_source": self.donor_source,
            "received_date": self.received_date,
            "amount_cents": self.amount_cents,
            "amount_display": f"${self.amount_cents / 100:.2f}",
            "currency": self.currency,
            "payment_method": self.payment_method,
            "purpose_restriction": self.purpose_restriction,
            "recorded_by": self.recorded_by,
            "created_at": self.created_at,
            "accounting_grade": self.accounting_grade,
            "finance_boundary_notice": self.finance_boundary_notice,
        }


class DonationReceivingService:
    """Manages PR 08 donation receiving, inventory posting, traceability, and reconciliation."""

    def __init__(self, ledger: InventoryLedgerService) -> None:
        self._ledger = ledger
        self._lock = RLock()
        self._receipts: dict[str, DonationReceipt] = {}
        self._posting_keys: dict[str, tuple[str, str]] = {}
        self._monetary_records: dict[str, MonetaryDonationRecord] = {}

    def _record_audit(
        self,
        receipt: DonationReceipt,
        *,
        actor: str,
        action: str,
        from_status: ReceivingStatus | None,
        to_status: ReceivingStatus | None,
        note: str = "",
    ) -> None:
        receipt.audit_trail.append(
            AuditEntry(
                event_id=f"aud_{uuid4().hex[:10]}",
                timestamp=_utc_now(),
                actor=actor,
                action=action,
                from_status=from_status.value if from_status else None,
                to_status=to_status.value if to_status else None,
                note=note,
            )
        )

    def create_receipt(
        self,
        *,
        donor_name: str,
        donor_source: str,
        received_date: str,
        receiver: str,
        items: list[dict[str, Any]],
        restrictions: str = "",
    ) -> DonationReceipt:
        if not donor_name.strip():
            raise DonationReceivingError("donor_name is required.", 400)
        if not donor_source.strip():
            raise DonationReceivingError("donor_source is required.", 400)
        if not receiver.strip():
            raise DonationReceivingError("receiver is required.", 400)
        if not items:
            raise DonationReceivingError("At least one donation line item is required.", 400)

        with self._lock:
            now = _utc_now()
            receipt_id = f"rcpt_{uuid4().hex[:10]}"
            lines: list[DonationLine] = []

            for idx, raw in enumerate(items, start=1):
                qty = int(raw.get("quantity", 0))
                if qty <= 0:
                    raise DonationReceivingError(
                        f"Line {idx}: quantity must be greater than zero.", 400
                    )
                item_name = str(raw.get("item_name", "")).strip()
                unit = str(raw.get("unit", "")).strip()
                if not item_name or not unit:
                    raise DonationReceivingError(
                        f"Line {idx}: item_name and unit are required.", 400
                    )
                try:
                    condition = ItemCondition(str(raw.get("condition", "good")).lower())
                except ValueError as exc:
                    raise DonationReceivingError(
                        f"Line {idx}: invalid condition '{raw.get('condition')}'.", 400
                    ) from exc

                item_id = str(raw.get("item_id", "")).strip()
                sku = str(raw.get("sku", "")).strip() or f"DON-{uuid4().hex[:6].upper()}"
                category = str(raw.get("category", "pantry")).strip() or "pantry"
                location = str(raw.get("location", "Main Pantry")).strip() or "Main Pantry"

                if item_id:
                    try:
                        existing = self._ledger.get_item(item_id)
                        sku = existing.sku
                        category = existing.category
                        location = existing.location
                    except ItemNotFoundError as exc:
                        raise DonationReceivingError(
                            f"Line {idx}: inventory item '{item_id}' not found.", 404
                        ) from exc
                else:
                    created_item = self._ledger.create_item(
                        sku=sku,
                        name=item_name,
                        category=category,
                        unit=unit,
                        location=location,
                        min_threshold=int(raw.get("min_threshold", 0)),
                    )
                    item_id = created_item.item_id

                lot_number = (
                    str(raw.get("lot_number", "")).strip()
                    or f"LOT-{receipt_id[-6:].upper()}-{idx:02d}"
                )
                lines.append(
                    DonationLine(
                        line_id=f"line_{uuid4().hex[:8]}",
                        item_id=item_id,
                        item_name=item_name,
                        sku=sku,
                        category=category,
                        unit=unit,
                        location=location,
                        received_qty=qty,
                        condition=condition,
                        restrictions=str(raw.get("restrictions", "")).strip(),
                        lot_number=lot_number,
                    )
                )

            receipt = DonationReceipt(
                receipt_id=receipt_id,
                donor_name=donor_name.strip(),
                donor_source=donor_source.strip(),
                received_date=received_date.strip() or now[:10],
                receiver=receiver.strip(),
                restrictions=restrictions.strip(),
                status=ReceivingStatus.RECEIVED,
                lines=lines,
                created_at=now,
                updated_at=now,
            )
            self._record_audit(
                receipt,
                actor=receiver.strip(),
                action="receive_donation",
                from_status=None,
                to_status=ReceivingStatus.RECEIVED,
                note=f"Received {len(lines)} line(s) from {donor_name.strip()}",
            )
            self._receipts[receipt_id] = receipt
            return receipt

    def get_receipt(self, receipt_id: str) -> DonationReceipt:
        with self._lock:
            receipt = self._receipts.get(receipt_id)
            if receipt is None:
                raise DonationReceivingError(
                    f"Donation receipt '{receipt_id}' not found.", 404
                )
            return receipt

    def list_receipts(self, status: str | None = None) -> list[DonationReceipt]:
        with self._lock:
            items = list(self._receipts.values())
            if status:
                items = [r for r in items if r.status.value == status]
            return items

    def inspect_and_decide(
        self,
        receipt_id: str,
        *,
        inspector: str,
        decisions: list[dict[str, Any]],
    ) -> DonationReceipt:
        if not inspector.strip():
            raise DonationReceivingError("inspector is required.", 400)
        with self._lock:
            receipt = self.get_receipt(receipt_id)
            if receipt.status not in {ReceivingStatus.RECEIVED, ReceivingStatus.INSPECTED}:
                raise DonationReceivingError(
                    f"Cannot inspect receipt in status '{receipt.status.value}'.", 409
                )

            line_map = {line.line_id: line for line in receipt.lines}
            if not decisions:
                raise DonationReceivingError("At least one line decision is required.", 400)

            for dec in decisions:
                line_id = str(dec.get("line_id", "")).strip()
                if line_id not in line_map:
                    raise DonationReceivingError(
                        f"Unknown line_id '{line_id}' for receipt '{receipt_id}'.", 404
                    )
                line = line_map[line_id]
                accepted_qty = int(dec.get("accepted_qty", 0))
                rejected_qty = int(dec.get("rejected_qty", line.received_qty - accepted_qty))
                reason = str(dec.get("reason", "")).strip()

                if accepted_qty < 0 or rejected_qty < 0:
                    raise DonationReceivingError(
                        f"Line '{line_id}': accepted_qty and rejected_qty must be >= 0.", 400
                    )
                if accepted_qty + rejected_qty != line.received_qty:
                    raise DonationReceivingError(
                        f"Line '{line_id}': accepted_qty ({accepted_qty}) + rejected_qty "
                        f"({rejected_qty}) must equal received_qty ({line.received_qty}).",
                        400,
                    )

                line.accepted_qty = accepted_qty
                line.rejected_qty = rejected_qty
                line.decision_reason = reason
                if accepted_qty == line.received_qty:
                    line.decision = LineDecision.ACCEPTED
                elif accepted_qty == 0:
                    line.decision = LineDecision.REJECTED
                else:
                    line.decision = LineDecision.PARTIALLY_ACCEPTED

            if any(line.decision == LineDecision.PENDING for line in receipt.lines):
                raise DonationReceivingError(
                    "All lines must have an acceptance/rejection decision.", 400
                )

            total_accepted = sum(line.accepted_qty for line in receipt.lines)
            total_rejected = sum(line.rejected_qty for line in receipt.lines)

            prev_status = receipt.status
            if total_accepted == 0:
                new_status = ReceivingStatus.REJECTED
            elif total_rejected == 0:
                new_status = ReceivingStatus.ACCEPTED
            else:
                new_status = ReceivingStatus.PARTIALLY_ACCEPTED

            receipt.status = new_status
            receipt.updated_at = _utc_now()
            self._record_audit(
                receipt,
                actor=inspector.strip(),
                action="inspect_and_decide",
                from_status=prev_status,
                to_status=new_status,
                note=f"Accepted={total_accepted}, Rejected={total_rejected}",
            )
            return receipt

    def post_to_inventory(
        self,
        receipt_id: str,
        *,
        actor: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        if not actor.strip():
            raise DonationReceivingError("actor is required.", 400)
        if not idempotency_key.strip():
            raise DonationReceivingError("idempotency_key is required.", 400)

        with self._lock:
            receipt = self.get_receipt(receipt_id)
            req_fp = _fingerprint({"receipt_id": receipt_id, "action": "post_to_inventory"})

            if idempotency_key in self._posting_keys:
                prev_receipt_id, prev_fp = self._posting_keys[idempotency_key]
                if prev_receipt_id != receipt_id or prev_fp != req_fp:
                    raise DonationReceivingError(
                        f"Idempotency key '{idempotency_key}' was already used for a different receipt.",
                        409,
                    )
                return {
                    "receipt": receipt.to_dict(),
                    "idempotent_replay": True,
                    "posted_movements": [
                        {
                            "line_id": l.line_id,
                            "item_id": l.item_id,
                            "lot_number": l.lot_number,
                            "accepted_qty": l.accepted_qty,
                            "movement_id": l.movement_id,
                        }
                        for l in receipt.lines
                        if l.movement_id is not None
                    ],
                }

            if receipt.status == ReceivingStatus.POSTED or receipt.status == ReceivingStatus.ACKNOWLEDGED:
                raise DonationReceivingError(
                    f"Receipt '{receipt_id}' has already been posted to inventory; duplicate posting blocked.",
                    409,
                )

            if receipt.status == ReceivingStatus.REJECTED:
                raise DonationReceivingError(
                    "Rejected donations cannot be posted to inventory; rejected stock never becomes available.",
                    409,
                )

            if receipt.status not in {
                ReceivingStatus.ACCEPTED,
                ReceivingStatus.PARTIALLY_ACCEPTED,
            }:
                raise DonationReceivingError(
                    f"Receipt must be accepted or partially_accepted before posting (current: '{receipt.status.value}').",
                    409,
                )

            posted_movements: list[dict[str, Any]] = []
            for line in receipt.lines:
                if line.accepted_qty <= 0:
                    continue
                result = self._ledger.record_movement(
                    item_id=line.item_id,
                    movement_type=MovementType.RECEIVE,
                    quantity=line.accepted_qty,
                    actor_id=actor.strip(),
                    reason_code=ReasonCode.DONATION_RECEIPT,
                    note=(
                        f"Donation receipt {receipt.receipt_id} from {receipt.donor_name} "
                        f"(lot {line.lot_number})"
                    ),
                    reference_id=f"{receipt.receipt_id}:{line.lot_number}",
                    idempotency_key=f"pr08-post:{receipt.receipt_id}:{line.line_id}",
                )
                movement_id = result["movement"]["movement_id"]
                line.movement_id = movement_id
                posted_movements.append(
                    {
                        "line_id": line.line_id,
                        "item_id": line.item_id,
                        "lot_number": line.lot_number,
                        "accepted_qty": line.accepted_qty,
                        "movement_id": movement_id,
                    }
                )

            prev_status = receipt.status
            now = _utc_now()
            receipt.status = ReceivingStatus.POSTED
            receipt.posted_at = now
            receipt.posted_by = actor.strip()
            receipt.posting_idempotency_key = idempotency_key.strip()
            receipt.updated_at = now
            self._posting_keys[idempotency_key.strip()] = (receipt_id, req_fp)
            self._record_audit(
                receipt,
                actor=actor.strip(),
                action="post_to_inventory",
                from_status=prev_status,
                to_status=ReceivingStatus.POSTED,
                note=f"Posted {len(posted_movements)} accepted line(s) to InventoryLedger",
            )
            return {
                "receipt": receipt.to_dict(),
                "idempotent_replay": False,
                "posted_movements": posted_movements,
            }

    def link_distribution(
        self,
        receipt_id: str,
        *,
        line_id: str,
        distribution_id: str,
        actor: str,
    ) -> DonationReceipt:
        if not distribution_id.strip():
            raise DonationReceivingError("distribution_id is required.", 400)
        with self._lock:
            receipt = self.get_receipt(receipt_id)
            if receipt.status not in {ReceivingStatus.POSTED, ReceivingStatus.ACKNOWLEDGED}:
                raise DonationReceivingError(
                    "Can only link distribution after accepted stock is posted.", 409
                )
            line = next((l for l in receipt.lines if l.line_id == line_id), None)
            if line is None:
                raise DonationReceivingError(f"Line '{line_id}' not found.", 404)
            if line.accepted_qty <= 0 or line.movement_id is None:
                raise DonationReceivingError(
                    "Cannot link distribution to a rejected or unposted line.", 409
                )
            if distribution_id.strip() not in line.distribution_ids:
                line.distribution_ids.append(distribution_id.strip())
                receipt.updated_at = _utc_now()
                self._record_audit(
                    receipt,
                    actor=actor.strip() or "system",
                    action="link_distribution",
                    from_status=receipt.status,
                    to_status=receipt.status,
                    note=f"Linked lot {line.lot_number} (movement {line.movement_id}) to distribution {distribution_id.strip()}",
                )
            return receipt

    def approve_and_generate_acknowledgement(
        self,
        receipt_id: str,
        *,
        approved: bool,
        approver: str,
    ) -> DonationReceipt:
        if not approver.strip():
            raise DonationReceivingError("approver is required.", 400)
        with self._lock:
            receipt = self.get_receipt(receipt_id)
            if receipt.status not in {
                ReceivingStatus.POSTED,
                ReceivingStatus.REJECTED,
                ReceivingStatus.ACKNOWLEDGED,
            }:
                raise DonationReceivingError(
                    f"Cannot acknowledge receipt in status '{receipt.status.value}'.", 409
                )
            if not approved:
                raise DonationReceivingError(
                    "Acknowledgement output requires explicit approval (approved=true).", 400
                )

            accepted_summary = ", ".join(
                f"{l.accepted_qty} {l.unit} {l.item_name} (lot {l.lot_number})"
                for l in receipt.lines
                if l.accepted_qty > 0
            ) or "0 accepted items"

            prev_status = receipt.status
            now = _utc_now()
            receipt.acknowledgement_approved = True
            receipt.acknowledgement_approved_by = approver.strip()
            receipt.acknowledged_at = now
            receipt.acknowledgement_text = (
                f"Harborlight Big Bear Food Pantry acknowledges receipt {receipt.receipt_id} "
                f"from {receipt.donor_name} ({receipt.donor_source}) on {receipt.received_date}: "
                f"{accepted_summary}. Operational acknowledgement only — not a tax valuation."
            )
            receipt.status = ReceivingStatus.ACKNOWLEDGED
            receipt.updated_at = now
            self._record_audit(
                receipt,
                actor=approver.strip(),
                action="approve_acknowledgement",
                from_status=prev_status,
                to_status=ReceivingStatus.ACKNOWLEDGED,
                note="Acknowledgement approved and generated",
            )
            return receipt

    def record_monetary_donation(
        self,
        *,
        donor_name: str,
        donor_source: str,
        received_date: str,
        amount_cents: int,
        payment_method: str,
        recorded_by: str,
        purpose_restriction: str = "",
        currency: str = "USD",
    ) -> MonetaryDonationRecord:
        if not donor_name.strip():
            raise DonationReceivingError("donor_name is required.", 400)
        if amount_cents <= 0:
            raise DonationReceivingError("amount_cents must be greater than zero.", 400)
        if not recorded_by.strip():
            raise DonationReceivingError("recorded_by is required.", 400)

        with self._lock:
            now = _utc_now()
            record = MonetaryDonationRecord(
                monetary_id=f"mon_{uuid4().hex[:10]}",
                donor_name=donor_name.strip(),
                donor_source=donor_source.strip() or "direct",
                received_date=received_date.strip() or now[:10],
                amount_cents=int(amount_cents),
                currency=currency.strip().upper() or "USD",
                payment_method=payment_method.strip() or "other",
                purpose_restriction=purpose_restriction.strip(),
                recorded_by=recorded_by.strip(),
                created_at=now,
                accounting_grade=False,
                finance_boundary_notice=MONETARY_FINANCE_BOUNDARY_NOTICE,
            )
            self._monetary_records[record.monetary_id] = record
            return record

    def list_monetary_donations(self) -> list[MonetaryDonationRecord]:
        with self._lock:
            return list(self._monetary_records.values())

    def reconcile(self) -> dict[str, Any]:
        """Reconcile posted donation lines against InventoryLedger movements and balances."""
        with self._lock:
            ledger_reconciliation = self._ledger.reconcile()
            movements_by_id = {
                m.movement_id: m for m in self._ledger.list_movements()
            }

            discrepancies: list[dict[str, Any]] = []
            posted_lines_checked = 0
            total_posted_qty = 0
            total_rejected_qty = 0

            for receipt in self._receipts.values():
                for line in receipt.lines:
                    total_rejected_qty += line.rejected_qty
                    if receipt.status in {ReceivingStatus.POSTED, ReceivingStatus.ACKNOWLEDGED}:
                        if line.accepted_qty > 0:
                            posted_lines_checked += 1
                            total_posted_qty += line.accepted_qty
                            if not line.movement_id or line.movement_id not in movements_by_id:
                                discrepancies.append(
                                    {
                                        "receipt_id": receipt.receipt_id,
                                        "line_id": line.line_id,
                                        "issue": "missing_ledger_movement",
                                    }
                                )
                            else:
                                mv = movements_by_id[line.movement_id]
                                if mv.delta_on_hand != line.accepted_qty:
                                    discrepancies.append(
                                        {
                                            "receipt_id": receipt.receipt_id,
                                            "line_id": line.line_id,
                                            "issue": "quantity_mismatch",
                                            "expected": line.accepted_qty,
                                            "actual": mv.delta_on_hand,
                                        }
                                    )
                        elif line.movement_id is not None:
                            discrepancies.append(
                                {
                                    "receipt_id": receipt.receipt_id,
                                    "line_id": line.line_id,
                                    "issue": "rejected_line_has_movement",
                                }
                            )
                    elif line.movement_id is not None:
                        discrepancies.append(
                            {
                                "receipt_id": receipt.receipt_id,
                                "line_id": line.line_id,
                                "issue": "unposted_receipt_has_movement",
                            }
                        )

            ledger_ok = bool(ledger_reconciliation.get("reconciled", False))
            return {
                "reconciled": ledger_ok and len(discrepancies) == 0,
                "receipts_count": len(self._receipts),
                "posted_lines_checked": posted_lines_checked,
                "total_posted_qty": total_posted_qty,
                "total_rejected_qty": total_rejected_qty,
                "monetary_records_count": len(self._monetary_records),
                "monetary_accounting_grade": False,
                "discrepancies": discrepancies,
                "ledger_reconciliation": ledger_reconciliation,
            }
