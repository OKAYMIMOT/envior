"""Domain service for Lot, Expiration, Food Safety, and Recall (PR 1.7 — 6.4).

Implements:
- Lot/batch tracking with optional best-by and expiration dates (never fabricates unknown data)
- Lot states: available, held (quarantined), expired, recalled, disposed
- FEFO (First-Expired, First-Out) picking recommendations for dated stock
- Service-boundary blocking of held, expired, recalled, and disposed stock from reservation and distribution
- Recall workflow and dry-run simulation with traceability to reservations and distributions
- Food safety inspection records and optional temperature logs
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Any
import uuid


class LotState(str, Enum):
    AVAILABLE = "available"
    HELD = "held"
    EXPIRED = "expired"
    RECALLED = "recalled"
    DISPOSED = "disposed"


class InspectionCondition(str, Enum):
    GOOD = "good"
    DAMAGED = "damaged"
    CONTAMINATED = "contaminated"
    TEMPERATURE_EXCURSION = "temperature_excursion"
    EXPIRED = "expired"


BLOCKED_STATES = {
    LotState.HELD,
    LotState.EXPIRED,
    LotState.RECALLED,
    LotState.DISPOSED,
}


class FoodSafetyError(Exception):
    """Base domain error for lot and food safety operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class LotNotFoundError(FoodSafetyError):
    def __init__(self, lot_id: str) -> None:
        super().__init__(f"Lot '{lot_id}' not found.", status_code=404)


