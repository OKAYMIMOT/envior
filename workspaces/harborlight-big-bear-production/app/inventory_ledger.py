"""PR 1.6 (6.3 Inventory ledger): ACID transactional inventory ledger service.

Provides canonical on-hand, reserved, and available quantity tracking,
item metadata (categories, units, locations, thresholds), attributed stock
movements, idempotency, concurrency safety, and full ledger reconciliation.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class MovementType(str, Enum):
    RECEIVE = "receive"
    ADJUST = "adjust"
    RESERVE = "reserve"
    RELEASE = "release"
    TRANSFER_OUT = "transfer_out"
    TRANSFER_IN = "transfer_in"
    DISTRIBUTE = "distribute"
    WRITE_OFF = "write_off"
    CORRECTION = "correction"


class ReasonCode(str, Enum):
    DONATION_RECEIPT = "donation_receipt"
    PURCHASE_RECEIPT = "purchase_receipt"
    CYCLE_COUNT = "cycle_count"
    DAMAGE = "damage"
    SPOILAGE = "spoilage"
    EXPIRATION = "expiration"
    HOUSEHOLD_RESERVATION = "household_reservation"
    RESERVATION_RELEASE = "reservation_release"
    HOUSEHOLD_DISTRIBUTION = "household_distribution"
    LOCATION_TRANSFER = "location_transfer"
    DATA_CORRECTION = "data_correction"
    OTHER = "other"


MANUAL_REASON_REQUIRED = {
    MovementType.ADJUST,
    MovementType.WRITE_OFF,
    MovementType.CORRECTION,
}


class InventoryError(Exception):
    """Base error for inventory ledger operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ItemNotFoundError(InventoryError):
    def __init__(self, item_id: str) -> None:
        super().__init__(f"Inventory item not found: {item_id}", status_code=404)


