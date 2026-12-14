"""Safe JSON + atomic SQLite durability layer for DscvrySrch service stores.

Replaces unsafe pickle deserialization with strict allowlisted JSON
serialization of store state (Pydantic BaseModels, dataclasses, dicts, lists,
sets, tuples, datetimes, Paths, and Enums) persisted atomically inside a single
SQLite WAL transaction.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib
import json
import sqlite3
import threading
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel


class PersistenceCorruptionError(RuntimeError):
    """Raised when persisted Discovery state fails SHA-256 integrity verification."""


STORE_ATTRS: tuple[str, ...] = (
    "tenancy_store",
    "schema_registry",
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

_ALLOWED_MODULE_PREFIXES: tuple[str, ...] = (
    "packages.dscvrysrch.",
    "packages.discovery_contracts.",
    "packages.evidence.",
    "packages.frontier.",
)


def _resolve_allowed_type(type_ref: str) -> type[Any]:
    """Resolve a module:QualName reference strictly within allowlisted packages."""
    if ":" not in type_ref:
        raise ValueError(f"Invalid type reference: {type_ref!r}")
    mod_name, cls_name = type_ref.split(":", 1)
    if not mod_name.startswith(_ALLOWED_MODULE_PREFIXES):
        raise ValueError(f"Disallowed module in persisted state: {mod_name!r}")
    mod = importlib.import_module(mod_name)
    cls: Any = getattr(mod, cls_name)
    if not isinstance(cls, type):
        raise ValueError(f"Resolved attribute is not a class: {type_ref!r}")
    return cls


def _encode_value(value: Any) -> Any:
    """Safely encode Python/Pydantic objects into JSON-compatible structures."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Enum):
        return {
            "__type__": "enum",
            "ref": f"{type(value).__module__}:{type(value).__name__}",
            "value": value.value,
        }
    if isinstance(value, datetime):
        return {"__type__": "datetime", "value": value.isoformat()}
    if isinstance(value, Path):
        return {"__type__": "path", "value": str(value)}
    if isinstance(value, bytes):
        return {"__type__": "bytes", "value": value.hex()}
    if isinstance(value, BaseModel):
        return {
            "__type__": "pydantic",
            "ref": f"{type(value).__module__}:{type(value).__name__}",
            "data": value.model_dump(mode="json"),
        }
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            "__type__": "dataclass",
            "ref": f"{type(value).__module__}:{type(value).__name__}",
            "data": {
                f.name: _encode_value(getattr(value, f.name)) for f in dataclasses.fields(value)
            },
        }
    if isinstance(value, dict):
        return {
            "__type__": "dict",
            "items": [[_encode_value(k), _encode_value(v)] for k, v in value.items()],
        }
    if isinstance(value, list):
        return [_encode_value(v) for v in value]
    if isinstance(value, tuple):
        return {"__type__": "tuple", "items": [_encode_value(v) for v in value]}
    if isinstance(value, set):
        return {"__type__": "set", "items": [_encode_value(v) for v in value]}
    # Fallback for non-serializable runtime helpers (e.g. locks/callbacks): skip safely
    return {"__type__": "skipped"}


def _decode_value(raw: Any) -> Any:
    """Decode JSON-compatible structures back into allowlisted Python/Pydantic types."""
    if raw is None or isinstance(raw, bool | int | float | str):
        return raw
    if isinstance(raw, list):
        return [_decode_value(v) for v in raw]
    if isinstance(raw, dict):
        tag = raw.get("__type__")
        if tag == "skipped":
            return None
        if tag == "datetime":
            return datetime.fromisoformat(raw["value"])
        if tag == "path":
            return Path(raw["value"])
        if tag == "bytes":
            return bytes.fromhex(raw["value"])
        if tag == "tuple":
            return tuple(_decode_value(v) for v in raw["items"])
        if tag == "set":
            return {_decode_value(v) for v in raw["items"]}
        if tag == "dict":
            return {_decode_value(k): _decode_value(v) for k, v in raw["items"]}
        if tag == "enum":
            cls = _resolve_allowed_type(raw["ref"])
            return cls(raw["value"])
        if tag == "pydantic":
            cls = _resolve_allowed_type(raw["ref"])
            return cls.model_validate(raw["data"])
        if tag == "dataclass":
            cls = _resolve_allowed_type(raw["ref"])
            kwargs = {k: _decode_value(v) for k, v in raw["data"].items()}
            return cls(**kwargs)
        return {k: _decode_value(v) for k, v in raw.items()}
    return raw


class DiscoveryStatePersistence:
    """Atomic, safe JSON SQLite snapshot persistence for all DscvrySrch stores."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=FULL;")
        return conn

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dscvrysrch_store_json (
                    store_name TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    sha256 TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                )
                """
            )

    def restore_into(self, store_name: str, store_obj: Any) -> bool:
        """Restore persisted JSON attributes into an initialized store instance."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json, sha256 FROM dscvrysrch_store_json WHERE store_name = ?",
                (store_name,),
            ).fetchone()
        if row is None:
            return False
        payload_json, expected_sha = row[0], row[1]
        actual_sha = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        if expected_sha and actual_sha != expected_sha:
            raise PersistenceCorruptionError(
                f"SHA-256 mismatch for persisted store '{store_name}': "
                f"expected {expected_sha}, got {actual_sha}"
            )
        data = json.loads(payload_json)
        if not isinstance(data, dict):
            raise PersistenceCorruptionError(
                f"Corrupted persisted payload for store '{store_name}'"
            )
        for attr, encoded in data.items():
            if isinstance(encoded, dict) and encoded.get("__type__") == "skipped":
                continue
            setattr(store_obj, attr, _decode_value(encoded))
        return True

    def save_all(self, app_state: Any) -> int:
        """Atomically persist all present DscvrySrch stores in a single SQLite transaction."""
        now = datetime.now(UTC).isoformat()
        rows_to_write: list[tuple[str, str, str, str]] = []
        with self._lock:
            for attr in STORE_ATTRS:
                obj = getattr(app_state, attr, None)
                if obj is None or not hasattr(obj, "__dict__"):
                    continue
                encoded_dict = {
                    k: _encode_value(v)
                    for k, v in obj.__dict__.items()
                    if not callable(v) and not k.startswith("__")
                }
                payload_json = json.dumps(encoded_dict, sort_keys=True)
                digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
                rows_to_write.append((attr, payload_json, digest, now))

            if not rows_to_write:
                return 0

            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.executemany(
                    """
                    INSERT INTO dscvrysrch_store_json (store_name, payload_json, sha256, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(store_name) DO UPDATE SET
                        payload_json = excluded.payload_json,
                        sha256 = excluded.sha256,
                        updated_at = excluded.updated_at
                    """,
                    rows_to_write,
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
        return len(rows_to_write)
