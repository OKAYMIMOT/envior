"""PR 1.2 — Tests for persistent store, tenant isolation & immutable evidence ledger."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from app.store import GENESIS_HASH, PersistentStore, compute_content_hash


def test_content_hash_is_deterministic_across_key_order() -> None:
    h1 = compute_content_hash({"b": 2, "a": 1, "nested": {"z": True, "y": False}})
    h2 = compute_content_hash({"nested": {"y": False, "z": True}, "a": 1, "b": 2})
    assert h1 == h2
    assert len(h1) == 64


def test_tenant_isolation_crud() -> None:
    store = PersistentStore(":memory:")
    try:
        rec_a = store.create_record(
            "tenant-alpha",
            "signal",
            {"source": "ci", "severity": "high"},
            record_id="sig-1",
            actor="ingest-bot",
        )
        rec_b = store.create_record(
            "tenant-beta",
            "signal",
            {"source": "github", "severity": "low"},
            record_id="sig-1",  # Same ID in a different tenant must not collide
            actor="ingest-bot",
        )

        assert rec_a["content_hash"] != rec_b["content_hash"]
        assert store.get_record("tenant-alpha", "signal", "sig-1")["payload"]["source"] == "ci"
        assert store.get_record("tenant-beta", "signal", "sig-1")["payload"]["source"] == "github"

        # Cross-tenant isolation on list, update, delete
        assert len(store.list_records("tenant-alpha", "signal")) == 1
        assert len(store.list_records("tenant-beta", "signal")) == 1
        assert store.get_record("tenant-gamma", "signal", "sig-1") is None
        assert (
            store.update_record("tenant-gamma", "signal", "sig-1", {"severity": "critical"}) is None
        )
        assert store.delete_record("tenant-gamma", "signal", "sig-1") is False

        # Authorized update recomputes content hash
        updated = store.update_record(
            "tenant-alpha",
            "signal",
            "sig-1",
            {"severity": "critical"},
            actor="triage-engine",
        )
        assert updated is not None
        assert updated["content_hash"] != rec_a["content_hash"]
        assert store.verify_record_integrity("tenant-alpha", "signal", "sig-1") is True

        # Authorized delete only affects owning tenant
        assert store.delete_record("tenant-alpha", "signal", "sig-1", actor="admin") is True
        assert store.get_record("tenant-alpha", "signal", "sig-1") is None
        assert store.get_record("tenant-beta", "signal", "sig-1") is not None
    finally:
        store.close()


def test_immutable_evidence_ledger_and_hash_chain() -> None:
    store = PersistentStore(":memory:")
    try:
        store.create_record(
            "tenant-a", "discrepancy", {"kind": "drift", "score": 0.9}, record_id="d-1"
        )
        store.update_record("tenant-a", "discrepancy", "d-1", {"status": "triaged"})
        store.create_record(
            "tenant-b", "discrepancy", {"kind": "drift", "score": 0.4}, record_id="d-2"
        )

        audit_a = store.list_audit("tenant-a")
        audit_b = store.list_audit("tenant-b")
        assert len(audit_a) == 2
        assert len(audit_b) == 1
        assert audit_a[0]["prev_hash"] == GENESIS_HASH
        assert audit_a[1]["prev_hash"] == audit_a[0]["entry_hash"]
        assert audit_b[0]["prev_hash"] == GENESIS_HASH

        ok_a, errs_a = store.verify_ledger("tenant-a")
        ok_b, errs_b = store.verify_ledger("tenant-b")
        assert ok_a is True and errs_a == []
        assert ok_b is True and errs_b == []

        # SQLite triggers must block direct UPDATE and DELETE on audit_ledger
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._conn.execute(
                "UPDATE audit_ledger SET action = 'forged' WHERE tenant_id = 'tenant-a'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._conn.execute("DELETE FROM audit_ledger WHERE tenant_id = 'tenant-a'")
    finally:
        store.close()


def test_tamper_detection_when_triggers_bypassed(tmp_path: Path) -> None:
    db_file = tmp_path / "factory.db"
    store = PersistentStore(db_file)
    try:
        store.create_record("tenant-sec", "triage_action", {"action": "rollback"}, record_id="ta-1")
        store.append_audit("tenant-sec", "verify", "triage_action", "ta-1", actor="auditor")
        ok, errs = store.verify_ledger("tenant-sec")
        assert ok is True and errs == []
    finally:
        store.close()

    # Simulate an offline attacker dropping triggers and tampering with the SQLite file directly
    raw_conn = sqlite3.connect(db_file)
    try:
        raw_conn.execute("DROP TRIGGER trg_audit_ledger_no_update")
        raw_conn.execute(
            "UPDATE audit_ledger SET actor = 'attacker' "
            "WHERE tenant_id = 'tenant-sec' AND action = 'create'"
        )
        raw_conn.commit()
    finally:
        raw_conn.close()

    reopened = PersistentStore(db_file)
    try:
        ok, errs = reopened.verify_ledger("tenant-sec")
        assert ok is False
        assert any("entry_hash mismatch" in e for e in errs)
    finally:
        reopened.close()


def test_validation_rejects_invalid_tenant_and_entity_type() -> None:
    store = PersistentStore(":memory:")
    try:
        with pytest.raises(ValueError, match="tenant_id"):
            store.create_record("   ", "signal", {"x": 1})
        with pytest.raises(ValueError, match="entity_type"):
            store.create_record("tenant-1", "unknown_entity", {"x": 1})
    finally:
        store.close()