class BlockedStockError(FoodSafetyError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class InsufficientStockError(FoodSafetyError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _today() -> date:
    return _utcnow().date()


@dataclass
class LotAuditEntry:
    timestamp: str
    actor: str
    action: str
    from_state: str | None
    to_state: str | None
    reason: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class LotRecord:
    lot_id: str
    sku: str
    item_name: str
    quantity_on_hand: int
    unit: str
    storage_location: str
    received_by: str
    received_at: str
    batch_code: str | None = None
    best_by_date: date | None = None
    expiration_date: date | None = None
    source_ref: str | None = None
    state: LotState = LotState.AVAILABLE
    quantity_reserved: int = 0
    state_reason: str = ""
    audit_log: list[LotAuditEntry] = field(default_factory=list)

    @property
    def available_quantity(self) -> int:
        if self.state in BLOCKED_STATES:
            return 0
        return max(0, self.quantity_on_hand - self.quantity_reserved)

    @property
    def batch_unknown(self) -> bool:
        return self.batch_code is None or self.batch_code.strip() == ""

    @property
    def expiry_unknown(self) -> bool:
        return self.expiration_date is None and self.best_by_date is None

    def effective_expiry_date(self) -> date | None:
        """Returns expiration_date if known, else best_by_date if known, else None."""
        return self.expiration_date or self.best_by_date

    def is_expired_as_of(self, as_of: date | None = None) -> bool:
        check_date = as_of or _today()
        if self.state == LotState.EXPIRED:
            return True
        if self.expiration_date is not None and self.expiration_date < check_date:
            return True
        return False

    def is_allocatable(self, as_of: date | None = None) -> bool:
        if self.state != LotState.AVAILABLE:
            return False
        if self.is_expired_as_of(as_of):
            return False
        return self.available_quantity > 0

    def to_dict(self, as_of: date | None = None) -> dict[str, Any]:
        expired_now = self.is_expired_as_of(as_of)
        effective_state = LotState.EXPIRED.value if (self.state == LotState.AVAILABLE and expired_now) else self.state.value
        return {
            "lot_id": self.lot_id,
            "sku": self.sku,
            "item_name": self.item_name,
            "batch_code": self.batch_code,
            "batch_unknown": self.batch_unknown,
            "best_by_date": self.best_by_date.isoformat() if self.best_by_date else None,
            "expiration_date": self.expiration_date.isoformat() if self.expiration_date else None,
            "expiry_unknown": self.expiry_unknown,
            "quantity_on_hand": self.quantity_on_hand,
            "quantity_reserved": self.quantity_reserved,
            "available_quantity": 0 if expired_now else self.available_quantity,
            "unit": self.unit,
            "storage_location": self.storage_location,
            "source_ref": self.source_ref,
            "received_by": self.received_by,
            "received_at": self.received_at,
            "state": self.state.value,
            "effective_state": effective_state,
            "allocatable": self.is_allocatable(as_of),
            "state_reason": self.state_reason,
            "audit_count": len(self.audit_log),
        }


@dataclass
class LotReservation:
    reservation_id: str
    lot_id: str
    sku: str
    batch_code: str | None
    quantity: int
    reference_id: str
    household_ref: str | None
    actor: str
    created_at: str
    status: str = "active"  # active, fulfilled, released


@dataclass
class LotDistribution:
    distribution_id: str
    lot_id: str
    sku: str
    batch_code: str | None
    quantity: int
    reference_id: str
    household_ref: str | None
    reservation_id: str | None
    actor: str
    distributed_at: str


@dataclass
class InspectionRecord:
    inspection_id: str
    lot_id: str
    inspector: str
    condition: InspectionCondition
    passed: bool
    notes: str
    temperature_c: float | None
    storage_location: str
    recorded_at: str
    auto_held: bool = False


@dataclass
class TemperatureLog:
    log_id: str
    storage_location: str
    temperature_c: float
    recorded_by: str
    recorded_at: str
    min_c: float | None = None
    max_c: float | None = None
    excursion: bool = False
    notes: str = ""


@dataclass
class RecallRecord:
    recall_id: str
    reason: str
    initiated_by: str
    initiated_at: str
    notice_ref: str | None
    match_criteria: dict[str, Any]
    impacted_lot_ids: list[str]
    impacted_reservations: list[dict[str, Any]]
    impacted_distributions: list[dict[str, Any]]
    total_units_on_hand: int
    total_units_reserved: int
    total_units_distributed: int
    unknown_traceability_notes: list[str]


class FoodSafetyService:
    """In-memory authoritative service for PR 1.7 lot, expiration, food safety, and recall."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._lots: dict[str, LotRecord] = {}
        self._reservations: dict[str, LotReservation] = {}
        self._distributions: dict[str, LotDistribution] = {}
        self._inspections: list[InspectionRecord] = []
        self._temperature_logs: list[TemperatureLog] = []
        self._recalls: dict[str, RecallRecord] = {}

    # ------------------------------------------------------------------
    # Lot creation & state management
    # ------------------------------------------------------------------
    def create_lot(
        self,
        *,
        sku: str,
        item_name: str,
        quantity: int,
        unit: str,
        storage_location: str,
        received_by: str,
        batch_code: str | None = None,
        best_by_date: date | None = None,
        expiration_date: date | None = None,
        source_ref: str | None = None,
        initial_state: LotState = LotState.AVAILABLE,
        as_of: date | None = None,
    ) -> LotRecord:
        if quantity < 0:
            raise FoodSafetyError("Lot quantity cannot be negative.", status_code=400)
        lot_id = f"LOT-{uuid.uuid4().hex[:8].upper()}"
        now_iso = _utcnow().isoformat()

        # Preserve unknown batch/expiry as None — never fabricate values.
        clean_batch = batch_code.strip() if isinstance(batch_code, str) and batch_code.strip() else None

        state = initial_state
        reason = "Lot received"
        check_date = as_of or _today()
        if state == LotState.AVAILABLE and expiration_date is not None and expiration_date < check_date:
            state = LotState.EXPIRED
            reason = f"Received past expiration date ({expiration_date.isoformat()})"

        lot = LotRecord(
            lot_id=lot_id,
            sku=sku.strip(),
            item_name=item_name.strip(),
            quantity_on_hand=quantity,
            unit=unit.strip(),
            storage_location=storage_location.strip(),
            received_by=received_by.strip(),
            received_at=now_iso,
            batch_code=clean_batch,
            best_by_date=best_by_date,
            expiration_date=expiration_date,
            source_ref=source_ref.strip() if source_ref else None,
            state=state,
            state_reason=reason,
        )
        lot.audit_log.append(
            LotAuditEntry(
                timestamp=now_iso,
                actor=received_by.strip(),
                action="lot_created",
                from_state=None,
                to_state=state.value,
                reason=reason,
                details={
                    "quantity": quantity,
                    "batch_unknown": lot.batch_unknown,
                    "expiry_unknown": lot.expiry_unknown,
                },
            )
        )
        self._lots[lot_id] = lot
        return lot

    def get_lot(self, lot_id: str) -> LotRecord:
        lot = self._lots.get(lot_id)
        if not lot:
            raise LotNotFoundError(lot_id)
        return lot

    def list_lots(
        self,
        *,
        sku: str | None = None,
        state: LotState | None = None,
        batch_code: str | None = None,
    ) -> list[LotRecord]:
        lots = list(self._lots.values())
        if sku:
            lots = [l for l in lots if l.sku.lower() == sku.strip().lower()]
        if state:
            lots = [l for l in lots if l.state == state]
        if batch_code:
            lots = [l for l in lots if l.batch_code and l.batch_code.lower() == batch_code.strip().lower()]
        return lots

    def transition_lot_state(
        self,
        lot_id: str,
        *,
        new_state: LotState,
        actor: str,
        reason: str,
        as_of: date | None = None,
    ) -> LotRecord:
        lot = self.get_lot(lot_id)
        if not reason.strip():
            raise FoodSafetyError("A reason is required for lot state transitions.", status_code=400)
        if lot.state == LotState.DISPOSED and new_state != LotState.DISPOSED:
            raise BlockedStockError(f"Disposed lot '{lot_id}' cannot be transitioned back to '{new_state.value}'.")
        if new_state == LotState.AVAILABLE:
            if lot.state == LotState.RECALLED:
                raise BlockedStockError(f"Recalled lot '{lot_id}' cannot be returned to available stock.")
            if lot.is_expired_as_of(as_of):
                raise BlockedStockError(f"Expired lot '{lot_id}' cannot be returned to available stock.")

        old_state = lot.state
        lot.state = new_state
        lot.state_reason = reason.strip()
        if new_state == LotState.DISPOSED:
            lot.quantity_on_hand = 0
            lot.quantity_reserved = 0

        lot.audit_log.append(
            LotAuditEntry(
                timestamp=_utcnow().isoformat(),
                actor=actor.strip(),
                action="state_transition",
                from_state=old_state.value,
                to_state=new_state.value,
                reason=reason.strip(),
            )
        )
        return lot

    def sweep_expired_lots(self, *, actor: str, as_of: date | None = None) -> list[LotRecord]:
        """Mark all available lots past their expiration_date as expired."""
        check_date = as_of or _today()
        newly_expired: list[LotRecord] = []
        for lot in self._lots.values():
            if lot.state == LotState.AVAILABLE and lot.expiration_date is not None and lot.expiration_date < check_date:
                self.transition_lot_state(
                    lot.lot_id,
                    new_state=LotState.EXPIRED,
                    actor=actor,
                    reason=f"Expiration sweep as of {check_date.isoformat()} (expired {lot.expiration_date.isoformat()})",
                    as_of=check_date,
                )
                newly_expired.append(lot)
        return newly_expired

    # ------------------------------------------------------------------
    # FEFO Picking Recommendations
    # ------------------------------------------------------------------
    def fefo_recommendations(
        self,
        *,
        sku: str,
        quantity_needed: int,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        if quantity_needed <= 0:
            raise FoodSafetyError("quantity_needed must be positive.", status_code=400)
        check_date = as_of or _today()
        candidates = [
            lot
            for lot in self._lots.values()
            if lot.sku.lower() == sku.strip().lower() and lot.is_allocatable(check_date)
        ]

        # Dated lots first (earliest effective_expiry_date), then undated lots (expiry_unknown=True),
        # tie-breaking by oldest received_at.
        def _sort_key(lot: LotRecord) -> tuple[int, date, str]:
            eff = lot.effective_expiry_date()
            if eff is not None:
                return (0, eff, lot.received_at)
            return (1, date.max, lot.received_at)

        candidates.sort(key=_sort_key)

        picks: list[dict[str, Any]] = []
        remaining = quantity_needed
        for lot in candidates:
            if remaining <= 0:
                break
            take = min(remaining, lot.available_quantity)
            eff = lot.effective_expiry_date()
            picks.append(
                {
                    "lot_id": lot.lot_id,
                    "batch_code": lot.batch_code,
                    "batch_unknown": lot.batch_unknown,
                    "expiration_date": lot.expiration_date.isoformat() if lot.expiration_date else None,
                    "best_by_date": lot.best_by_date.isoformat() if lot.best_by_date else None,
                    "effective_expiry_date": eff.isoformat() if eff else None,
                    "expiry_unknown": lot.expiry_unknown,
                    "recommended_quantity": take,
                    "available_quantity": lot.available_quantity,
                    "storage_location": lot.storage_location,
                }
            )
            remaining -= take

        return {
            "sku": sku.strip(),
            "as_of": check_date.isoformat(),
            "quantity_needed": quantity_needed,
            "quantity_recommended": quantity_needed - remaining,
            "shortfall": remaining,
            "picks": picks,
        }

    # ------------------------------------------------------------------
    # Service-Boundary Blocked Stock Enforcement (Reserve & Distribute)
    # ------------------------------------------------------------------
    def _assert_lot_allocatable(self, lot: LotRecord, as_of: date | None = None) -> None:
        if lot.state in BLOCKED_STATES:
            raise BlockedStockError(
                f"Lot '{lot.lot_id}' is blocked from allocation because its state is '{lot.state.value}'."
            )
        if lot.is_expired_as_of(as_of):
            raise BlockedStockError(
                f"Lot '{lot.lot_id}' is blocked from allocation because it expired on {lot.expiration_date.isoformat()}."
            )

    def reserve_from_lot(
        self,
        *,
        lot_id: str,
        quantity: int,
        reference_id: str,
        actor: str,
        household_ref: str | None = None,
        as_of: date | None = None,
    ) -> LotReservation:
        if quantity <= 0:
            raise FoodSafetyError("Reservation quantity must be positive.", status_code=400)
        lot = self.get_lot(lot_id)
        self._assert_lot_allocatable(lot, as_of=as_of)

        if quantity > lot.available_quantity:
            raise InsufficientStockError(
                f"Requested {quantity} from lot '{lot_id}', but only {lot.available_quantity} available."
            )

        lot.quantity_reserved += quantity
        res_id = f"RES-{uuid.uuid4().hex[:8].upper()}"
        now_iso = _utcnow().isoformat()
        reservation = LotReservation(
            reservation_id=res_id,
            lot_id=lot.lot_id,
            sku=lot.sku,
            batch_code=lot.batch_code,
            quantity=quantity,
            reference_id=reference_id.strip(),
            household_ref=household_ref.strip() if household_ref else None,
            actor=actor.strip(),
            created_at=now_iso,
        )
        self._reservations[res_id] = reservation
        lot.audit_log.append(
            LotAuditEntry(
                timestamp=now_iso,
                actor=actor.strip(),
                action="reserved",
                from_state=lot.state.value,
                to_state=lot.state.value,
                reason=f"Reserved {quantity} for {reference_id.strip()}",
                details={"reservation_id": res_id, "quantity": quantity},
            )
        )
        return reservation

    def distribute_from_lot(
        self,
        *,
        lot_id: str,
        quantity: int,
        reference_id: str,
        actor: str,
        household_ref: str | None = None,
        reservation_id: str | None = None,
        as_of: date | None = None,
    ) -> LotDistribution:
        if quantity <= 0:
            raise FoodSafetyError("Distribution quantity must be positive.", status_code=400)
        lot = self.get_lot(lot_id)
        # Enforce food safety gate even if a prior reservation existed!
        self._assert_lot_allocatable(lot, as_of=as_of)

        if reservation_id:
            res = self._reservations.get(reservation_id)
            if not res or res.lot_id != lot.lot_id:
                raise FoodSafetyError(f"Reservation '{reservation_id}' not found for lot '{lot_id}'.", status_code=404)
            if res.status != "active":
                raise FoodSafetyError(f"Reservation '{reservation_id}' is not active (status={res.status}).", status_code=409)
            if quantity > res.quantity:
                raise InsufficientStockError(
                    f"Distribution quantity {quantity} exceeds reserved quantity {res.quantity}."
                )
            lot.quantity_reserved -= quantity
            lot.quantity_on_hand -= quantity
            res.status = "fulfilled"
        else:
            if quantity > lot.available_quantity:
                raise InsufficientStockError(
                    f"Requested {quantity} from lot '{lot_id}', but only {lot.available_quantity} available."
                )
            lot.quantity_on_hand -= quantity

        dist_id = f"DIST-{uuid.uuid4().hex[:8].upper()}"
        now_iso = _utcnow().isoformat()
        distribution = LotDistribution(
            distribution_id=dist_id,
            lot_id=lot.lot_id,
            sku=lot.sku,
            batch_code=lot.batch_code,
            quantity=quantity,
            reference_id=reference_id.strip(),
            household_ref=household_ref.strip() if household_ref else None,
            reservation_id=reservation_id,
            actor=actor.strip(),
            distributed_at=now_iso,
        )
        self._distributions[dist_id] = distribution
        lot.audit_log.append(
            LotAuditEntry(
                timestamp=now_iso,
                actor=actor.strip(),
                action="distributed",
                from_state=lot.state.value,
                to_state=lot.state.value,
                reason=f"Distributed {quantity} for {reference_id.strip()}",
                details={"distribution_id": dist_id, "quantity": quantity, "reservation_id": reservation_id},
            )
        )
        return distribution

    # ------------------------------------------------------------------
    # Recall Workflow & Simulation
    # ------------------------------------------------------------------
    def _match_lots_for_recall(
        self,
        *,
        lot_ids: list[str] | None = None,
        batch_code: str | None = None,
        sku: str | None = None,
    ) -> list[LotRecord]:
        if not lot_ids and not batch_code and not sku:
            raise FoodSafetyError("At least one of lot_ids, batch_code, or sku must be provided.", status_code=400)
        matched: dict[str, LotRecord] = {}
        if lot_ids:
            for lid in lot_ids:
                lot = self.get_lot(lid)
                matched[lot.lot_id] = lot
        for lot in self._lots.values():
            if batch_code and lot.batch_code and lot.batch_code.lower() == batch_code.strip().lower():
                matched[lot.lot_id] = lot
            elif sku and not batch_code and not lot_ids and lot.sku.lower() == sku.strip().lower():
                matched[lot.lot_id] = lot
        return list(matched.values())

    def _build_recall_impact(
        self,
        matched_lots: list[LotRecord],
        *,
        batch_code: str | None = None,
        sku: str | None = None,
    ) -> dict[str, Any]:
        lot_id_set = {l.lot_id for l in matched_lots}
        impacted_reservations = [
            {
                "reservation_id": r.reservation_id,
                "lot_id": r.lot_id,
                "quantity": r.quantity,
                "reference_id": r.reference_id,
                "household_ref": r.household_ref,
                "status": r.status,
            }
            for r in self._reservations.values()
            if r.lot_id in lot_id_set and r.status == "active"
        ]
        impacted_distributions = [
            {
                "distribution_id": d.distribution_id,
                "lot_id": d.lot_id,
                "quantity": d.quantity,
                "reference_id": d.reference_id,
                "household_ref": d.household_ref,
                "distributed_at": d.distributed_at,
            }
            for d in self._distributions.values()
            if d.lot_id in lot_id_set
        ]

        unknown_notes: list[str] = []
        for l in matched_lots:
            if l.batch_unknown:
                unknown_notes.append(f"Lot {l.lot_id} has unknown batch_code (not fabricated).")
            if l.expiry_unknown:
                unknown_notes.append(f"Lot {l.lot_id} has unknown expiration/best-by date (not fabricated).")
        if batch_code:
            # Flag any lots of the same SKU with unknown batch_code that might require manual inspection
            for l in self._lots.values():
                if l.lot_id not in lot_id_set and l.batch_unknown:
                    if not sku or l.sku.lower() == sku.strip().lower():
                        unknown_notes.append(
                            f"Lot {l.lot_id} ({l.sku}) has unknown batch_code; manual physical inspection recommended."
                        )

        return {
            "impacted_lots": [l.to_dict() for l in matched_lots],
            "impacted_lot_ids": [l.lot_id for l in matched_lots],
            "impacted_reservations": impacted_reservations,
            "impacted_distributions": impacted_distributions,
            "total_units_on_hand": sum(l.quantity_on_hand for l in matched_lots),
            "total_units_reserved": sum(l.quantity_reserved for l in matched_lots),
            "total_units_distributed": sum(d["quantity"] for d in impacted_distributions),
            "unknown_traceability_notes": unknown_notes,
        }

    def simulate_recall(
        self,
        *,
        lot_ids: list[str] | None = None,
        batch_code: str | None = None,
        sku: str | None = None,
    ) -> dict[str, Any]:
        """Dry-run recall simulation identifying impacted stock, reservations, and distributions."""
        matched = self._match_lots_for_recall(lot_ids=lot_ids, batch_code=batch_code, sku=sku)
        impact = self._build_recall_impact(matched, batch_code=batch_code, sku=sku)
        impact["dry_run"] = True
        return impact

    def initiate_recall(
        self,
        *,
        reason: str,
        initiated_by: str,
        lot_ids: list[str] | None = None,
        batch_code: str | None = None,
        sku: str | None = None,
        notice_ref: str | None = None,
    ) -> RecallRecord:
        if not reason.strip():
            raise FoodSafetyError("Recall reason is required.", status_code=400)
        matched = self._match_lots_for_recall(lot_ids=lot_ids, batch_code=batch_code, sku=sku)
        for lot in matched:
            if lot.state != LotState.DISPOSED and lot.state != LotState.RECALLED:
                self.transition_lot_state(
                    lot.lot_id,
                    new_state=LotState.RECALLED,
                    actor=initiated_by,
                    reason=f"Recall: {reason.strip()}",
                )

        impact = self._build_recall_impact(matched, batch_code=batch_code, sku=sku)
        recall_id = f"RCL-{uuid.uuid4().hex[:8].upper()}"
        record = RecallRecord(
            recall_id=recall_id,
            reason=reason.strip(),
            initiated_by=initiated_by.strip(),
            initiated_at=_utcnow().isoformat(),
            notice_ref=notice_ref.strip() if notice_ref else None,
            match_criteria={"lot_ids": lot_ids, "batch_code": batch_code, "sku": sku},
            impacted_lot_ids=impact["impacted_lot_ids"],
            impacted_reservations=impact["impacted_reservations"],
            impacted_distributions=impact["impacted_distributions"],
            total_units_on_hand=impact["total_units_on_hand"],
            total_units_reserved=impact["total_units_reserved"],
            total_units_distributed=impact["total_units_distributed"],
            unknown_traceability_notes=impact["unknown_traceability_notes"],
        )
        self._recalls[recall_id] = record
        return record

    def list_recalls(self) -> list[RecallRecord]:
        return list(self._recalls.values())

    # ------------------------------------------------------------------
    # Inspections & Temperature Logs
    # ------------------------------------------------------------------
    def record_inspection(
        self,
        *,
        lot_id: str,
        inspector: str,
        condition: InspectionCondition,
        passed: bool,
        notes: str = "",
        temperature_c: float | None = None,
        auto_hold_on_fail: bool = True,
    ) -> InspectionRecord:
        lot = self.get_lot(lot_id)
        auto_held = False
        if not passed and auto_hold_on_fail and lot.state == LotState.AVAILABLE:
            self.transition_lot_state(
                lot.lot_id,
                new_state=LotState.HELD,
                actor=inspector,
                reason=f"Failed food safety inspection ({condition.value}): {notes.strip() or 'quarantined'}",
            )
            auto_held = True

        rec = InspectionRecord(
            inspection_id=f"INSP-{uuid.uuid4().hex[:8].upper()}",
            lot_id=lot.lot_id,
            inspector=inspector.strip(),
            condition=condition,
            passed=passed,
            notes=notes.strip(),
            temperature_c=temperature_c,
            storage_location=lot.storage_location,
            recorded_at=_utcnow().isoformat(),
            auto_held=auto_held,
        )
        self._inspections.append(rec)
        return rec

    def list_inspections(self, lot_id: str | None = None) -> list[InspectionRecord]:
        if lot_id:
            return [i for i in self._inspections if i.lot_id == lot_id]
        return list(self._inspections)

    def record_temperature_log(
        self,
        *,
        storage_location: str,
        temperature_c: float,
        recorded_by: str,
        min_c: float | None = None,
        max_c: float | None = None,
        notes: str = "",
    ) -> TemperatureLog:
        excursion = False
        if min_c is not None and temperature_c < min_c:
            excursion = True
        if max_c is not None and temperature_c > max_c:
            excursion = True

        log = TemperatureLog(
            log_id=f"TEMP-{uuid.uuid4().hex[:8].upper()}",
            storage_location=storage_location.strip(),
            temperature_c=temperature_c,
            recorded_by=recorded_by.strip(),
            recorded_at=_utcnow().isoformat(),
            min_c=min_c,
            max_c=max_c,
            excursion=excursion,
            notes=notes.strip(),
        )
        self._temperature_logs.append(log)
        return log

    def list_temperature_logs(self, storage_location: str | None = None) -> list[TemperatureLog]:
        if storage_location:
            return [t for t in self._temperature_logs if t.storage_location.lower() == storage_location.strip().lower()]
        return list(self._temperature_logs)

    # ------------------------------------------------------------------
    # PR 1.36 (PR 07): Reservation Release, Expiry Horizon, Traceability
    # ------------------------------------------------------------------
    def release_reservation(
        self,
        reservation_id: str,
        *,
        actor: str,
        reason: str,
    ) -> LotReservation:
        if not reason.strip():
            raise FoodSafetyError("A reason is required to release a reservation.", status_code=400)
        res = self._reservations.get(reservation_id)
        if not res:
            raise FoodSafetyError(f"Reservation '{reservation_id}' not found.", status_code=404)
        if res.status != "active":
            raise BlockedStockError(
                f"Reservation '{reservation_id}' cannot be released from status '{res.status}'."
            )
        lot = self.get_lot(res.lot_id)
        res.status = "released"
        lot.quantity_reserved = max(0, lot.quantity_reserved - res.quantity)
        lot.audit_log.append(
            LotAuditEntry(
                timestamp=_utcnow().isoformat(),
                actor=actor.strip(),
                action="release_reservation",
                from_state=lot.state.value,
                to_state=lot.state.value,
                reason=reason.strip(),
                details={"reservation_id": reservation_id, "quantity": res.quantity},
            )
        )
        return res

    def list_expiring_soon(
        self,
        *,
        within_days: int = 7,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        if within_days < 0:
            raise FoodSafetyError("within_days must be non-negative.", status_code=400)
        check_date = as_of or _today()
        horizon = check_date + timedelta(days=within_days)

        expiring: list[tuple[date, LotRecord]] = []
        unknown_expiry_count = 0
        for lot in self._lots.values():
            if not lot.is_allocatable(check_date):
                continue
            eff = lot.effective_expiry_date()
            if eff is None:
                unknown_expiry_count += 1
                continue
            if check_date <= eff <= horizon:
                expiring.append((eff, lot))

        expiring.sort(key=lambda pair: (pair[0], pair[1].received_at, pair[1].lot_id))
        items: list[dict[str, Any]] = []
        for eff, lot in expiring:
            entry = lot.to_dict(as_of=check_date)
            entry["days_until_expiry"] = (eff - check_date).days
            items.append(entry)

        return {
            "as_of": check_date.isoformat(),
            "within_days": within_days,
            "count": len(items),
            "unknown_expiry_available_count": unknown_expiry_count,
            "lots": items,
        }

    def get_lot_traceability(
        self,
        lot_id: str,
        *,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        lot = self.get_lot(lot_id)
        reservations = [asdict(r) for r in self._reservations.values() if r.lot_id == lot_id]
        distributions = [asdict(d) for d in self._distributions.values() if d.lot_id == lot_id]
        inspections = [
            {**asdict(i), "condition": i.condition.value}
            for i in self._inspections
            if i.lot_id == lot_id
        ]
        recalls = [asdict(rc) for rc in self._recalls.values() if lot_id in rc.impacted_lot_ids]
        return {
            "lot": lot.to_dict(as_of=as_of),
            "reservations": reservations,
            "distributions": distributions,
            "inspections": inspections,
            "recalls": recalls,
            "audit_log": [asdict(entry) for entry in lot.audit_log],
        }


food_safety_service = FoodSafetyService()
