"""Pytest acceptance tests for PR 1.1: Core Domain Models, SQLite WAL & SHA-256 Provenance."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.db import compute_sha256, get_conn, init_db
from app.models import APIError, AuditLedgerEntry, DiscrepancyRecord, EvidenceItem


def test_discrepancy_model_validation_rejects_invalid_severity() -> None:
    """Rejects invalid severity and empty title with ValidationError."""
    with pytest.raises(ValidationError):
        DiscrepancyRecord(
            tenant_id="tenant-1",
            title="Valid title",
            severity="extreme",  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError):
        DiscrepancyRecord(
            tenant_id="tenant-1",
            title="   ",
            severity="high",
        )

    valid = DiscrepancyRecord(
        tenant_id="tenant-1",
        title="Missing autonomy disclosure",
        severity="high",
    )
    assert valid.tenant_id == "tenant-1"
    assert valid.severity == "high"

    evidence = EvidenceItem(
        tenant_id="tenant-1",
        discrepancy_id=valid.id,
        source="feed-snapshot",
        content="payload",
    )
    audit = AuditLedgerEntry(
        tenant_id="tenant-1",
        entity_type="discrepancy",
        entity_id=valid.id,
        action="created",
        provenance_hash="abc123",
    )
    err = APIError(detail="Invalid input", code="validation_error", status_code=422)
    assert evidence.discrepancy_id == valid.id
    assert audit.entity_id == valid.id
    assert err.status_code == 422


def test_sha256_provenance_is_deterministic() -> None:
    """compute_sha256 produces identical hashes regardless of dict key order."""
    payload_a = {"tenant_id": "t1", "title": "Check", "nested": {"b": 2, "a": 1}}
    payload_b = {"nested": {"a": 1, "b": 2}, "title": "Check", "tenant_id": "t1"}

    hash_a = compute_sha256(payload_a)
    hash_b = compute_sha256(payload_b)

    assert len(hash_a) == 64
    assert hash_a == hash_b


def test_sqlite_wal_mode_enabled(tmp_path: Path) -> None:
    """init_db and get_conn enable SQLite WAL mode and foreign_keys=ON."""
    db_file = tmp_path / "test_wal.db"
    init_db(db_file)

    conn = get_conn(db_file)
    try:
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        foreign_keys = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert str(journal_mode).lower() == "wal"
        assert foreign_keys == 1
    finally:
        conn.close()


def test_sqlite_busy_retries_up_to_three_times(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """get_conn retries SQLite BUSY/locked errors up to 3 times."""
    attempts = {"count": 0}
    real_connect = sqlite3.connect

    def flaky_connect(*args, **kwargs):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise sqlite3.OperationalError("database is locked")
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", flaky_connect)
    conn = get_conn(tmp_path / "retry.db")
    try:
        assert attempts["count"] == 3
    finally:
        conn.close()
