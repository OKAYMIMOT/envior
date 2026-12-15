"""Phase 5 PR Z: Operational readiness — backup/restore verification, retention, and cleanup."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def backup_sqlite_db(source_db: Path, backup_path: Path) -> dict[str, Any]:
    """Create a consistent, hash-verified backup of a SQLite catalog or engineering memory DB."""
    if not source_db.is_file():
        raise FileNotFoundError(f"Source database not found: {source_db}")
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    with (
        closing(sqlite3.connect(str(source_db))) as src_conn,
        closing(sqlite3.connect(str(backup_path))) as dst_conn,
    ):
        src_conn.backup(dst_conn)
    return {
        "source": str(source_db),
        "backup": str(backup_path),
        "sha256": _sha256_file(backup_path),
        "size_bytes": backup_path.stat().st_size,
    }


def restore_and_verify_sqlite_db(
    backup_path: Path, target_db: Path, *, expected_sha256: str | None = None
) -> dict[str, Any]:
    """Restore a SQLite backup, verify checksum and SQLite integrity_check."""
    if not backup_path.is_file():
        raise FileNotFoundError(f"Backup file not found: {backup_path}")
    actual_sha = _sha256_file(backup_path)
    if expected_sha256 and actual_sha != expected_sha256:
        raise ValueError(f"Backup checksum mismatch: expected {expected_sha256}, got {actual_sha}")

    target_db.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup_path, target_db)
    with closing(sqlite3.connect(str(target_db))) as conn:
        check = conn.execute("PRAGMA integrity_check").fetchone()
        ok = bool(check and check[0] == "ok")
    if not ok:
        raise RuntimeError(f"Restored database failed integrity_check: {target_db}")

    return {
        "restored": str(target_db),
        "sha256": actual_sha,
        "integrity_ok": ok,
    }


def cleanup_expired_workspaces(
    workspaces_root: Path, *, max_age_seconds: int = 86400
) -> dict[str, Any]:
    """Remove expired temporary workspaces older than max_age_seconds."""
    if not workspaces_root.is_dir():
        return {"removed": [], "retained": []}
    now = time.time()
    removed: list[str] = []
    retained: list[str] = []
    for entry in sorted(workspaces_root.iterdir()):
        if not entry.is_dir():
            continue
        age = now - entry.stat().st_mtime
        if age >= max_age_seconds:
            shutil.rmtree(entry)
            removed.append(entry.name)
        else:
            retained.append(entry.name)
    return {"removed": removed, "retained": retained}
