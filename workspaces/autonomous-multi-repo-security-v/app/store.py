"""Persistent SQLite store with strict tenant isolation and an immutable evidence ledger.

Implements PR 1.2 for autonomous-multi-repo-security-v:
- Tenant-scoped CRUD for CI/CD security signals, vulnerability/compliance discrepancies,
  and automated triage/remediation actions.
- Canonical SHA-256 content hashing and tamper detection.
- Append-only, hash-chained compliance audit trail enforced by SQLite triggers.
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
VALID_COLLECTIONS = frozenset({"signals", "discrepancies", "triage_actions"})


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _to_plain_dict(obj: Any) -> dict[str, Any]:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return dict(obj)
    raise TypeError(f"Expected dict or Pydantic model, got {type(obj).__name__}")


def _validate_tenant_id(tenant_id: str) -> str:
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise ValueError("tenant_id must be a non-empty string")
    return tenant_id.strip()


def _validate_collection(collection: str) -> str:
    if collection not in VALID_COLLECTIONS:
        raise ValueError(
            f"Unsupported collection '{collection}'. Must be one of {sorted(VALID_COLLECTIONS)}"
        )
    return collection


def compute_content_hash(payload: Any) -> str:
    """Compute a deterministic SHA-256 hex digest over canonical JSON."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class TenantStore:
    """Thread-safe SQLite store with tenant isolation and an immutable evidence ledger."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;

                CREATE TABLE IF NOT EXISTS records (
                    tenant_id TEXT NOT NULL,
                    collection TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, collection, record_id)
                );

                CREATE INDEX IF NOT EXISTS idx_records_tenant_collection
                    ON records (tenant_id, collection, created_at);

                CREATE TABLE IF NOT EXISTS audit_ledger (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    audit_id TEXT NOT NULL UNIQUE,
                    tenant_id TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_audit_tenant_seq
                    ON audit_ledger (tenant_id, seq);

                CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
                BEFORE UPDATE ON audit_ledger
                BEGIN
                    SELECT RAISE(ABORT, 'audit_ledger is append-only: updates are forbidden');
                END;

                CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
                BEFORE DELETE ON audit_ledger
                BEGIN
                    SELECT RAISE(ABORT, 'audit_ledger is append-only: deletes are forbidden');
                END;
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------
    # Generic Tenant-Scoped CRUD
    # ------------------------------------------------------------------

    def put_record(
        self,
        tenant_id: str,
        collection: str,
        payload: Any,
        record_id: str | None = None,
        actor: str = "system",
    ) -> dict[str, Any]:
        """Insert or replace a tenant-scoped record and log an audit entry."""
        tid = _validate_tenant_id(tenant_id)
        col = _validate_collection(collection)
        data = _to_plain_dict(payload)
        rid = record_id or str(data.get("id") or uuid.uuid4())
        data["id"] = rid
        data["tenant_id"] = tid

        now = _utc_now_iso()
        content_hash = compute_content_hash(data)
        payload_json = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)

        with self._lock:
            existing = self._conn.execute(
                "SELECT created_at FROM records WHERE tenant_id = ? AND collection = ? AND record_id = ?",
                (tid, col, rid),
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            action = "update" if existing else "create"

            self._conn.execute(
                """
                INSERT INTO records (tenant_id, collection, record_id, payload_json, content_hash, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, collection, record_id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    content_hash = excluded.content_hash,
                    updated_at = excluded.updated_at
                """,
                (tid, col, rid, payload_json, content_hash, created_at, now),
            )
            self._append_audit_locked(
                tenant_id=tid,
                actor=actor,
                action=f"{col}.{action}",
                entity_type=col,
                entity_id=rid,
                details={"content_hash": content_hash},
            )
            self._conn.commit()

        return {
            "id": rid,
            "tenant_id": tid,
            "collection": col,
            "payload": data,
            "content_hash": content_hash,
            "created_at": created_at,
            "updated_at": now,
        }

    def get_record(
        self, tenant_id: str, collection: str, record_id: str
    ) -> dict[str, Any] | None:
        """Retrieve a single record strictly scoped to tenant_id."""
        tid = _validate_tenant_id(tenant_id)
        col = _validate_collection(collection)
        with self._lock:
            row = self._conn.execute(
                """
                SELECT tenant_id, collection, record_id, payload_json, content_hash, created_at, updated_at
                FROM records
                WHERE tenant_id = ? AND collection = ? AND record_id = ?
                """,
                (tid, col, record_id),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_record(row)

    def list_records(
        self, tenant_id: str, collection: str, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        """List records strictly scoped to tenant_id."""
        tid = _validate_tenant_id(tenant_id)
        col = _validate_collection(collection)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT tenant_id, collection, record_id, payload_json, content_hash, created_at, updated_at
                FROM records
                WHERE tenant_id = ? AND collection = ?
                ORDER BY created_at ASC, record_id ASC
                LIMIT ? OFFSET ?
                """,
                (tid, col, limit, offset),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def update_record(
        self,
        tenant_id: str,
        collection: str,
        record_id: str,
        patch: dict[str, Any],
        actor: str = "system",
    ) -> dict[str, Any] | None:
        """Merge patch fields into an existing tenant-scoped record."""
        tid = _validate_tenant_id(tenant_id)
        col = _validate_collection(collection)
        with self._lock:
            existing = self.get_record(tid, col, record_id)
            if existing is None:
                return None
            merged = dict(existing["payload"])
            merged.update(patch)
            merged["id"] = record_id
            merged["tenant_id"] = tid
            return self.put_record(tid, col, merged, record_id=record_id, actor=actor)

    def delete_record(
        self,
        tenant_id: str,
        collection: str,
        record_id: str,
        actor: str = "system",
    ) -> bool:
        """Delete a tenant-scoped record and log an immutable audit entry."""
        tid = _validate_tenant_id(tenant_id)
        col = _validate_collection(collection)
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM records WHERE tenant_id = ? AND collection = ? AND record_id = ?",
                (tid, col, record_id),
            )
            deleted = cur.rowcount > 0
            if deleted:
                self._append_audit_locked(
                    tenant_id=tid,
                    actor=actor,
                    action=f"{col}.delete",
                    entity_type=col,
                    entity_id=record_id,
                    details={"deleted": True},
                )
            self._conn.commit()
        return deleted

    def verify_record_integrity(
        self, tenant_id: str, collection: str, record_id: str
    ) -> bool:
        """Recompute SHA-256 over stored payload and verify it matches content_hash."""
        rec = self.get_record(tenant_id, collection, record_id)
        if rec is None:
            return False
        recomputed = compute_content_hash(rec["payload"])
        return recomputed == rec["content_hash"]

    # ------------------------------------------------------------------
    # Domain Convenience Methods
    # ------------------------------------------------------------------

    def save_signal(
        self, tenant_id: str, signal: Any, actor: str = "system"
    ) -> dict[str, Any]:
        return self.put_record(tenant_id, "signals", signal, actor=actor)

    def get_signal(self, tenant_id: str, signal_id: str) -> dict[str, Any] | None:
        return self.get_record(tenant_id, "signals", signal_id)

    def list_signals(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        return self.list_records(tenant_id, "signals", limit=limit, offset=offset)

    def save_discrepancy(
        self, tenant_id: str, discrepancy: Any, actor: str = "system"
    ) -> dict[str, Any]:
        return self.put_record(tenant_id, "discrepancies", discrepancy, actor=actor)

    def get_discrepancy(
        self, tenant_id: str, discrepancy_id: str
    ) -> dict[str, Any] | None:
        return self.get_record(tenant_id, "discrepancies", discrepancy_id)

    def list_discrepancies(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        return self.list_records(tenant_id, "discrepancies", limit=limit, offset=offset)

    def save_triage_action(
        self, tenant_id: str, triage_action: Any, actor: str = "system"
    ) -> dict[str, Any]:
        return self.put_record(tenant_id, "triage_actions", triage_action, actor=actor)

    def list_triage_actions(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        return self.list_records(tenant_id, "triage_actions", limit=limit, offset=offset)

    # ------------------------------------------------------------------
    # Immutable, Hash-Chained Evidence Ledger (Audit Trail)
    # ------------------------------------------------------------------

    def append_audit(
        self,
        tenant_id: str,
        actor: str,
        action: str,
        entity_type: str,
        entity_id: str,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append an immutable, hash-chained audit record for tenant_id."""
        tid = _validate_tenant_id(tenant_id)
        with self._lock:
            entry = self._append_audit_locked(
                tenant_id=tid,
                actor=actor,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                details=details or {},
            )
            self._conn.commit()
        return entry

    def _append_audit_locked(
        self,
        tenant_id: str,
        actor: str,
        action: str,
        entity_type: str,
        entity_id: str,
        details: dict[str, Any],
    ) -> dict[str, Any]:
        prev_row = self._conn.execute(
            "SELECT entry_hash FROM audit_ledger WHERE tenant_id = ? ORDER BY seq DESC LIMIT 1",
            (tenant_id,),
        ).fetchone()
        prev_hash = prev_row["entry_hash"] if prev_row else GENESIS_HASH

        audit_id = str(uuid.uuid4())
        created_at = _utc_now_iso()
        details_json = json.dumps(details, sort_keys=True, separators=(",", ":"), default=str)

        hash_material = {
            "audit_id": audit_id,
            "tenant_id": tenant_id,
            "actor": actor,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "details": details,
            "prev_hash": prev_hash,
            "created_at": created_at,
        }
        entry_hash = compute_content_hash(hash_material)

        self._conn.execute(
            """
            INSERT INTO audit_ledger (
                audit_id, tenant_id, actor, action, entity_type, entity_id,
                details_json, prev_hash, entry_hash, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                audit_id,
                tenant_id,
                actor,
                action,
                entity_type,
                entity_id,
                details_json,
                prev_hash,
                entry_hash,
                created_at,
            ),
        )
        return {
            "audit_id": audit_id,
            "tenant_id": tenant_id,
            "actor": actor,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "details": details,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash,
            "created_at": created_at,
        }

    def list_audit_records(
        self,
        tenant_id: str,
        entity_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """List audit ledger entries strictly scoped to tenant_id in chronological order."""
        tid = _validate_tenant_id(tenant_id)
        with self._lock:
            if entity_id is not None:
                rows = self._conn.execute(
                    """
                    SELECT audit_id, tenant_id, actor, action, entity_type, entity_id,
                           details_json, prev_hash, entry_hash, created_at
                    FROM audit_ledger
                    WHERE tenant_id = ? AND entity_id = ?
                    ORDER BY seq ASC
                    LIMIT ?
                    """,
                    (tid, entity_id, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT audit_id, tenant_id, actor, action, entity_type, entity_id,
                           details_json, prev_hash, entry_hash, created_at
                    FROM audit_ledger
                    WHERE tenant_id = ?
                    ORDER BY seq ASC
                    LIMIT ?
                    """,
                    (tid, limit),
                ).fetchall()
        return [self._row_to_audit(r) for r in rows]

    def verify_audit_chain(self, tenant_id: str) -> tuple[bool, list[str]]:
        """Verify hash-chain continuity and per-entry SHA-256 integrity for tenant_id."""
        tid = _validate_tenant_id(tenant_id)
        entries = self.list_audit_records(tid, limit=100_000)
        errors: list[str] = []
        expected_prev = GENESIS_HASH

        for idx, entry in enumerate(entries):
            if entry["prev_hash"] != expected_prev:
                errors.append(
                    f"Entry {idx} ({entry['audit_id']}): prev_hash mismatch "
                    f"(expected {expected_prev}, got {entry['prev_hash']})"
                )
            hash_material = {
                "audit_id": entry["audit_id"],
                "tenant_id": entry["tenant_id"],
                "actor": entry["actor"],
                "action": entry["action"],
                "entity_type": entry["entity_type"],
                "entity_id": entry["entity_id"],
                "details": entry["details"],
                "prev_hash": entry["prev_hash"],
                "created_at": entry["created_at"],
            }
            expected_hash = compute_content_hash(hash_material)
            if entry["entry_hash"] != expected_hash:
                errors.append(
                    f"Entry {idx} ({entry['audit_id']}): entry_hash mismatch "
                    f"(expected {expected_hash}, got {entry['entry_hash']})"
                )
            expected_prev = entry["entry_hash"]

        return (len(errors) == 0, errors)

    def backup_to(self, dest_path: str | Path) -> Path:
        """Create a consistent SQLite backup at dest_path."""
        target = Path(dest_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            dest_conn = sqlite3.connect(str(target))
            try:
                self._conn.backup(dest_conn)
            finally:
                dest_conn.close()
        return target

    def restore_from(self, src_path: str | Path) -> Path:
        """Restore the active SQLite database from a consistent backup file."""
        source = Path(src_path)
        if not source.is_file():
            raise FileNotFoundError(f"Backup file not found: {source}")
        with self._lock:
            src_conn = sqlite3.connect(str(source))
            try:
                src_conn.backup(self._conn)
            finally:
                src_conn.close()
            self._init_schema()
        return source

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["record_id"],
            "tenant_id": row["tenant_id"],
            "collection": row["collection"],
            "payload": json.loads(row["payload_json"]),
            "content_hash": row["content_hash"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _row_to_audit(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "audit_id": row["audit_id"],
            "tenant_id": row["tenant_id"],
            "actor": row["actor"],
            "action": row["action"],
            "entity_type": row["entity_type"],
            "entity_id": row["entity_id"],
            "details": json.loads(row["details_json"]),
            "prev_hash": row["prev_hash"],
            "entry_hash": row["entry_hash"],
            "created_at": row["created_at"],
        }
