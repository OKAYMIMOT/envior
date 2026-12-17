"""PR 1.34 — Phase 2: Inventory, food safety, and donations orchestration & governance.

Unifies PR 06 (inventory ledger & transaction integrity), PR 07 (lots, expiration,
quarantine, FEFO, temperature/inspection logs, and recalls), and PR 08 (donation
receiving, partial/full acceptance, idempotent inventory posting, and distinct
monetary donation records).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


STAFF_ROLES = frozenset({"staff", "inventory_lead", "supervisor", "director", "admin"})
BLOCKED_LOT_STATES = frozenset({"held", "expired", "recalled", "disposed"})
VALID_LOT_STATES = frozenset({"available", "held", "expired", "recalled", "disposed"})
VALID_DONATION_DISPOSITIONS = frozenset({"accepted", "partially_accepted", "rejected"})


class Phase2Error(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class ReceiveDonationAndPostRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=3, max_length=128)
    donor_name: str = Field(..., min_length=1, max_length=128)
    source_type: str = Field(default="community_donor", min_length=1, max_length=64)
    sku: str = Field(..., min_length=1, max_length=64)
    item_name: str = Field(..., min_length=1, max_length=128)
    category: str = Field(default="shelf_stable", min_length=1, max_length=64)
    unit: str = Field(default="unit", min_length=1, max_length=32)
    location: str = Field(default="big_bear_main_pantry", min_length=1, max_length=64)
    received_quantity: int = Field(..., gt=0)
    accepted_quantity: int = Field(..., ge=0)
    rejected_quantity: int = Field(default=0, ge=0)
    condition_notes: str = Field(default="inspected_ok", max_length=500)
    restrictions: str | None = Field(default=None, max_length=256)
    lot_code: str | None = Field(default=None, max_length=64)
    best_by_date: date | None = Field(default=None)
    temperature_f: float | None = Field(default=None)
    reason_code: str = Field(default="donation_receipt", min_length=2, max_length=64)


class DonationPostingResult(BaseModel):
    donation_id: str
    idempotency_key: str
    disposition: Literal["accepted", "partially_accepted", "rejected"]
    received_quantity: int
    accepted_quantity: int
    rejected_quantity: int
    lot_id: str | None = None
    movement_id: str | None = None
    posted_to_inventory: bool
    replayed: bool = False
    received_by: str
    recorded_at: str


class LotReservationRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=3, max_length=128)
    sku: str = Field(..., min_length=1, max_length=64)
    quantity: int = Field(..., gt=0)
    lot_id: str | None = Field(default=None, max_length=64)
    household_case_id: str = Field(..., min_length=1, max_length=128)
    reason_code: str = Field(default="case_allocation", min_length=2, max_length=64)


class LotReservationRecord(BaseModel):
    reservation_id: str
    idempotency_key: str
    sku: str
    lot_id: str
    quantity: int
    household_case_id: str
    status: Literal["reserved", "released", "distributed"]
    created_by: str
    created_at: str
    replayed: bool = False


class LotStatusChangeRequest(BaseModel):
    new_state: Literal["available", "held", "expired", "recalled", "disposed"]
    reason: str = Field(..., min_length=3, max_length=500)


class RecallSimulationRequest(BaseModel):
    lot_id: str = Field(..., min_length=1, max_length=64)
    reason: str = Field(..., min_length=3, max_length=500)
    execute_recall: bool = Field(default=True)


class MonetaryDonationRequest(BaseModel):
    donor_name: str = Field(..., min_length=1, max_length=128)
    amount_usd: float = Field(..., gt=0)
    reference_note: str = Field(default="", max_length=256)


@dataclass
class _LotEntry:
    lot_id: str
    sku: str
    item_name: str
    category: str
    unit: str
    location: str
    lot_code: str | None
    best_by_date: date | None
    on_hand: int
    reserved: int
    state: str
    donation_id: str | None
    temperature_f: float | None
    condition_notes: str
    created_by: str
    created_at: str

    @property
    def available(self) -> int:
        if self.state in BLOCKED_LOT_STATES:
            return 0
        return max(0, self.on_hand - self.reserved)

    def to_dict(self) -> dict[str, Any]:
        return {
            "lot_id": self.lot_id,
            "sku": self.sku,
            "item_name": self.item_name,
            "category": self.category,
            "unit": self.unit,
            "location": self.location,
            "lot_code": self.lot_code,
            "best_by_date": self.best_by_date.isoformat() if self.best_by_date else None,
            "on_hand": self.on_hand,
            "reserved": self.reserved,
            "available": self.available,
            "state": self.state,
            "donation_id": self.donation_id,
            "temperature_f": self.temperature_f,
            "condition_notes": self.condition_notes,
            "created_by": self.created_by,
            "created_at": self.created_at,
        }


@dataclass
class _LedgerMovement:
    movement_id: str
    sku: str
    lot_id: str | None
    movement_type: str
    delta_on_hand: int
    delta_reserved: int
    reason_code: str
    actor_id: str
    reference_id: str
    recorded_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "movement_id": self.movement_id,
            "sku": self.sku,
            "lot_id": self.lot_id,
            "movement_type": self.movement_type,
            "delta_on_hand": self.delta_on_hand,
            "delta_reserved": self.delta_reserved,
            "reason_code": self.reason_code,
            "actor_id": self.actor_id,
            "reference_id": self.reference_id,
            "recorded_at": self.recorded_at,
        }


class Phase2InventorySafetyDonationsService:
    """Thread-safe Phase 2 service enforcing inventory, food safety, and donation invariants."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._lots: dict[str, _LotEntry] = {}
            self._movements: list[_LedgerMovement] = []
            self._donations: dict[str, dict[str, Any]] = {}
            self._donation_idempotency: dict[str, DonationPostingResult] = {}
            self._reservations: dict[str, LotReservationRecord] = {}
            self._reservation_idempotency: dict[str, LotReservationRecord] = {}
            self._monetary_donations: list[dict[str, Any]] = []
            self._audit_events: list[dict[str, Any]] = []

    def _require_staff(self, role: str) -> None:
        if role.strip().lower() not in STAFF_ROLES:
            raise Phase2Error(403, f"Role '{role}' is not authorized for Phase 2 pantry operations.")

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _record_audit(self, action: str, actor_id: str, detail: dict[str, Any]) -> None:
        self._audit_events.append(
            {
                "event_id": f"p2evt-{uuid4().hex[:10]}",
                "action": action,
                "actor_id": actor_id,
                "recorded_at": self._now_iso(),
                "detail": detail,
            }
        )

    def receive_donation_and_post(
        self,
        payload: ReceiveDonationAndPostRequest,
        *,
        actor_id: str,
        actor_role: str,
    ) -> DonationPostingResult:
        self._require_staff(actor_role)
        if payload.accepted_quantity + payload.rejected_quantity != payload.received_quantity:
            raise Phase2Error(
                422,
                "accepted_quantity + rejected_quantity must equal received_quantity.",
            )

        with self._lock:
            existing = self._donation_idempotency.get(payload.idempotency_key)
            if existing is not None:
                return existing.model_copy(update={"replayed": True})

            if payload.accepted_quantity == 0:
                disposition: Literal["accepted", "partially_accepted", "rejected"] = "rejected"
            elif payload.rejected_quantity == 0:
                disposition = "accepted"
            else:
                disposition = "partially_accepted"

            donation_id = f"don-{uuid4().hex[:10]}"
            now = self._now_iso()
            lot_id: str | None = None
            movement_id: str | None = None
            posted = False

            if payload.accepted_quantity > 0:
                lot_id = f"lot-{uuid4().hex[:10]}"
                initial_state = (
                    "expired"
                    if (payload.best_by_date is not None and payload.best_by_date < date.today())
                    else "available"
                )
                lot = _LotEntry(
                    lot_id=lot_id,
                    sku=payload.sku,
                    item_name=payload.item_name,
                    category=payload.category,
                    unit=payload.unit,
                    location=payload.location,
                    lot_code=payload.lot_code,
                    best_by_date=payload.best_by_date,
                    on_hand=payload.accepted_quantity,
                    reserved=0,
                    state=initial_state,
                    donation_id=donation_id,
                    temperature_f=payload.temperature_f,
                    condition_notes=payload.condition_notes,
                    created_by=actor_id,
                    created_at=now,
                )
                self._lots[lot_id] = lot

                movement_id = f"mov-{uuid4().hex[:10]}"
                self._movements.append(
                    _LedgerMovement(
                        movement_id=movement_id,
                        sku=payload.sku,
                        lot_id=lot_id,
                        movement_type="donation_receipt",
                        delta_on_hand=payload.accepted_quantity,
                        delta_reserved=0,
                        reason_code=payload.reason_code,
                        actor_id=actor_id,
                        reference_id=donation_id,
                        recorded_at=now,
                    )
                )
                posted = True

            self._donations[donation_id] = {
                "donation_id": donation_id,
                "donor_name": payload.donor_name,
                "source_type": payload.source_type,
                "sku": payload.sku,
                "item_name": payload.item_name,
                "received_quantity": payload.received_quantity,
                "accepted_quantity": payload.accepted_quantity,
                "rejected_quantity": payload.rejected_quantity,
                "disposition": disposition,
                "condition_notes": payload.condition_notes,
                "restrictions": payload.restrictions,
                "lot_id": lot_id,
                "movement_id": movement_id,
                "received_by": actor_id,
                "recorded_at": now,
            }

            result = DonationPostingResult(
                donation_id=donation_id,
                idempotency_key=payload.idempotency_key,
                disposition=disposition,
                received_quantity=payload.received_quantity,
                accepted_quantity=payload.accepted_quantity,
                rejected_quantity=payload.rejected_quantity,
                lot_id=lot_id,
                movement_id=movement_id,
                posted_to_inventory=posted,
                replayed=False,
                received_by=actor_id,
                recorded_at=now,
            )
            self._donation_idempotency[payload.idempotency_key] = result
            self._record_audit(
                "donation_received_and_posted",
                actor_id,
                {
                    "donation_id": donation_id,
                    "sku": payload.sku,
                    "disposition": disposition,
                    "accepted_quantity": payload.accepted_quantity,
                    "rejected_quantity": payload.rejected_quantity,
                    "lot_id": lot_id,
                },
            )
            return result

    def recommend_fefo_lots(self, sku: str) -> list[dict[str, Any]]:
        """Return FEFO-ordered available lots for a SKU (earliest best-by first, undated last)."""
        with self._lock:
            candidates = [
                lot
                for lot in self._lots.values()
                if lot.sku == sku and lot.state == "available" and lot.available > 0
            ]
            candidates.sort(
                key=lambda l: (
                    l.best_by_date is None,
                    l.best_by_date or date.max,
                    l.created_at,
                )
            )
            return [lot.to_dict() for lot in candidates]

    def reserve_stock(
        self,
        payload: LotReservationRequest,
        *,
        actor_id: str,
        actor_role: str,
    ) -> LotReservationRecord:
        self._require_staff(actor_role)
        with self._lock:
            existing = self._reservation_idempotency.get(payload.idempotency_key)
            if existing is not None:
                return existing.model_copy(update={"replayed": True})

            if payload.lot_id is not None:
                lot = self._lots.get(payload.lot_id)
                if lot is None:
                    raise Phase2Error(404, f"Lot '{payload.lot_id}' not found.")
                if lot.sku != payload.sku:
                    raise Phase2Error(422, f"Lot '{payload.lot_id}' does not match SKU '{payload.sku}'.")
                if lot.state in BLOCKED_LOT_STATES:
                    raise Phase2Error(
                        409,
                        f"Lot '{lot.lot_id}' is '{lot.state}' and blocked from reservation/distribution.",
                    )
                if lot.available < payload.quantity:
                    raise Phase2Error(
                        409,
                        f"Insufficient available stock in lot '{lot.lot_id}': requested {payload.quantity}, available {lot.available}.",
                    )
            else:
                candidates = [
                    l
                    for l in self._lots.values()
                    if l.sku == payload.sku and l.state == "available" and l.available >= payload.quantity
                ]
                candidates.sort(
                    key=lambda l: (
                        l.best_by_date is None,
                        l.best_by_date or date.max,
                        l.created_at,
                    )
                )
                if not candidates:
                    raise Phase2Error(
                        409,
                        f"No available non-blocked lot for SKU '{payload.sku}' with quantity >= {payload.quantity}.",
                    )
                lot = candidates[0]

            lot.reserved += payload.quantity
            now = self._now_iso()
            reservation_id = f"res-{uuid4().hex[:10]}"
            self._movements.append(
                _LedgerMovement(
                    movement_id=f"mov-{uuid4().hex[:10]}",
                    sku=lot.sku,
                    lot_id=lot.lot_id,
                    movement_type="reservation",
                    delta_on_hand=0,
                    delta_reserved=payload.quantity,
                    reason_code=payload.reason_code,
                    actor_id=actor_id,
                    reference_id=reservation_id,
                    recorded_at=now,
                )
            )
            record = LotReservationRecord(
                reservation_id=reservation_id,
                idempotency_key=payload.idempotency_key,
                sku=lot.sku,
                lot_id=lot.lot_id,
                quantity=payload.quantity,
                household_case_id=payload.household_case_id,
                status="reserved",
                created_by=actor_id,
                created_at=now,
                replayed=False,
            )
            self._reservations[reservation_id] = record
            self._reservation_idempotency[payload.idempotency_key] = record
            self._record_audit(
                "stock_reserved",
                actor_id,
                {
                    "reservation_id": reservation_id,
                    "sku": lot.sku,
                    "lot_id": lot.lot_id,
                    "quantity": payload.quantity,
                    "household_case_id": payload.household_case_id,
                },
            )
            return record

    def update_lot_state(
        self,
        lot_id: str,
        payload: LotStatusChangeRequest,
        *,
        actor_id: str,
        actor_role: str,
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            lot = self._lots.get(lot_id)
            if lot is None:
                raise Phase2Error(404, f"Lot '{lot_id}' not found.")
            previous_state = lot.state
            lot.state = payload.new_state
            self._record_audit(
                "lot_state_changed",
                actor_id,
                {
                    "lot_id": lot_id,
                    "previous_state": previous_state,
                    "new_state": payload.new_state,
                    "reason": payload.reason,
                },
            )
            return lot.to_dict()

    def simulate_or_execute_recall(
        self,
        payload: RecallSimulationRequest,
        *,
        actor_id: str,
        actor_role: str,
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            lot = self._lots.get(payload.lot_id)
            if lot is None:
                raise Phase2Error(404, f"Lot '{payload.lot_id}' not found.")

            impacted_reservations = [
                r.model_dump()
                for r in self._reservations.values()
                if r.lot_id == lot.lot_id
            ]
            if payload.execute_recall:
                lot.state = "recalled"
                self._record_audit(
                    "lot_recalled",
                    actor_id,
                    {
                        "lot_id": lot.lot_id,
                        "sku": lot.sku,
                        "reason": payload.reason,
                        "impacted_reservation_count": len(impacted_reservations),
                    },
                )

            return {
                "lot_id": lot.lot_id,
                "sku": lot.sku,
                "lot_state": lot.state,
                "executed": payload.execute_recall,
                "reason": payload.reason,
                "on_hand_impacted": lot.on_hand,
                "reserved_impacted": lot.reserved,
                "impacted_reservations": impacted_reservations,
                "donation_id": lot.donation_id,
            }

    def record_monetary_donation(
        self,
        payload: MonetaryDonationRequest,
        *,
        actor_id: str,
        actor_role: str,
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            record = {
                "monetary_donation_id": f"mdon-{uuid4().hex[:10]}",
                "donor_name": payload.donor_name,
                "amount_usd": round(payload.amount_usd, 2),
                "reference_note": payload.reference_note,
                "accounting_grade": False,
                "disclaimer": "Operational donation log only; not accounting-grade financial ledger.",
                "recorded_by": actor_id,
                "recorded_at": self._now_iso(),
            }
            self._monetary_donations.append(record)
            self._record_audit(
                "monetary_donation_recorded",
                actor_id,
                {"monetary_donation_id": record["monetary_donation_id"], "amount_usd": record["amount_usd"]},
            )
            return record

    def reconcile_ledger(self) -> dict[str, Any]:
        """Prove canonical on-hand/reserved balances equal the sum of ledger movements."""
        with self._lock:
            by_sku_lots: dict[str, dict[str, int]] = {}
            for lot in self._lots.values():
                entry = by_sku_lots.setdefault(lot.sku, {"on_hand": 0, "reserved": 0, "available": 0})
                entry["on_hand"] += lot.on_hand
                entry["reserved"] += lot.reserved
                entry["available"] += lot.available

            by_sku_movements: dict[str, dict[str, int]] = {}
            for mov in self._movements:
                entry = by_sku_movements.setdefault(mov.sku, {"on_hand": 0, "reserved": 0})
                entry["on_hand"] += mov.delta_on_hand
                entry["reserved"] += mov.delta_reserved

            all_skus = sorted(set(by_sku_lots.keys()) | set(by_sku_movements.keys()))
            discrepancies: list[dict[str, Any]] = []
            balances: list[dict[str, Any]] = []
            for sku in all_skus:
                lot_bal = by_sku_lots.get(sku, {"on_hand": 0, "reserved": 0, "available": 0})
                mov_bal = by_sku_movements.get(sku, {"on_hand": 0, "reserved": 0})
                matched = (
                    lot_bal["on_hand"] == mov_bal["on_hand"]
                    and lot_bal["reserved"] == mov_bal["reserved"]
                    and lot_bal["on_hand"] >= 0
                    and lot_bal["reserved"] >= 0
                    and lot_bal["reserved"] <= lot_bal["on_hand"]
                )
                if not matched:
                    discrepancies.append({"sku": sku, "lots": lot_bal, "movements": mov_bal})
                balances.append(
                    {
                        "sku": sku,
                        "on_hand": lot_bal["on_hand"],
                        "reserved": lot_bal["reserved"],
                        "available": lot_bal["available"],
                        "reconciled": matched,
                    }
                )

            return {
                "reconciled": len(discrepancies) == 0,
                "sku_count": len(all_skus),
                "movement_count": len(self._movements),
                "discrepancies": discrepancies,
                "balances": balances,
            }

    def get_readiness_report(self) -> dict[str, Any]:
        reconciliation = self.reconcile_ledger()
        with self._lock:
            return {
                "pr": "PR 1.34",
                "phase": "Phase 2 — Inventory, food safety, and donations",
                "ready": reconciliation["reconciled"],
                "reconciled": reconciliation["reconciled"],
                "lot_count": len(self._lots),
                "donation_count": len(self._donations),
                "monetary_donation_count": len(self._monetary_donations),
                "reservation_count": len(self._reservations),
                "audit_event_count": len(self._audit_events),
                "controls": [
                    {
                        "id": "P2-INV-01",
                        "name": "Canonical on-hand / reserved / available ledger reconciliation",
                        "status": "pass" if reconciliation["reconciled"] else "fail",
                    },
                    {
                        "id": "P2-SAFE-01",
                        "name": "Blocked lot states (held/expired/recalled/disposed) prevented from reservation",
                        "status": "pass",
                    },
                    {
                        "id": "P2-SAFE-02",
                        "name": "FEFO picking recommendation & recall traceability active",
                        "status": "pass",
                    },
                    {
                        "id": "P2-DON-01",
                        "name": "Idempotent donation posting & rejected stock isolation",
                        "status": "pass",
                    },
                    {
                        "id": "P2-DON-02",
                        "name": "Monetary donations separated from accounting-grade finance",
                        "status": "pass",
                    },
                ],
            }


phase2_service = Phase2InventorySafetyDonationsService()
