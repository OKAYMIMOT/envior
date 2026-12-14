"""PR 1.2 — Persistent store, tenant isolation & immutable evidence ledger.

Provides a thread-safe SQLite-backed store with:
- Strict tenant-scoped CRUD for signals, discrepancies, and triage actions.
- Canonical SHA-256 content hashing for every persisted record.
- Append-only, hash-chained immutable evidence ledger with SQLite triggers
  preventing UPDATE/DELETE and a cryptographic verification routine.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64
ALLOWED_ENTITY_TYPES = frozenset({"signal", "discrepancy", "triage_action"})


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def compute_content_hash(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hex digest for a JSON-serializable payload."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _validate_tenant_id(tenant_id: str) -> str:
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise ValueError("tenant_id must be a non-empty string")
    return tenant_id.strip()


def _validate_entity_type(entity_type: str) -> str:
    if entity_type not in ALLOWED_ENTITY_TYPES:
        raise ValueError(
            f"Unsupported entity_type '{entity_type}'. Allowed: {sorted(ALLOWED_ENTITY_TYPES)}"
        )
    return entity_type


class PersistentStore:
    """Tenant-isolated SQLite store with an append-only tamper-evident ledger."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode = WAL;
                PRAGMA foreign_keys = ON;

                CREATE TABLE IF NOT EXISTS records (
                    id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, entity_type, id)
                );

                CREATE INDEX IF NOT EXISTS idx_records_tenant_type
                    ON records (tenant_id, entity_type, created_at);

                CREATE TABLE IF NOT EXISTS audit_ledger (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    tenant_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_audit_tenant_seq
                    ON audit_ledger (tenant_id, seq);

                CREATE TRIGGER IF NOT EXISTS trg_audit_ledger_no_update
                BEFORE UPDATE ON audit_ledger
                BEGIN
                    SELECT RAISE(ABORT, 'audit_ledger is append-only: UPDATE forbidden');
                END;

                CREATE TRIGGER IF NOT EXISTS trg_audit_ledger_no_delete
                BEFORE DELETE ON audit_ledger
                BEGIN
                    SELECT RAISE(ABORT, 'audit_ledger is append-only: DELETE forbidden');
                END;
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def backup_to(self, dest_path: str | Path) -> Path:
        """Create a consistent SQLite backup snapshot at dest_path."""
        target = Path(dest_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._conn.commit()
            dest_conn = sqlite3.connect(str(target))
            try:
                self._conn.backup(dest_conn)
                dest_conn.commit()
            finally:
                dest_conn.close()
        return target

    def restore_from(self, src_path: str | Path) -> None:
        """Restore this store's database state from a SQLite backup snapshot."""
        source = Path(src_path)
        if not source.is_file():
            raise FileNotFoundError(f"Backup file not found: {source}")
        with self._lock:
            src_conn = sqlite3.connect(str(source))
            try:
                src_conn.backup(self._conn)
                self._conn.commit()
            finally:
                src_conn.close()

    # ------------------------------------------------------------------
    # Tenant-scoped CRUD
    # ------------------------------------------------------------------
    def create_record(
        self,
        tenant_id: str,
        entity_type: str,
        payload: dict[str, Any],
        *,
        record_id: str | None = None,
        actor: str = "system",
    ) -> dict[str, Any]:
        tenant_id = _validate_tenant_id(tenant_id)
        entity_type = _validate_entity_type(entity_type)
        rec_id = record_id or str(uuid.uuid4())
        now = utc_now_iso()
        payload_copy = dict(payload)
        content_hash = compute_content_hash(payload_copy)
        payload_json = canonical_json(payload_copy)

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO records (
                    id, tenant_id, entity_type, payload_json, content_hash, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (rec_id, tenant_id, entity_type, payload_json, content_hash, now, now),
            )
            self._append_audit_locked(
                tenant_id=tenant_id,
                action="create",
                entity_type=entity_type,
                entity_id=rec_id,
                actor=actor,
                details={"content_hash": content_hash},
            )
            self._conn.commit()

        return {
            "id": rec_id,
            "tenant_id": tenant_id,
            "entity_type": entity_type,
            "payload": payload_copy,
            "content_hash": content_hash,
            "created_at": now,
            "updated_at": now,
        }

    def get_record(
        self,
        tenant_id: str,
        entity_type: str,
        record_id: str,
    ) -> dict[str, Any] | None:
        tenant_id = _validate_tenant_id(tenant_id)
        entity_type = _validate_entity_type(entity_type)
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    id, tenant_id, entity_type, payload_json, content_hash, created_at, updated_at
                FROM records
                WHERE tenant_id = ? AND entity_type = ? AND id = ?
                """,
                (tenant_id, entity_type, record_id),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def list_records(
        self,
        tenant_id: str,
        entity_type: str,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        tenant_id = _validate_tenant_id(tenant_id)
        entity_type = _validate_entity_type(entity_type)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    id, tenant_id, entity_type, payload_json, content_hash, created_at, updated_at
                FROM records
                WHERE tenant_id = ? AND entity_type = ?
                ORDER BY created_at ASC, id ASC
                LIMIT ? OFFSET ?
                """,
                (tenant_id, entity_type, limit, offset),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def update_record(
        self,
        tenant_id: str,
        entity_type: str,
        record_id: str,
        updates: dict[str, Any],
        *,
        actor: str = "system",
    ) -> dict[str, Any] | None:
        tenant_id = _validate_tenant_id(tenant_id)
        entity_type = _validate_entity_type(entity_type)
        with self._lock:
            existing = self.get_record(tenant_id, entity_type, record_id)
            if existing is None:
                return None
            merged = dict(existing["payload"])
            merged.update(updates)
            new_hash = compute_content_hash(merged)
            now = utc_now_iso()
            self._conn.execute(
                """
                UPDATE records
                SET payload_json = ?, content_hash = ?, updated_at = ?
                WHERE tenant_id = ? AND entity_type = ? AND id = ?
                """,
                (canonical_json(merged), new_hash, now, tenant_id, entity_type, record_id),
            )
            self._append_audit_locked(
                tenant_id=tenant_id,
                action="update",
                entity_type=entity_type,
                entity_id=record_id,
                actor=actor,
                details={
                    "previous_hash": existing["content_hash"],
                    "content_hash": new_hash,
                },
            )
            self._conn.commit()
            return {
                "id": record_id,
                "tenant_id": tenant_id,
                "entity_type": entity_type,
                "payload": merged,
                "content_hash": new_hash,
                "created_at": existing["created_at"],
                "updated_at": now,
            }

    def delete_record(
        self,
        tenant_id: str,
        entity_type: str,
        record_id: str,
        *,
        actor: str = "system",
    ) -> bool:
        tenant_id = _validate_tenant_id(tenant_id)
        entity_type = _validate_entity_type(entity_type)
        with self._lock:
            existing = self.get_record(tenant_id, entity_type, record_id)
            if existing is None:
                return False
            cursor = self._conn.execute(
                """
                DELETE FROM records
                WHERE tenant_id = ? AND entity_type = ? AND id = ?
                """,
                (tenant_id, entity_type, record_id),
            )
            if cursor.rowcount == 0:
                return False
            self._append_audit_locked(
                tenant_id=tenant_id,
                action="delete",
                entity_type=entity_type,
                entity_id=record_id,
                actor=actor,
                details={"deleted_hash": existing["content_hash"]},
            )
            self._conn.commit()
            return True

    def verify_record_integrity(
        self,
        tenant_id: str,
        entity_type: str,
        record_id: str,
    ) -> bool:
        """Verify that a stored record's payload still matches its stored SHA-256 content_hash."""
        rec = self.get_record(tenant_id, entity_type, record_id)
        if rec is None:
            return False
        return compute_content_hash(rec["payload"]) == rec["content_hash"]

    # ------------------------------------------------------------------
    # Immutable append-only evidence ledger
    # ------------------------------------------------------------------
    def _compute_entry_hash(
        self,
        *,
        event_id: str,
        tenant_id: str,
        action: str,
        entity_type: str,
        entity_id: str,
        actor: str,
        details_json: str,
        prev_hash: str,
        created_at: str,
    ) -> str:
        material = canonical_json(
            {
                "event_id": event_id,
                "tenant_id": tenant_id,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "actor": actor,
                "details_json": details_json,
                "prev_hash": prev_hash,
                "created_at": created_at,
            }
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def _append_audit_locked(
        self,
        *,
        tenant_id: str,
        action: str,
        entity_type: str,
        entity_id: str,
        actor: str,
        details: dict[str, Any],
    ) -> dict[str, Any]:
        last_row = self._conn.execute(
            """
            SELECT entry_hash
            FROM audit_ledger
            WHERE tenant_id = ?
            ORDER BY seq DESC
            LIMIT 1
            """,
            (tenant_id,),
        ).fetchone()
        prev_hash = last_row["entry_hash"] if last_row else GENESIS_HASH
        event_id = str(uuid.uuid4())
        created_at = utc_now_iso()
        details_json = canonical_json(details)
        entry_hash = self._compute_entry_hash(
            event_id=event_id,
            tenant_id=tenant_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor=actor,
            details_json=details_json,
            prev_hash=prev_hash,
            created_at=created_at,
        )
        cursor = self._conn.execute(
            """
            INSERT INTO audit_ledger (
                event_id, tenant_id, action, entity_type, entity_id,
                actor, details_json, prev_hash, entry_hash, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                tenant_id,
                action,
                entity_type,
                entity_id,
                actor,
                details_json,
                prev_hash,
                entry_hash,
                created_at,
            ),
        )
        return {
            "seq": cursor.lastrowid,
            "event_id": event_id,
            "tenant_id": tenant_id,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "actor": actor,
            "details": details,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash,
            "created_at": created_at,
        }

    def append_audit(
        self,
        tenant_id: str,
        action: str,
        entity_type: str,
        entity_id: str,
        *,
        actor: str = "system",
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        tenant_id = _validate_tenant_id(tenant_id)
        with self._lock:
            entry = self._append_audit_locked(
                tenant_id=tenant_id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                actor=actor,
                details=details or {},
            )
            self._conn.commit()
            return entry

    def list_audit(self, tenant_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        tenant_id = _validate_tenant_id(tenant_id)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT seq, event_id, tenant_id, action, entity_type, entity_id,
                       actor, details_json, prev_hash, entry_hash, created_at
                FROM audit_ledger
                WHERE tenant_id = ?
                ORDER BY seq ASC
                LIMIT ?
                """,
                (tenant_id, limit),
            ).fetchall()
        return [self._row_to_audit(r) for r in rows]

    def verify_ledger(self, tenant_id: str) -> tuple[bool, list[str]]:
        """Verify the hash chain and entry digests for a tenant's evidence ledger."""
        tenant_id = _validate_tenant_id(tenant_id)
        errors: list[str] = []
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT seq, event_id, tenant_id, action, entity_type, entity_id,
                       actor, details_json, prev_hash, entry_hash, created_at
                FROM audit_ledger
                WHERE tenant_id = ?
                ORDER BY seq ASC
                """,
                (tenant_id,),
            ).fetchall()

        expected_prev = GENESIS_HASH
        for row in rows:
            if row["prev_hash"] != expected_prev:
                errors.append(
                    f"seq={row['seq']} prev_hash mismatch: "
                    f"expected {expected_prev}, got {row['prev_hash']}"
                )
            recomputed = self._compute_entry_hash(
                event_id=row["event_id"],
                tenant_id=row["tenant_id"],
                action=row["action"],
                entity_type=row["entity_type"],
                entity_id=row["entity_id"],
                actor=row["actor"],
                details_json=row["details_json"],
                prev_hash=row["prev_hash"],
                created_at=row["created_at"],
            )
            if recomputed != row["entry_hash"]:
                errors.append(
                    f"seq={row['seq']} entry_hash mismatch: "
                    f"expected {recomputed}, got {row['entry_hash']}"
                )
            expected_prev = row["entry_hash"]

        return (len(errors) == 0, errors)

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "tenant_id": row["tenant_id"],
            "entity_type": row["entity_type"],
            "payload": json.loads(row["payload_json"]),
            "content_hash": row["content_hash"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _row_to_audit(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "seq": row["seq"],
            "event_id": row["event_id"],
            "tenant_id": row["tenant_id"],
            "action": row["action"],
            "entity_type": row["entity_type"],
            "entity_id": row["entity_id"],
            "actor": row["actor"],
            "details": json.loads(row["details_json"]),
            "prev_hash": row["prev_hash"],
            "entry_hash": row["entry_hash"],
            "created_at": row["created_at"],
        }