class InsufficientStockError(InventoryError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class IdempotencyConflictError(InventoryError):
    def __init__(self, key: str) -> None:
        super().__init__(
            f"Idempotency key '{key}' was already used with a different request payload.",
            status_code=409,
        )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_payload(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class InventoryItem:
    item_id: str
    sku: str
    name: str
    category: str
    unit: str
    location: str
    min_threshold: int
    on_hand: int
    reserved: int
    created_at: str
    updated_at: str

    @property
    def available(self) -> int:
        return self.on_hand - self.reserved

    @property
    def low_stock(self) -> bool:
        return self.available <= self.min_threshold

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "sku": self.sku,
            "name": self.name,
            "category": self.category,
            "unit": self.unit,
            "location": self.location,
            "min_threshold": self.min_threshold,
            "on_hand": self.on_hand,
            "reserved": self.reserved,
            "available": self.available,
            "low_stock": self.low_stock,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class StockMovement:
    movement_id: str
    idempotency_key: str | None
    item_id: str
    movement_type: MovementType
    quantity: int
    delta_on_hand: int
    delta_reserved: int
    reason_code: ReasonCode
    note: str
    actor_id: str
    reference_id: str | None
    related_location: str | None
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "movement_id": self.movement_id,
            "idempotency_key": self.idempotency_key,
            "item_id": self.item_id,
            "movement_type": self.movement_type.value,
            "quantity": self.quantity,
            "delta_on_hand": self.delta_on_hand,
            "delta_reserved": self.delta_reserved,
            "reason_code": self.reason_code.value,
            "note": self.note,
            "actor_id": self.actor_id,
            "reference_id": self.reference_id,
            "related_location": self.related_location,
            "created_at": self.created_at,
        }


class InventoryLedgerService:
    """SQLite-backed ACID transactional inventory ledger.

    Uses a reentrant lock plus SQLite IMMEDIATE transactions to guarantee
    serializable balance updates, prevent negative or over-reserved stock
    under concurrency, and enforce idempotent posting.
    """

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            db_path,
            check_same_thread=False,
            isolation_level=None,  # Explicit BEGIN IMMEDIATE / COMMIT / ROLLBACK
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA foreign_keys = ON;")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS inventory_items (
                    item_id TEXT PRIMARY KEY,
                    sku TEXT NOT NULL,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    unit TEXT NOT NULL,
                    location TEXT NOT NULL,
                    min_threshold INTEGER NOT NULL DEFAULT 0 CHECK (min_threshold >= 0),
                    on_hand INTEGER NOT NULL DEFAULT 0 CHECK (on_hand >= 0),
                    reserved INTEGER NOT NULL DEFAULT 0 CHECK (reserved >= 0),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    CHECK (reserved <= on_hand),
                    UNIQUE (sku, location)
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS inventory_movements (
                    movement_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE,
                    request_hash TEXT,
                    item_id TEXT NOT NULL REFERENCES inventory_items(item_id),
                    movement_type TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    delta_on_hand INTEGER NOT NULL,
                    delta_reserved INTEGER NOT NULL,
                    reason_code TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    actor_id TEXT NOT NULL,
                    reference_id TEXT,
                    related_location TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS idempotency_records (
                    idempotency_key TEXT PRIMARY KEY,
                    request_hash TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def _row_to_item(self, row: sqlite3.Row) -> InventoryItem:
        return InventoryItem(
            item_id=row["item_id"],
            sku=row["sku"],
            name=row["name"],
            category=row["category"],
            unit=row["unit"],
            location=row["location"],
            min_threshold=int(row["min_threshold"]),
            on_hand=int(row["on_hand"]),
            reserved=int(row["reserved"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _row_to_movement(self, row: sqlite3.Row) -> StockMovement:
        return StockMovement(
            movement_id=row["movement_id"],
            idempotency_key=row["idempotency_key"],
            item_id=row["item_id"],
            movement_type=MovementType(row["movement_type"]),
            quantity=int(row["quantity"]),
            delta_on_hand=int(row["delta_on_hand"]),
            delta_reserved=int(row["delta_reserved"]),
            reason_code=ReasonCode(row["reason_code"]),
            note=row["note"],
            actor_id=row["actor_id"],
            reference_id=row["reference_id"],
            related_location=row["related_location"],
            created_at=row["created_at"],
        )

    def create_item(
        self,
        *,
        sku: str,
        name: str,
        category: str,
        unit: str,
        location: str,
        min_threshold: int = 0,
        initial_on_hand: int = 0,
        actor_id: str = "system",
        reason_code: ReasonCode = ReasonCode.DONATION_RECEIPT,
        note: str = "Initial stock balance",
    ) -> InventoryItem:
        if min_threshold < 0:
            raise InventoryError("min_threshold cannot be negative.")
        if initial_on_hand < 0:
            raise InventoryError("initial_on_hand cannot be negative.")
        if not actor_id.strip():
            raise InventoryError("actor_id is required for staff attribution.")

        now = _utc_now()
        item_id = f"item-{uuid.uuid4().hex[:10]}"

        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN IMMEDIATE;")
            try:
                cur.execute(
                    """
                    INSERT INTO inventory_items (
                        item_id, sku, name, category, unit, location,
                        min_threshold, on_hand, reserved, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?);
                    """,
                    (
                        item_id,
                        sku.strip(),
                        name.strip(),
                        category.strip(),
                        unit.strip(),
                        location.strip(),
                        min_threshold,
                        initial_on_hand,
                        now,
                        now,
                    ),
                )
                if initial_on_hand > 0:
                    cur.execute(
                        """
                        INSERT INTO inventory_movements (
                            movement_id, idempotency_key, request_hash, item_id,
                            movement_type, quantity, delta_on_hand, delta_reserved,
                            reason_code, note, actor_id, reference_id, related_location, created_at
                        ) VALUES (?, NULL, NULL, ?, ?, ?, ?, 0, ?, ?, ?, NULL, NULL, ?);
                        """,
                        (
                            f"mov-{uuid.uuid4().hex[:10]}",
                            item_id,
                            MovementType.RECEIVE.value,
                            initial_on_hand,
                            initial_on_hand,
                            reason_code.value,
                            note,
                            actor_id.strip(),
                            now,
                        ),
                    )
                cur.execute("COMMIT;")
            except sqlite3.IntegrityError as exc:
                cur.execute("ROLLBACK;")
                raise InventoryError(
                    f"Item with SKU '{sku}' already exists at location '{location}'."
                ) from exc
            except Exception:
                cur.execute("ROLLBACK;")
                raise

            return self.get_item(item_id)

    def get_item(self, item_id: str) -> InventoryItem:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM inventory_items WHERE item_id = ?;", (item_id,)
            ).fetchone()
            if row is None:
                raise ItemNotFoundError(item_id)
            return self._row_to_item(row)

    def list_items(
        self,
        *,
        category: str | None = None,
        location: str | None = None,
        low_stock_only: bool = False,
    ) -> list[InventoryItem]:
        clauses: list[str] = []
        params: list[Any] = []
        if category:
            clauses.append("LOWER(category) = LOWER(?)")
            params.append(category.strip())
        if location:
            clauses.append("LOWER(location) = LOWER(?)")
            params.append(location.strip())

        sql = "SELECT * FROM inventory_items"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY name ASC, location ASC;"

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            items = [self._row_to_item(r) for r in rows]
            if low_stock_only:
                items = [i for i in items if i.low_stock]
            return items

    def record_movement(
        self,
        *,
        item_id: str,
        movement_type: MovementType,
        quantity: int,
        actor_id: str,
        reason_code: ReasonCode | None = None,
        note: str = "",
        idempotency_key: str | None = None,
        reference_id: str | None = None,
        from_reservation: bool = False,
    ) -> dict[str, Any]:
        """Record a single-item stock movement atomically."""
        if not actor_id or not actor_id.strip():
            raise InventoryError("actor_id is required for staff attribution.")
        if movement_type in (MovementType.TRANSFER_IN, MovementType.TRANSFER_OUT):
            raise InventoryError("Use transfer_stock for cross-location transfers.")

        if movement_type in (MovementType.ADJUST, MovementType.CORRECTION):
            if quantity == 0:
                raise InventoryError("Adjustment/correction quantity must be non-zero.")
        else:
            if quantity <= 0:
                raise InventoryError(f"Quantity must be positive for {movement_type.value}.")

        if movement_type in MANUAL_REASON_REQUIRED and reason_code is None:
            raise InventoryError(
                f"reason_code is required for {movement_type.value} movements."
            )

        effective_reason = reason_code or self._default_reason(movement_type)

        payload_for_hash = {
            "op": "record_movement",
            "item_id": item_id,
            "movement_type": movement_type.value,
            "quantity": quantity,
            "actor_id": actor_id.strip(),
            "reason_code": effective_reason.value,
            "note": note,
            "reference_id": reference_id,
            "from_reservation": from_reservation,
        }
        req_hash = _hash_payload(payload_for_hash)

        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN IMMEDIATE;")
            try:
                if idempotency_key:
                    existing = cur.execute(
                        "SELECT request_hash, response_json FROM idempotency_records WHERE idempotency_key = ?;",
                        (idempotency_key,),
                    ).fetchone()
                    if existing is not None:
                        if existing["request_hash"] != req_hash:
                            cur.execute("ROLLBACK;")
                            raise IdempotencyConflictError(idempotency_key)
                        cur.execute("COMMIT;")
                        result = json.loads(existing["response_json"])
                        result["idempotent_replay"] = True
                        return result

                row = cur.execute(
                    "SELECT * FROM inventory_items WHERE item_id = ?;", (item_id,)
                ).fetchone()
                if row is None:
                    cur.execute("ROLLBACK;")
                    raise ItemNotFoundError(item_id)

                on_hand = int(row["on_hand"])
                reserved = int(row["reserved"])
                available = on_hand - reserved

                delta_on_hand, delta_reserved = self._compute_deltas(
                    movement_type=movement_type,
                    quantity=quantity,
                    on_hand=on_hand,
                    reserved=reserved,
                    available=available,
                    from_reservation=from_reservation,
                )

                new_on_hand = on_hand + delta_on_hand
                new_reserved = reserved + delta_reserved
                if new_on_hand < 0 or new_reserved < 0 or new_reserved > new_on_hand:
                    cur.execute("ROLLBACK;")
                    raise InsufficientStockError(
                        f"Stock invariant violated: on_hand={new_on_hand}, reserved={new_reserved}."
                    )

                now = _utc_now()
                movement_id = f"mov-{uuid.uuid4().hex[:10]}"

                cur.execute(
                    """
                    UPDATE inventory_items
                    SET on_hand = ?, reserved = ?, updated_at = ?
                    WHERE item_id = ?;
                    """,
                    (new_on_hand, new_reserved, now, item_id),
                )
                cur.execute(
                    """
                    INSERT INTO inventory_movements (
                        movement_id, idempotency_key, request_hash, item_id,
                        movement_type, quantity, delta_on_hand, delta_reserved,
                        reason_code, note, actor_id, reference_id, related_location, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?);
                    """,
                    (
                        movement_id,
                        idempotency_key,
                        req_hash if idempotency_key else None,
                        item_id,
                        movement_type.value,
                        quantity,
                        delta_on_hand,
                        delta_reserved,
                        effective_reason.value,
                        note,
                        actor_id.strip(),
                        reference_id,
                        now,
                    ),
                )

                updated_row = cur.execute(
                    "SELECT * FROM inventory_items WHERE item_id = ?;", (item_id,)
                ).fetchone()
                mov_row = cur.execute(
                    "SELECT * FROM inventory_movements WHERE movement_id = ?;",
                    (movement_id,),
                ).fetchone()

                result = {
                    "movement": self._row_to_movement(mov_row).to_dict(),
                    "item": self._row_to_item(updated_row).to_dict(),
                    "idempotent_replay": False,
                }

                if idempotency_key:
                    cur.execute(
                        """
                        INSERT INTO idempotency_records (
                            idempotency_key, request_hash, response_json, created_at
                        ) VALUES (?, ?, ?, ?);
                        """,
                        (idempotency_key, req_hash, json.dumps(result), now),
                    )

                cur.execute("COMMIT;")
                return result
            except InventoryError:
                if self._conn.in_transaction:
                    cur.execute("ROLLBACK;")
                raise
            except Exception:
                if self._conn.in_transaction:
                    cur.execute("ROLLBACK;")
                raise

    def transfer_stock(
        self,
        *,
        source_item_id: str,
        destination_location: str,
        quantity: int,
        actor_id: str,
        reason_code: ReasonCode = ReasonCode.LOCATION_TRANSFER,
        note: str = "",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Atomically transfer available stock from source item to destination location."""
        if quantity <= 0:
            raise InventoryError("Transfer quantity must be positive.")
        if not actor_id or not actor_id.strip():
            raise InventoryError("actor_id is required for staff attribution.")
        if not destination_location or not destination_location.strip():
            raise InventoryError("destination_location is required.")

        dest_loc = destination_location.strip()
        payload_for_hash = {
            "op": "transfer_stock",
            "source_item_id": source_item_id,
            "destination_location": dest_loc,
            "quantity": quantity,
            "actor_id": actor_id.strip(),
            "reason_code": reason_code.value,
            "note": note,
        }
        req_hash = _hash_payload(payload_for_hash)

        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN IMMEDIATE;")
            try:
                if idempotency_key:
                    existing = cur.execute(
                        "SELECT request_hash, response_json FROM idempotency_records WHERE idempotency_key = ?;",
                        (idempotency_key,),
                    ).fetchone()
                    if existing is not None:
                        if existing["request_hash"] != req_hash:
                            cur.execute("ROLLBACK;")
                            raise IdempotencyConflictError(idempotency_key)
                        cur.execute("COMMIT;")
                        result = json.loads(existing["response_json"])
                        result["idempotent_replay"] = True
                        return result

                src_row = cur.execute(
                    "SELECT * FROM inventory_items WHERE item_id = ?;",
                    (source_item_id,),
                ).fetchone()
                if src_row is None:
                    cur.execute("ROLLBACK;")
                    raise ItemNotFoundError(source_item_id)

                if src_row["location"].lower() == dest_loc.lower():
                    cur.execute("ROLLBACK;")
                    raise InventoryError(
                        "Destination location must differ from source location."
                    )

                src_on_hand = int(src_row["on_hand"])
                src_reserved = int(src_row["reserved"])
                src_available = src_on_hand - src_reserved
                if quantity > src_available:
                    cur.execute("ROLLBACK;")
                    raise InsufficientStockError(
                        f"Cannot transfer {quantity}; only {src_available} available at '{src_row['location']}'."
                    )

                now = _utc_now()
                transfer_ref = f"xfer-{uuid.uuid4().hex[:10]}"

                dest_row = cur.execute(
                    "SELECT * FROM inventory_items WHERE sku = ? AND LOWER(location) = LOWER(?);",
                    (src_row["sku"], dest_loc),
                ).fetchone()

                if dest_row is None:
                    dest_item_id = f"item-{uuid.uuid4().hex[:10]}"
                    cur.execute(
                        """
                        INSERT INTO inventory_items (
                            item_id, sku, name, category, unit, location,
                            min_threshold, on_hand, reserved, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?);
                        """,
                        (
                            dest_item_id,
                            src_row["sku"],
                            src_row["name"],
                            src_row["category"],
                            src_row["unit"],
                            dest_loc,
                            int(src_row["min_threshold"]),
                            quantity,
                            now,
                            now,
                        ),
                    )
                else:
                    dest_item_id = dest_row["item_id"]
                    cur.execute(
                        """
                        UPDATE inventory_items
                        SET on_hand = on_hand + ?, updated_at = ?
                        WHERE item_id = ?;
                        """,
                        (quantity, now, dest_item_id),
                    )

                cur.execute(
                    """
                    UPDATE inventory_items
                    SET on_hand = on_hand - ?, updated_at = ?
                    WHERE item_id = ?;
                    """,
                    (quantity, now, source_item_id),
                )

                out_id = f"mov-{uuid.uuid4().hex[:10]}"
                in_id = f"mov-{uuid.uuid4().hex[:10]}"

                cur.execute(
                    """
                    INSERT INTO inventory_movements (
                        movement_id, idempotency_key, request_hash, item_id,
                        movement_type, quantity, delta_on_hand, delta_reserved,
                        reason_code, note, actor_id, reference_id, related_location, created_at
                    ) VALUES (?, NULL, NULL, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        out_id,
                        source_item_id,
                        MovementType.TRANSFER_OUT.value,
                        quantity,
                        -quantity,
                        reason_code.value,
                        note,
                        actor_id.strip(),
                        transfer_ref,
                        dest_loc,
                        now,
                    ),
                )
                cur.execute(
                    """
                    INSERT INTO inventory_movements (
                        movement_id, idempotency_key, request_hash, item_id,
                        movement_type, quantity, delta_on_hand, delta_reserved,
                        reason_code, note, actor_id, reference_id, related_location, created_at
                    ) VALUES (?, NULL, NULL, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        in_id,
                        dest_item_id,
                        MovementType.TRANSFER_IN.value,
                        quantity,
                        quantity,
                        reason_code.value,
                        note,
                        actor_id.strip(),
                        transfer_ref,
                        src_row["location"],
                        now,
                    ),
                )

                updated_src = self._row_to_item(
                    cur.execute(
                        "SELECT * FROM inventory_items WHERE item_id = ?;",
                        (source_item_id,),
                    ).fetchone()
                )
                updated_dest = self._row_to_item(
                    cur.execute(
                        "SELECT * FROM inventory_items WHERE item_id = ?;",
                        (dest_item_id,),
                    ).fetchone()
                )
                mov_out = self._row_to_movement(
                    cur.execute(
                        "SELECT * FROM inventory_movements WHERE movement_id = ?;",
                        (out_id,),
                    ).fetchone()
                )
                mov_in = self._row_to_movement(
                    cur.execute(
                        "SELECT * FROM inventory_movements WHERE movement_id = ?;",
                        (in_id,),
                    ).fetchone()
                )

                result = {
                    "transfer_ref": transfer_ref,
                    "source_item": updated_src.to_dict(),
                    "destination_item": updated_dest.to_dict(),
                    "movements": [mov_out.to_dict(), mov_in.to_dict()],
                    "idempotent_replay": False,
                }

                if idempotency_key:
                    cur.execute(
                        """
                        INSERT INTO idempotency_records (
                            idempotency_key, request_hash, response_json, created_at
                        ) VALUES (?, ?, ?, ?);
                        """,
                        (idempotency_key, req_hash, json.dumps(result), now),
                    )

                cur.execute("COMMIT;")
                return result
            except InventoryError:
                if self._conn.in_transaction:
                    cur.execute("ROLLBACK;")
                raise
            except Exception:
                if self._conn.in_transaction:
                    cur.execute("ROLLBACK;")
                raise

    def list_movements(
        self,
        *,
        item_id: str | None = None,
        movement_type: MovementType | None = None,
        limit: int = 100,
    ) -> list[StockMovement]:
        clauses: list[str] = []
        params: list[Any] = []
        if item_id:
            clauses.append("item_id = ?")
            params.append(item_id)
        if movement_type:
            clauses.append("movement_type = ?")
            params.append(movement_type.value)

        sql = "SELECT * FROM inventory_movements"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY rowid DESC LIMIT ?;"
        params.append(limit)

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_movement(r) for r in rows]

    def reconcile(self, item_id: str | None = None) -> dict[str, Any]:
        """Verify stored item balances match the sum of all ledger movements."""
        with self._lock:
            if item_id:
                items = [self.get_item(item_id)]
            else:
                items = self.list_items()

            records: list[dict[str, Any]] = []
            discrepancies = 0
            for item in items:
                agg = self._conn.execute(
                    """
                    SELECT
                        COALESCE(SUM(delta_on_hand), 0) AS ledger_on_hand,
                        COALESCE(SUM(delta_reserved), 0) AS ledger_reserved,
                        COUNT(*) AS movement_count
                    FROM inventory_movements
                    WHERE item_id = ?;
                    """,
                    (item.item_id,),
                ).fetchone()

                ledger_on_hand = int(agg["ledger_on_hand"])
                ledger_reserved = int(agg["ledger_reserved"])
                ledger_available = ledger_on_hand - ledger_reserved
                matches = (
                    item.on_hand == ledger_on_hand
                    and item.reserved == ledger_reserved
                    and item.available == ledger_available
                )
                if not matches:
                    discrepancies += 1

                records.append(
                    {
                        "item_id": item.item_id,
                        "sku": item.sku,
                        "name": item.name,
                        "location": item.location,
                        "stored_on_hand": item.on_hand,
                        "stored_reserved": item.reserved,
                        "stored_available": item.available,
                        "ledger_on_hand": ledger_on_hand,
                        "ledger_reserved": ledger_reserved,
                        "ledger_available": ledger_available,
                        "movement_count": int(agg["movement_count"]),
                        "reconciled": matches,
                    }
                )

            return {
                "checked_items": len(records),
                "discrepancies": discrepancies,
                "reconciled": discrepancies == 0,
                "checked_at": _utc_now(),
                "items": records,
            }

    @staticmethod
    def _default_reason(movement_type: MovementType) -> ReasonCode:
        mapping = {
            MovementType.RECEIVE: ReasonCode.DONATION_RECEIPT,
            MovementType.RESERVE: ReasonCode.HOUSEHOLD_RESERVATION,
            MovementType.RELEASE: ReasonCode.RESERVATION_RELEASE,
            MovementType.DISTRIBUTE: ReasonCode.HOUSEHOLD_DISTRIBUTION,
        }
        return mapping.get(movement_type, ReasonCode.OTHER)

    @staticmethod
    def _compute_deltas(
        *,
        movement_type: MovementType,
        quantity: int,
        on_hand: int,
        reserved: int,
        available: int,
        from_reservation: bool,
    ) -> tuple[int, int]:
        if movement_type == MovementType.RECEIVE:
            return quantity, 0

        if movement_type == MovementType.RESERVE:
            if quantity > available:
                raise InsufficientStockError(
                    f"Cannot reserve {quantity}; only {available} available."
                )
            return 0, quantity

        if movement_type == MovementType.RELEASE:
            if quantity > reserved:
                raise InsufficientStockError(
                    f"Cannot release {quantity}; only {reserved} currently reserved."
                )
            return 0, -quantity

        if movement_type == MovementType.DISTRIBUTE:
            if from_reservation:
                if quantity > reserved:
                    raise InsufficientStockError(
                        f"Cannot distribute {quantity} from reservation; only {reserved} reserved."
                    )
                if quantity > on_hand:
                    raise InsufficientStockError(
                        f"Cannot distribute {quantity}; only {on_hand} on hand."
                    )
                return -quantity, -quantity
            if quantity > available:
                raise InsufficientStockError(
                    f"Cannot distribute {quantity} unreserved; only {available} available."
                )
            return -quantity, 0

        if movement_type == MovementType.WRITE_OFF:
            if quantity > available:
                raise InsufficientStockError(
                    f"Cannot write off {quantity}; only {available} unreserved available."
                )
            return -quantity, 0

        if movement_type in (MovementType.ADJUST, MovementType.CORRECTION):
            new_on_hand = on_hand + quantity
            if new_on_hand < 0:
                raise InsufficientStockError(
                    f"Adjustment of {quantity} would make on_hand negative ({new_on_hand})."
                )
            if new_on_hand < reserved:
                raise InsufficientStockError(
                    f"Adjustment of {quantity} would drop on_hand ({new_on_hand}) below reserved ({reserved})."
                )
            return quantity, 0

        raise InventoryError(f"Unsupported movement type: {movement_type.value}")
