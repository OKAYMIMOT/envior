"""PR 1.35 (PR 06): Inventory ledger transaction integrity, atomic batching, and audit.

Preserves and extends the PR 1.6 InventoryLedgerService with:
- Atomic multi-movement batch transactions (all-or-nothing rollback + idempotency)
- Full ledger integrity audit (non-negative invariants, attribution, reason codes,
  transfer symmetry, and reconciliation parity)
- Canonical metadata & low-stock threshold alert reporting
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from app.inventory_ledger import (
    MANUAL_REASON_REQUIRED,
    IdempotencyConflictError,
    InventoryError,
    InventoryLedgerService,
    ItemNotFoundError,
    MovementType,
    ReasonCode,
    _hash_payload,
    _utc_now,
)


@dataclass(frozen=True)
class BatchMovementSpec:
    item_id: str
    movement_type: MovementType
    quantity: int
    reason_code: ReasonCode | None = None
    note: str = ""
    reference_id: str | None = None
    from_reservation: bool = False


class InventoryIntegrityService:
    """Transaction integrity, atomic batching, and audit layer over InventoryLedgerService."""

    def __init__(self, ledger: InventoryLedgerService) -> None:
        self._ledger = ledger

    @property
    def ledger(self) -> InventoryLedgerService:
        return self._ledger

    def get_metadata(self) -> dict[str, Any]:
        """Return canonical movement types, reason codes, units, categories, locations, and alerts."""
        items = self._ledger.list_items()
        categories = sorted({i.category for i in items})
        units = sorted({i.unit for i in items})
        locations = sorted({i.location for i in items})
        low_stock_items = [i.to_dict() for i in items if i.low_stock]

        return {
            "movement_types": [m.value for m in MovementType],
            "reason_codes": [r.value for r in ReasonCode],
            "manual_reason_required": sorted(m.value for m in MANUAL_REASON_REQUIRED),
            "active_categories": categories,
            "active_units": units,
            "active_locations": locations,
            "total_items": len(items),
            "low_stock_count": len(low_stock_items),
            "low_stock_alerts": low_stock_items,
        }

    def execute_batch(
        self,
        *,
        movements: list[BatchMovementSpec],
        actor_id: str,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Execute multiple stock movements atomically in a single SQLite IMMEDIATE transaction.

        If any movement fails validation or stock checks, the entire batch rolls back.
        """
        if not movements:
            raise InventoryError("Batch must contain at least one movement.")
        if not actor_id or not actor_id.strip():
            raise InventoryError("actor_id is required for staff attribution.")

        actor = actor_id.strip()
        payload_fingerprint = _hash_payload(
            {
                "op": "batch_movements",
                "actor_id": actor,
                "movements": [
                    {
                        "item_id": m.item_id,
                        "movement_type": m.movement_type.value,
                        "quantity": m.quantity,
                        "reason_code": m.reason_code.value if m.reason_code else None,
                        "note": m.note.strip(),
                        "reference_id": m.reference_id,
                        "from_reservation": m.from_reservation,
                    }
                    for m in movements
                ],
            }
        )

        # Pre-validate movement parameters before touching the DB
        for idx, spec in enumerate(movements):
            if spec.movement_type in (MovementType.TRANSFER_OUT, MovementType.TRANSFER_IN):
                raise InventoryError(
                    f"Movement #{idx + 1}: use /api/v1/inventory/transfers for stock transfers."
                )
            if spec.movement_type in (MovementType.ADJUST, MovementType.CORRECTION):
                if spec.quantity == 0:
                    raise InventoryError(
                        f"Movement #{idx + 1}: adjustment/correction quantity must be non-zero."
                    )
            else:
                if spec.quantity <= 0:
                    raise InventoryError(
                        f"Movement #{idx + 1}: quantity must be greater than zero."
                    )
            if spec.movement_type in MANUAL_REASON_REQUIRED:
                if spec.reason_code is None:
                    raise InventoryError(
                        f"Movement #{idx + 1}: reason_code is required for {spec.movement_type.value}."
                    )
                if not spec.note.strip():
                    raise InventoryError(
                        f"Movement #{idx + 1}: note is required for {spec.movement_type.value}."
                    )

        batch_id = f"batch-{uuid.uuid4().hex[:10]}"
        now = _utc_now()

        with self._ledger._lock:
            cur = self._ledger._conn.cursor()
            cur.execute("BEGIN IMMEDIATE;")
            try:
                if idempotency_key:
                    existing = cur.execute(
                        "SELECT request_hash, response_json FROM idempotency_records WHERE idempotency_key = ?;",
                        (idempotency_key,),
                    ).fetchone()
                    if existing is not None:
                        if existing["request_hash"] != payload_fingerprint:
                            raise IdempotencyConflictError(idempotency_key)
                        cur.execute("COMMIT;")
                        cached = json.loads(existing["response_json"])
                        cached["idempotent_replay"] = True
                        return cached

                recorded_movements: list[dict[str, Any]] = []
                updated_items: dict[str, dict[str, Any]] = {}

                for spec in movements:
                    row = cur.execute(
                        "SELECT * FROM inventory_items WHERE item_id = ?;",
                        (spec.item_id,),
                    ).fetchone()
                    if row is None:
                        raise ItemNotFoundError(spec.item_id)

                    item = self._ledger._row_to_item(row)
                    effective_reason = (
                        spec.reason_code
                        if spec.reason_code is not None
                        else self._ledger._default_reason(spec.movement_type)
                    )
                    delta_on_hand, delta_reserved = self._ledger._compute_deltas(
                        movement_type=spec.movement_type,
                        quantity=spec.quantity,
                        on_hand=item.on_hand,
                        reserved=item.reserved,
                        available=item.available,
                        from_reservation=spec.from_reservation,
                    )
                    new_on_hand = item.on_hand + delta_on_hand
                    new_reserved = item.reserved + delta_reserved

                    cur.execute(
                        """
                        UPDATE inventory_items
                        SET on_hand = ?, reserved = ?, updated_at = ?
                        WHERE item_id = ?;
                        """,
                        (new_on_hand, new_reserved, now, spec.item_id),
                    )

                    movement_id = f"mov-{uuid.uuid4().hex[:10]}"
                    ref_id = spec.reference_id or batch_id
                    cur.execute(
                        """
                        INSERT INTO inventory_movements (
                            movement_id, idempotency_key, request_hash, item_id,
                            movement_type, quantity, delta_on_hand, delta_reserved,
                            reason_code, note, actor_id, reference_id, related_location, created_at
                        ) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?);
                        """,
                        (
                            movement_id,
                            payload_fingerprint,
                            spec.item_id,
                            spec.movement_type.value,
                            spec.quantity,
                            delta_on_hand,
                            delta_reserved,
                            effective_reason.value,
                            spec.note.strip(),
                            actor,
                            ref_id,
                            now,
                        ),
                    )

                    updated_row = cur.execute(
                        "SELECT * FROM inventory_items WHERE item_id = ?;",
                        (spec.item_id,),
                    ).fetchone()
                    mov_row = cur.execute(
                        "SELECT * FROM inventory_movements WHERE movement_id = ?;",
                        (movement_id,),
                    ).fetchone()

                    updated_items[spec.item_id] = self._ledger._row_to_item(updated_row).to_dict()
                    recorded_movements.append(self._ledger._row_to_movement(mov_row).to_dict())

                result: dict[str, Any] = {
                    "batch_id": batch_id,
                    "actor_id": actor,
                    "movement_count": len(recorded_movements),
                    "movements": recorded_movements,
                    "updated_items": list(updated_items.values()),
                    "committed_at": now,
                    "idempotent_replay": False,
                }

                if idempotency_key:
                    cur.execute(
                        """
                        INSERT INTO idempotency_records (
                            idempotency_key, request_hash, response_json, created_at
                        ) VALUES (?, ?, ?, ?);
                        """,
                        (idempotency_key, payload_fingerprint, json.dumps(result), now),
                    )

                cur.execute("COMMIT;")
                return result
            except Exception:
                if self._ledger._conn.in_transaction:
                    cur.execute("ROLLBACK;")
                raise

    def audit_integrity(self) -> dict[str, Any]:
        """Run a comprehensive transaction integrity audit across items and ledger movements."""
        with self._ledger._lock:
            items = self._ledger.list_items()
            recon = self._ledger.reconcile()

            balance_violations: list[dict[str, Any]] = []
            for item in items:
                if item.on_hand < 0 or item.reserved < 0 or item.available < 0:
                    balance_violations.append(
                        {
                            "item_id": item.item_id,
                            "sku": item.sku,
                            "on_hand": item.on_hand,
                            "reserved": item.reserved,
                            "available": item.available,
                        }
                    )

            unattributed_rows = self._ledger._conn.execute(
                "SELECT movement_id, item_id FROM inventory_movements WHERE TRIM(actor_id) = '';"
            ).fetchall()
            unattributed = [dict(r) for r in unattributed_rows]

            manual_types = tuple(m.value for m in MANUAL_REASON_REQUIRED)
            placeholders = ",".join("?" for _ in manual_types)
            missing_reason_rows = self._ledger._conn.execute(
                f"""
                SELECT movement_id, item_id, movement_type
                FROM inventory_movements
                WHERE movement_type IN ({placeholders})
                  AND (TRIM(reason_code) = '' OR TRIM(note) = '');
                """,
                manual_types,
            ).fetchall()
            missing_manual_reasons = [dict(r) for r in missing_reason_rows]

            # Check transfer symmetry: every transfer_out reference_id has matching transfer_in sum
            transfer_rows = self._ledger._conn.execute(
                """
                SELECT
                    reference_id,
                    SUM(CASE WHEN movement_type = 'transfer_out' THEN quantity ELSE 0 END) AS out_qty,
                    SUM(CASE WHEN movement_type = 'transfer_in' THEN quantity ELSE 0 END) AS in_qty
                FROM inventory_movements
                WHERE movement_type IN ('transfer_out', 'transfer_in')
                GROUP BY reference_id
                HAVING out_qty != in_qty;
                """
            ).fetchall()
            asymmetric_transfers = [dict(r) for r in transfer_rows]

            total_movements = int(
                self._ledger._conn.execute(
                    "SELECT COUNT(*) AS cnt FROM inventory_movements;"
                ).fetchone()["cnt"]
            )
            idempotency_keys_tracked = int(
                self._ledger._conn.execute(
                    "SELECT COUNT(*) AS cnt FROM idempotency_records;"
                ).fetchone()["cnt"]
            )

            checks = {
                "non_negative_and_no_over_reservation": len(balance_violations) == 0,
                "all_movements_attributed": len(unattributed) == 0,
                "manual_movements_documented": len(missing_manual_reasons) == 0,
                "transfer_symmetry_intact": len(asymmetric_transfers) == 0,
                "ledger_reconciled": bool(recon["reconciled"]),
            }
            integrity_passed = all(checks.values())

            return {
                "pr": "PR 1.35 (PR 06)",
                "integrity_passed": integrity_passed,
                "checked_at": _utc_now(),
                "summary": {
                    "total_items": len(items),
                    "total_movements": total_movements,
                    "idempotency_keys_tracked": idempotency_keys_tracked,
                    "reconciliation_discrepancies": recon["discrepancies"],
                    "low_stock_items": sum(1 for i in items if i.low_stock),
                },
                "checks": checks,
                "violations": {
                    "balance_violations": balance_violations,
                    "unattributed_movements": unattributed,
                    "missing_manual_reasons": missing_manual_reasons,
                    "asymmetric_transfers": asymmetric_transfers,
                },
                "reconciliation": recon,
            }

    def generate_reconcile_report(self, *, actor_id: str, item_id: str | None = None) -> dict[str, Any]:
        """Generate an attributed reconciliation & integrity report."""
        if not actor_id or not actor_id.strip():
            raise InventoryError("actor_id is required to generate a reconciliation report.")
        recon = self._ledger.reconcile(item_id=item_id)
        audit = self.audit_integrity()
        return {
            "report_id": f"recon-{uuid.uuid4().hex[:10]}",
            "generated_by": actor_id.strip(),
            "generated_at": _utc_now(),
            "scope_item_id": item_id,
            "reconciled": recon["reconciled"],
            "integrity_passed": audit["integrity_passed"],
            "checked_items": recon["checked_items"],
            "discrepancies": recon["discrepancies"],
            "checks": audit["checks"],
            "items": recon["items"],
        }
