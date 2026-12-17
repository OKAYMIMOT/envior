"""Thread-safe Advanced Food Inventory & Traceability Service with FEFO (PR QA-26)."""

from __future__ import annotations

import threading
import uuid
from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Tuple

from app.inventory_models import (
    AdjustmentRequest,
    AllocationLine,
    AllocationRequest,
    AllocationResult,
    DamageRequest,
    InventoryLot,
    InventoryLotCreate,
    ItemCategory,
    ItemCondition,
    LotStatus,
    MovementType,
    QuarantineOrRecallRequest,
    ReconcileRequest,
    Reservation,
    ReservationLine,
    ReservationRequest,
    StockCountRecord,
    StockCountRequest,
    StockCountVariance,
    StockMovement,
    TransferRequest,
)


class InventoryError(Exception):
    """Base error for inventory operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class LotNotFoundError(InventoryError):
    def __init__(self, lot_id: str) -> None:
        super().__init__(f"Inventory lot '{lot_id}' not found", status_code=404)


class ConcurrencyConflictError(InventoryError):
    def __init__(self, lot_id: str, expected: int, actual: int) -> None:
        super().__init__(
            f"Concurrency conflict on lot '{lot_id}': expected version {expected}, current version is {actual}",
            status_code=409,
        )


class InsufficientStockError(InventoryError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class AuthorizationRequiredError(InventoryError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=403)


class InventoryService:
    """In-memory thread-safe inventory engine with FEFO, traceability, and optimistic locking."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._lots: Dict[str, InventoryLot] = {}
        self._movements: List[StockMovement] = []
        self._reservations: Dict[str, Reservation] = {}
        self._allocations: Dict[str, AllocationResult] = {}
        self._stock_counts: Dict[str, StockCountRecord] = {}

    def reset(self) -> None:
        with self._lock:
            self._lots.clear()
            self._movements.clear()
            self._reservations.clear()
            self._allocations.clear()
            self._stock_counts.clear()

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _check_version(lot: InventoryLot, expected_version: Optional[int]) -> None:
        if expected_version is not None and lot.version != expected_version:
            raise ConcurrencyConflictError(lot.id, expected_version, lot.version)

    def _record_movement(
        self,
        lot: InventoryLot,
        movement_type: MovementType,
        quantity_delta: float,
        quantity_before: float,
        quantity_after: float,
        actor: str,
        reason: Optional[str] = None,
        reference_id: Optional[str] = None,
        target_location: Optional[str] = None,
        override_authorized_by: Optional[str] = None,
        override_reason: Optional[str] = None,
    ) -> StockMovement:
        mv = StockMovement(
            id=f"mv-{uuid.uuid4().hex[:12]}",
            lot_id=lot.id,
            sku=lot.sku,
            movement_type=movement_type,
            quantity_delta=round(quantity_delta, 6),
            quantity_before=round(quantity_before, 6),
            quantity_after=round(quantity_after, 6),
            storage_location=lot.storage_location,
            target_location=target_location,
            actor=actor,
            reason=reason,
            reference_id=reference_id,
            override_authorized_by=override_authorized_by,
            override_reason=override_reason,
            created_at=self._now(),
        )
        self._movements.append(mv)
        return mv

    def _sync_depleted_status(self, lot: InventoryLot) -> None:
        if lot.status == LotStatus.AVAILABLE and lot.quantity_on_hand <= 0:
            lot.status = LotStatus.DEPLETED
        elif lot.status == LotStatus.DEPLETED and lot.quantity_on_hand > 0:
            lot.status = LotStatus.AVAILABLE

    def receive_lot(self, payload: InventoryLotCreate) -> InventoryLot:
        with self._lock:
            lot_id = f"lot-{uuid.uuid4().hex[:12]}"
            status = LotStatus.AVAILABLE
            if payload.condition == ItemCondition.QUARANTINED:
                status = LotStatus.QUARANTINED
            elif payload.condition == ItemCondition.RECALLED:
                status = LotStatus.RECALLED

            lot = InventoryLot(
                id=lot_id,
                sku=payload.sku.strip().upper(),
                item_name=payload.item_name.strip(),
                category=payload.category,
                supplier_name=payload.supplier_name,
                donation_source=payload.donation_source,
                source_type=payload.source_type,
                unit_of_measure=payload.unit_of_measure,
                quantity_on_hand=round(payload.quantity, 6),
                quantity_reserved=0.0,
                quantity_damaged=0.0,
                received_at=payload.received_at or self._now(),
                lot_number=payload.lot_number,
                batch_id=payload.batch_id,
                expiration_date=payload.expiration_date,
                storage_location=payload.storage_location.strip(),
                condition=payload.condition,
                status=status,
                version=1,
                notes=payload.notes,
            )
            self._lots[lot_id] = lot
            self._record_movement(
                lot=lot,
                movement_type=MovementType.RECEIVE,
                quantity_delta=lot.quantity_on_hand,
                quantity_before=0.0,
                quantity_after=lot.quantity_on_hand,
                actor=payload.actor,
                reason=payload.notes or "Initial receipt",
            )
            return lot.model_copy(deep=True)

    def get_lot(self, lot_id: str) -> InventoryLot:
        with self._lock:
            lot = self._lots.get(lot_id)
            if not lot:
                raise LotNotFoundError(lot_id)
            return lot.model_copy(deep=True)

    def list_lots(
        self,
        sku: Optional[str] = None,
        category: Optional[ItemCategory] = None,
        storage_location: Optional[str] = None,
        status: Optional[LotStatus] = None,
        include_depleted: bool = True,
    ) -> List[InventoryLot]:
        with self._lock:
            results: List[InventoryLot] = []
            for lot in self._lots.values():
                if sku and lot.sku != sku.strip().upper():
                    continue
                if category and lot.category != category:
                    continue
                if storage_location and lot.storage_location != storage_location:
                    continue
                if status and lot.status != status:
                    continue
                if not include_depleted and lot.quantity_on_hand <= 0:
                    continue
                results.append(lot.model_copy(deep=True))
            results.sort(
                key=lambda x: (
                    x.expiration_date is None,
                    x.expiration_date or date.max,
                    x.received_at,
                    x.id,
                )
            )
            return results

    def adjust_lot(self, lot_id: str, req: AdjustmentRequest) -> InventoryLot:
        with self._lock:
            lot = self._lots.get(lot_id)
            if not lot:
                raise LotNotFoundError(lot_id)
            self._check_version(lot, req.expected_version)

            before = lot.quantity_on_hand
            after = round(before + req.quantity_delta, 6)
            if after < lot.quantity_reserved:
                raise InsufficientStockError(
                    f"Adjustment would reduce on-hand ({after}) below reserved quantity ({lot.quantity_reserved})"
                )
            if after < 0:
                raise InsufficientStockError("Adjustment cannot result in negative inventory")

            lot.quantity_on_hand = after
            lot.version += 1
            self._sync_depleted_status(lot)

            self._record_movement(
                lot=lot,
                movement_type=MovementType.ADJUSTMENT,
                quantity_delta=req.quantity_delta,
                quantity_before=before,
                quantity_after=after,
                actor=req.actor,
                reason=req.reason,
            )
            return lot.model_copy(deep=True)

    def record_damage(self, lot_id: str, req: DamageRequest) -> InventoryLot:
        with self._lock:
            lot = self._lots.get(lot_id)
            if not lot:
                raise LotNotFoundError(lot_id)
            self._check_version(lot, req.expected_version)

            if req.quantity > lot.quantity_available:
                raise InsufficientStockError(
                    f"Cannot mark {req.quantity} damaged; only {lot.quantity_available} available"
                )

            before = lot.quantity_on_hand
            lot.quantity_on_hand = round(lot.quantity_on_hand - req.quantity, 6)
            lot.quantity_damaged = round(lot.quantity_damaged + req.quantity, 6)
            if lot.quantity_on_hand == 0:
                lot.condition = req.mark_condition
            lot.version += 1
            self._sync_depleted_status(lot)

            self._record_movement(
                lot=lot,
                movement_type=MovementType.DAMAGE,
                quantity_delta=-req.quantity,
                quantity_before=before,
                quantity_after=lot.quantity_on_hand,
                actor=req.actor,
                reason=req.reason,
            )
            return lot.model_copy(deep=True)

    def transfer_stock(self, lot_id: str, req: TransferRequest) -> Tuple[InventoryLot, InventoryLot]:
        with self._lock:
            source = self._lots.get(lot_id)
            if not source:
                raise LotNotFoundError(lot_id)
            self._check_version(source, req.expected_version)

            target_loc = req.target_location.strip()
            if target_loc == source.storage_location:
                raise InventoryError("Target location must differ from source storage location", status_code=400)
            if req.quantity > source.quantity_available:
                raise InsufficientStockError(
                    f"Cannot transfer {req.quantity}; only {source.quantity_available} available in {source.storage_location}"
                )

            src_before = source.quantity_on_hand
            source.quantity_on_hand = round(source.quantity_on_hand - req.quantity, 6)
            source.version += 1
            self._sync_depleted_status(source)

            transfer_ref = f"trf-{uuid.uuid4().hex[:10]}"
            self._record_movement(
                lot=source,
                movement_type=MovementType.TRANSFER_OUT,
                quantity_delta=-req.quantity,
                quantity_before=src_before,
                quantity_after=source.quantity_on_hand,
                actor=req.actor,
                reason=req.reason,
                reference_id=transfer_ref,
                target_location=target_loc,
            )

            dest_id = f"lot-{uuid.uuid4().hex[:12]}"
            dest = InventoryLot(
                id=dest_id,
                sku=source.sku,
                item_name=source.item_name,
                category=source.category,
                supplier_name=source.supplier_name,
                donation_source=source.donation_source,
                source_type=source.source_type,
                unit_of_measure=source.unit_of_measure,
                quantity_on_hand=round(req.quantity, 6),
                quantity_reserved=0.0,
                quantity_damaged=0.0,
                received_at=source.received_at,
                lot_number=source.lot_number,
                batch_id=source.batch_id,
                expiration_date=source.expiration_date,
                storage_location=target_loc,
                condition=source.condition,
                status=source.status if source.status != LotStatus.DEPLETED else LotStatus.AVAILABLE,
                version=1,
                notes=f"Transferred from {source.id} ({source.storage_location})",
            )
            self._lots[dest_id] = dest
            self._record_movement(
                lot=dest,
                movement_type=MovementType.TRANSFER_IN,
                quantity_delta=req.quantity,
                quantity_before=0.0,
                quantity_after=dest.quantity_on_hand,
                actor=req.actor,
                reason=req.reason,
                reference_id=transfer_ref,
                target_location=target_loc,
            )
            return source.model_copy(deep=True), dest.model_copy(deep=True)

    def quarantine_lot(self, lot_id: str, req: QuarantineOrRecallRequest) -> InventoryLot:
        with self._lock:
            lot = self._lots.get(lot_id)
            if not lot:
                raise LotNotFoundError(lot_id)
            self._check_version(lot, req.expected_version)

            lot.status = LotStatus.QUARANTINED
            lot.condition = ItemCondition.QUARANTINED
            lot.version += 1
            self._record_movement(
                lot=lot,
                movement_type=MovementType.QUARANTINE,
                quantity_delta=0.0,
                quantity_before=lot.quantity_on_hand,
                quantity_after=lot.quantity_on_hand,
                actor=req.actor,
                reason=req.reason,
                reference_id=req.reference_id,
            )
            return lot.model_copy(deep=True)

    def recall_lot(self, lot_id: str, req: QuarantineOrRecallRequest) -> InventoryLot:
        with self._lock:
            lot = self._lots.get(lot_id)
            if not lot:
                raise LotNotFoundError(lot_id)
            self._check_version(lot, req.expected_version)

            lot.status = LotStatus.RECALLED
            lot.condition = ItemCondition.RECALLED
            lot.version += 1
            self._record_movement(
                lot=lot,
                movement_type=MovementType.RECALL,
                quantity_delta=0.0,
                quantity_before=lot.quantity_on_hand,
                quantity_after=lot.quantity_on_hand,
                actor=req.actor,
                reason=req.reason,
                reference_id=req.reference_id,
            )
            return lot.model_copy(deep=True)

    def _get_fefo_candidates(
        self,
        sku: str,
        as_of: date,
        allow_expired_override: bool = False,
        override_authorized_by: Optional[str] = None,
        override_reason: Optional[str] = None,
    ) -> List[InventoryLot]:
        normalized_sku = sku.strip().upper()
        if allow_expired_override:
            if not override_authorized_by or not override_reason:
                raise AuthorizationRequiredError(
                    "Manual exception override requires both 'override_authorized_by' and 'override_reason'"
                )

        eligible: List[InventoryLot] = []
        for lot in self._lots.values():
            if lot.sku != normalized_sku:
                continue
            if lot.quantity_available <= 0:
                continue
            # Always block recalled and quarantined stock
            if lot.status in (LotStatus.RECALLED, LotStatus.QUARANTINED):
                continue
            if lot.condition in (
                ItemCondition.RECALLED,
                ItemCondition.QUARANTINED,
                ItemCondition.DAMAGED,
                ItemCondition.SPOILED,
            ):
                continue
            # Check expiration
            if lot.expiration_date is not None and lot.expiration_date < as_of:
                if not allow_expired_override:
                    continue
            eligible.append(lot)

        # FEFO sort: earliest expiration date first; non-expiring (None) last; tie-break by received_at, id
        eligible.sort(
            key=lambda x: (
                x.expiration_date is None,
                x.expiration_date or date.max,
                x.received_at,
                x.id,
            )
        )
        return eligible

    def get_fefo_eligible(self, sku: str, as_of_date: Optional[date] = None) -> List[InventoryLot]:
        with self._lock:
            as_of = as_of_date or date.today()
            return [lot.model_copy(deep=True) for lot in self._get_fefo_candidates(sku, as_of)]

    def create_reservation(self, req: ReservationRequest) -> Reservation:
        with self._lock:
            as_of = req.as_of_date or date.today()
            candidates = self._get_fefo_candidates(
                sku=req.sku,
                as_of=as_of,
                allow_expired_override=req.allow_expired_override,
                override_authorized_by=req.override_authorized_by,
                override_reason=req.override_reason,
            )

            total_avail = sum(lot.quantity_available for lot in candidates)
            if total_avail + 1e-9 < req.quantity:
                raise InsufficientStockError(
                    f"Insufficient FEFO-eligible stock for SKU '{req.sku.upper()}': requested {req.quantity}, available {round(total_avail, 6)}"
                )

            remaining = req.quantity
            lines: List[ReservationLine] = []
            for lot in candidates:
                if remaining <= 0:
                    break
                take = round(min(lot.quantity_available, remaining), 6)
                before_avail = lot.quantity_available
                lot.quantity_reserved = round(lot.quantity_reserved + take, 6)
                lot.version += 1
                remaining = round(remaining - take, 6)

                lines.append(
                    ReservationLine(
                        lot_id=lot.id,
                        lot_number=lot.lot_number,
                        expiration_date=lot.expiration_date,
                        storage_location=lot.storage_location,
                        quantity=take,
                    )
                )
                self._record_movement(
                    lot=lot,
                    movement_type=MovementType.RESERVE,
                    quantity_delta=-take,
                    quantity_before=before_avail,
                    quantity_after=lot.quantity_available,
                    actor=req.actor,
                    reason=f"Reserved for {req.reference_id}",
                    reference_id=req.reference_id,
                    override_authorized_by=req.override_authorized_by if req.allow_expired_override else None,
                    override_reason=req.override_reason if req.allow_expired_override else None,
                )

            reservation = Reservation(
                id=f"res-{uuid.uuid4().hex[:12]}",
                sku=req.sku.strip().upper(),
                reference_id=req.reference_id,
                total_quantity=round(req.quantity, 6),
                lines=lines,
                status="active",
                actor=req.actor,
                created_at=self._now(),
                override_authorized_by=req.override_authorized_by if req.allow_expired_override else None,
                override_reason=req.override_reason if req.allow_expired_override else None,
            )
            self._reservations[reservation.id] = reservation
            return reservation.model_copy(deep=True)

    def release_reservation(self, reservation_id: str, actor: str, reason: str = "Reservation released") -> Reservation:
        with self._lock:
            res = self._reservations.get(reservation_id)
            if not res:
                raise InventoryError(f"Reservation '{reservation_id}' not found", status_code=404)
            if res.status != "active":
                raise InventoryError(f"Reservation '{reservation_id}' is already {res.status}", status_code=409)

            for line in res.lines:
                lot = self._lots.get(line.lot_id)
                if lot:
                    before_avail = lot.quantity_available
                    lot.quantity_reserved = round(max(0.0, lot.quantity_reserved - line.quantity), 6)
                    lot.version += 1
                    self._record_movement(
                        lot=lot,
                        movement_type=MovementType.RESERVE_RELEASE,
                        quantity_delta=line.quantity,
                        quantity_before=before_avail,
                        quantity_after=lot.quantity_available,
                        actor=actor,
                        reason=reason,
                        reference_id=res.reference_id,
                    )

            res.status = "released"
            return res.model_copy(deep=True)

    def allocate_from_reservation(self, reservation_id: str, actor: str) -> AllocationResult:
        with self._lock:
            res = self._reservations.get(reservation_id)
            if not res:
                raise InventoryError(f"Reservation '{reservation_id}' not found", status_code=404)
            if res.status != "active":
                raise InventoryError(f"Reservation '{reservation_id}' is already {res.status}", status_code=409)

            # Verify none of the reserved lots were recalled or quarantined after reservation
            for line in res.lines:
                lot = self._lots.get(line.lot_id)
                if not lot:
                    raise LotNotFoundError(line.lot_id)
                if lot.status in (LotStatus.RECALLED, LotStatus.QUARANTINED):
                    raise InventoryError(
                        f"Reserved lot '{lot.id}' is now {lot.status.value} and cannot be allocated",
                        status_code=409,
                    )

            alloc_lines: List[AllocationLine] = []
            for line in res.lines:
                lot = self._lots[line.lot_id]
                before = lot.quantity_on_hand
                lot.quantity_reserved = round(max(0.0, lot.quantity_reserved - line.quantity), 6)
                lot.quantity_on_hand = round(lot.quantity_on_hand - line.quantity, 6)
                lot.version += 1
                self._sync_depleted_status(lot)

                alloc_lines.append(
                    AllocationLine(
                        lot_id=lot.id,
                        lot_number=lot.lot_number,
                        expiration_date=lot.expiration_date,
                        storage_location=lot.storage_location,
                        quantity=line.quantity,
                    )
                )
                self._record_movement(
                    lot=lot,
                    movement_type=MovementType.ALLOCATE,
                    quantity_delta=-line.quantity,
                    quantity_before=before,
                    quantity_after=lot.quantity_on_hand,
                    actor=actor,
                    reason=f"Allocated from reservation {res.id}",
                    reference_id=res.reference_id,
                    override_authorized_by=res.override_authorized_by,
                    override_reason=res.override_reason,
                )

            res.status = "allocated"
            result = AllocationResult(
                id=f"alloc-{uuid.uuid4().hex[:12]}",
                sku=res.sku,
                reference_id=res.reference_id,
                total_allocated=res.total_quantity,
                lines=alloc_lines,
                actor=actor,
                created_at=self._now(),
                override_authorized_by=res.override_authorized_by,
                override_reason=res.override_reason,
            )
            self._allocations[result.id] = result
            return result.model_copy(deep=True)

    def allocate_fefo(self, req: AllocationRequest) -> AllocationResult:
        with self._lock:
            as_of = req.as_of_date or date.today()
            candidates = self._get_fefo_candidates(
                sku=req.sku,
                as_of=as_of,
                allow_expired_override=req.allow_expired_override,
                override_authorized_by=req.override_authorized_by,
                override_reason=req.override_reason,
            )

            total_avail = sum(lot.quantity_available for lot in candidates)
            if total_avail + 1e-9 < req.quantity:
                raise InsufficientStockError(
                    f"Insufficient FEFO-eligible stock for SKU '{req.sku.upper()}': requested {req.quantity}, available {round(total_avail, 6)}"
                )

            remaining = req.quantity
            lines: List[AllocationLine] = []
            for lot in candidates:
                if remaining <= 0:
                    break
                take = round(min(lot.quantity_available, remaining), 6)
                before = lot.quantity_on_hand
                lot.quantity_on_hand = round(lot.quantity_on_hand - take, 6)
                lot.version += 1
                self._sync_depleted_status(lot)
                remaining = round(remaining - take, 6)

                lines.append(
                    AllocationLine(
                        lot_id=lot.id,
                        lot_number=lot.lot_number,
                        expiration_date=lot.expiration_date,
                        storage_location=lot.storage_location,
                        quantity=take,
                    )
                )
                self._record_movement(
                    lot=lot,
                    movement_type=MovementType.ALLOCATE,
                    quantity_delta=-take,
                    quantity_before=before,
                    quantity_after=lot.quantity_on_hand,
                    actor=req.actor,
                    reason=f"FEFO allocation for {req.reference_id}",
                    reference_id=req.reference_id,
                    override_authorized_by=req.override_authorized_by if req.allow_expired_override else None,
                    override_reason=req.override_reason if req.allow_expired_override else None,
                )

            result = AllocationResult(
                id=f"alloc-{uuid.uuid4().hex[:12]}",
                sku=req.sku.strip().upper(),
                reference_id=req.reference_id,
                total_allocated=round(req.quantity, 6),
                lines=lines,
                actor=req.actor,
                created_at=self._now(),
                override_authorized_by=req.override_authorized_by if req.allow_expired_override else None,
                override_reason=req.override_reason if req.allow_expired_override else None,
            )
            self._allocations[result.id] = result
            return result.model_copy(deep=True)

    def record_stock_count(self, req: StockCountRequest) -> StockCountRecord:
        with self._lock:
            variances: List[StockCountVariance] = []
            for item in req.items:
                lot = self._lots.get(item.lot_id)
                if not lot:
                    raise LotNotFoundError(item.lot_id)
                variance = round(item.counted_quantity - lot.quantity_on_hand, 6)
                variances.append(
                    StockCountVariance(
                        lot_id=lot.id,
                        sku=lot.sku,
                        storage_location=lot.storage_location,
                        system_quantity=lot.quantity_on_hand,
                        counted_quantity=item.counted_quantity,
                        variance=variance,
                    )
                )

            record = StockCountRecord(
                id=f"cnt-{uuid.uuid4().hex[:12]}",
                actor=req.actor,
                notes=req.notes,
                variances=variances,
                reconciled=False,
                created_at=self._now(),
            )
            self._stock_counts[record.id] = record
            return record.model_copy(deep=True)

    def reconcile_stock_count(self, count_id: str, req: ReconcileRequest) -> StockCountRecord:
        with self._lock:
            record = self._stock_counts.get(count_id)
            if not record:
                raise InventoryError(f"Stock count '{count_id}' not found", status_code=404)
            if record.reconciled:
                raise InventoryError(f"Stock count '{count_id}' is already reconciled", status_code=409)

            for v in record.variances:
                lot = self._lots.get(v.lot_id)
                if not lot:
                    raise LotNotFoundError(v.lot_id)
                if v.counted_quantity < lot.quantity_reserved:
                    raise InsufficientStockError(
                        f"Cannot reconcile lot '{lot.id}' to {v.counted_quantity} below reserved quantity {lot.quantity_reserved}"
                    )
                delta = round(v.counted_quantity - lot.quantity_on_hand, 6)
                before = lot.quantity_on_hand
                lot.quantity_on_hand = v.counted_quantity
                lot.version += 1
                self._sync_depleted_status(lot)

                if delta != 0:
                    self._record_movement(
                        lot=lot,
                        movement_type=MovementType.RECONCILE,
                        quantity_delta=delta,
                        quantity_before=before,
                        quantity_after=lot.quantity_on_hand,
                        actor=req.actor,
                        reason=req.reason,
                        reference_id=record.id,
                    )

            record.reconciled = True
            record.reconciled_at = self._now()
            return record.model_copy(deep=True)

    def get_history(
        self,
        lot_id: Optional[str] = None,
        sku: Optional[str] = None,
        movement_type: Optional[MovementType] = None,
    ) -> List[StockMovement]:
        with self._lock:
            results: List[StockMovement] = []
            for mv in self._movements:
                if lot_id and mv.lot_id != lot_id:
                    continue
                if sku and mv.sku != sku.strip().upper():
                    continue
                if movement_type and mv.movement_type != movement_type:
                    continue
                results.append(mv.model_copy(deep=True))
            return results


inventory_service = InventoryService()
