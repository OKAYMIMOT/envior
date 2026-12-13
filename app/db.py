"""SQLite WAL database initialization, connection helper, and SHA-256 provenance."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")

DEFAULT_DB_PATH = Path("envior_app.db")
_MAX_BUSY_RETRIES = 3
_RETRY_BACKOFF_SEC = 0.05


def compute_sha256(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hex digest for a JSON-serializable dict."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _run_with_busy_retry(fn: Callable[[], T]) -> T:
    """Execute a SQLite operation with up to 3x retry on BUSY/locked errors."""
    last_err: sqlite3.OperationalError | None = None
    for attempt in range(_MAX_BUSY_RETRIES):
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if "busy" not in msg and "locked" not in msg:
                raise
            last_err = exc
            if attempt < _MAX_BUSY_RETRIES - 1:
                time.sleep(_RETRY_BACKOFF_SEC * (attempt + 1))
    assert last_err is not None
    raise last_err


def get_conn(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with WAL mode and foreign keys enabled."""

    def _connect() -> sqlite3.Connection:
        conn = sqlite3.connect(str(db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    return _run_with_busy_retry(_connect)


def init_db(db_path: str | Path = DEFAULT_DB_PATH) -> None:
    """Initialize core SQLite tables with WAL mode and foreign key constraints."""

    def _init() -> None:
        conn = get_conn(db_path)
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS discrepancies (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    provenance_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS evidence_items (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    discrepancy_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    content TEXT NOT NULL,
                    provenance_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (discrepancy_id) REFERENCES discrepancies(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS audit_ledger (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    provenance_hash TEXT NOT NULL,
                    prev_hash TEXT NOT NULL DEFAULT '',
                    entry_hash TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )
            for col in ("prev_hash", "entry_hash"):
                try:
                    conn.execute(
                        f"ALTER TABLE audit_ledger ADD COLUMN {col} TEXT NOT NULL DEFAULT '';"
                    )
                except sqlite3.OperationalError:
                    pass
            conn.commit()
        finally:
            conn.close()

    _run_with_busy_retry(_init)
