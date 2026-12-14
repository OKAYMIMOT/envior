"""SQLite durability layer for DscvrySrch service stores.

Persists and restores all DscvrySrch in-memory stores into a single SQLite
database so state survives process restarts across all Discovery endpoints.
"""

from __future__ import annotations

import pickle
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

STORE_ATTRS: tuple[str, ...] = (
    "tenancy_store",
    "source_registry",
    "artifact_store",
    "data_quality_store",
    "evidence_ledger_store",
    "document_index_store",
    "knowledge_graph_store",
    "registries_store",
    "experiment_store",
    "measurement_store",
    "research_memory_store",
)


class DiscoveryStatePersistence:
    """SQLite-backed snapshot persistence for all DscvrySrch service stores."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dscvrysrch_store_snapshots (
                    store_name TEXT PRIMARY KEY,
                    payload BLOB NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def load_store(self, store_name: str) -> Any | None:
        """Load a previously persisted store instance by name, if present."""
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT payload FROM dscvrysrch_store_snapshots WHERE store_name = ?",
                (store_name,),
            ).fetchone()
        if row is None:
            return None
        return pickle.loads(row[0])

    def save_store(self, store_name: str, store_obj: Any) -> None:
        """Persist a single store instance to SQLite."""
        blob = pickle.dumps(store_obj, protocol=pickle.HIGHEST_PROTOCOL)
        now = datetime.now(UTC).isoformat()
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO dscvrysrch_store_snapshots (store_name, payload, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(store_name) DO UPDATE SET
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (store_name, sqlite3.Binary(blob), now),
            )
            conn.commit()

    def save_all(self, app_state: Any) -> int:
        """Persist all present DscvrySrch stores on ``app.state``. Returns count saved."""
        saved = 0
        for attr in STORE_ATTRS:
            obj = getattr(app_state, attr, None)
            if obj is not None:
                self.save_store(attr, obj)
                saved += 1
        return saved
