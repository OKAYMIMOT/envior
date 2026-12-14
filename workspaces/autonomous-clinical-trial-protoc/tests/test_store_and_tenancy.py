"""Unit tests for PR 1.2 — Persistent store, tenant isolation & immutable evidence ledger."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from app.store import GENESIS_HASH, TenantStore, compute_content_hash


def test_tenant_isolation_crud(tmp_path: Path) -> None:
    db_file = tmp_path / "clinical_trial.db"
    store = TenantStore(db_file)
    try:
        sig_a = store.save_signal(
            "sponsor-alpha",
            {"id": "sig-1", "site_id": "site-101", "visit_window_drift_days": 5},
            actor="edc-ingestor",
        )
        sig_b = store.save_signal(
            "sponsor-beta",
            {"id": "sig-1", "site_id": "site-202", "visit_window_drift_days": 1},
            actor="edc-ingestor",
        )

        # Same record_id in different tenants remain completely isolated
        assert sig_a["payload"]["site_id"] == "site-101"
        assert sig_b["payload"]["site_id"] == "site-202"
        assert sig_a["content_hash"] != sig_b["content_hash"]

        # Cross-tenant reads return None / only own records
        assert store.get_signal("sponsor-alpha", "sig-1")["payload"]["site_id"] == "site-101"
        assert store.get_signal("sponsor-beta", "sig-1")["payload"]["site_id"] == "site-202"
        assert store.get_signal("sponsor-gamma", "sig-1") is None
        assert len(store.list_signals("sponsor-alpha")) == 1
        assert len(store.list_signals("sponsor-beta")) == 1
        assert len(store.list_signals("sponsor-gamma")) == 0

        # Cross-tenant update/delete cannot affect another tenant
        assert (
            store.update_record(
                "sponsor-gamma", "signals", "sig-1", {"visit_window_drift_days": 99}
            )
            is None
        )
        assert store.delete_record("sponsor-gamma", "signals", "sig-1") is False

        # Own-tenant update and delete succeed
        updated = store.update_record(
            "sponsor-alpha", "signals", "sig-1", {"visit_window_drift_days": 8}
        )
        assert updated is not None
        assert updated["payload"]["visit_window_drift_days"] == 8
        assert updated["content_hash"] != sig_a["content_hash"]
        assert store.get_signal("sponsor-beta", "sig-1")["payload"]["visit_window_drift_days"] == 1

        assert store.delete_record("sponsor-alpha", "signals", "sig-1") is True
        assert store.get_signal("sponsor-alpha", "sig-1") is None
        assert store.get_signal("sponsor-beta", "sig-1") is not None
    finally:
        store.close()


def test_persistence_across_reopen(tmp_path: Path) -> None:
    db_file = tmp_path / "persisted.db"
    store1 = TenantStore(db_file)
    rec = store1.save_discrepancy(
        "sponsor-1",
        {
            "id": "disc-100",
            "severity": "high",
            "summary": "Informed consent signed after screening lab draw",
        },
    )
    store1.close()

    store2 = TenantStore(db_file)
    try:
        loaded = store2.get_discrepancy("sponsor-1", "disc-100")
        assert loaded is not None
        assert loaded["content_hash"] == rec["content_hash"]
        assert store2.verify_record_integrity("sponsor-1", "discrepancies", "disc-100") is True
        ok, errors = store2.verify_audit_chain("sponsor-1")
        assert ok is True
        assert errors == []
    finally:
        store2.close()


def test_sha256_content_hashing_and_tamper_detection(tmp_path: Path) -> None:
    db_file = tmp_path / "tamper.db"
    store = TenantStore(db_file)
    try:
        payload = {
            "id": "act-1",
            "action": "file_irb_deviation_report",
            "protocol_id": "PROTO-ONC-402",
        }
        rec = store.save_triage_action("sponsor-sec", payload)
        expected_hash = compute_content_hash(rec["payload"])
        assert rec["content_hash"] == expected_hash
        assert len(expected_hash) == 64
        assert store.verify_record_integrity("sponsor-sec", "triage_actions", "act-1") is True

        # Simulate out-of-band DB tampering on payload_json without updating content_hash
        store._conn.execute(
            "UPDATE records SET payload_json = ? WHERE tenant_id = ? AND record_id = ?",
            (
                '{"action":"file_irb_deviation_report","id":"act-1","protocol_id":"TAMPERED","tenant_id":"sponsor-sec"}',
                "sponsor-sec",
                "act-1",
            ),
        )
        store._conn.commit()
        assert store.verify_record_integrity("sponsor-sec", "triage_actions", "act-1") is False
    finally:
        store.close()


def test_append_only_audit_ledger_and_hash_chain() -> None:
    store = TenantStore(":memory:")
    try:
        e1 = store.append_audit(
            "sponsor-a", "cra-alice", "signal.ingest", "signals", "s-1", {"source": "edc"}
        )
        e2 = store.append_audit(
            "sponsor-a",
            "qa-bob",
            "discrepancy.flag",
            "discrepancies",
            "d-1",
            {"severity_score": 0.94},
        )
        e_other = store.append_audit(
            "sponsor-b", "cra-carol", "signal.ingest", "signals", "s-9", {"source": "ctms"}
        )

        assert e1["prev_hash"] == GENESIS_HASH
        assert e2["prev_hash"] == e1["entry_hash"]
        assert e_other["prev_hash"] == GENESIS_HASH

        # Tenant isolation on audit ledger
        assert len(store.list_audit_records("sponsor-a")) == 2
        assert len(store.list_audit_records("sponsor-b")) == 1

        ok_a, errs_a = store.verify_audit_chain("sponsor-a")
        ok_b, errs_b = store.verify_audit_chain("sponsor-b")
        assert ok_a is True and errs_a == []
        assert ok_b is True and errs_b == []

        # SQLite triggers must block UPDATE and DELETE on audit_ledger
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._conn.execute(
                "UPDATE audit_ledger SET action = 'tampered' WHERE audit_id = ?",
                (e1["audit_id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._conn.execute(
                "DELETE FROM audit_ledger WHERE audit_id = ?",
                (e1["audit_id"],),
            )
    finally:
        store.close()


def test_validation_rejects_empty_tenant_and_invalid_collection() -> None:
    store = TenantStore(":memory:")
    try:
        with pytest.raises(ValueError, match="tenant_id"):
            store.save_signal("", {"id": "s-1"})
        with pytest.raises(ValueError, match="tenant_id"):
            store.save_signal("   ", {"id": "s-1"})
        with pytest.raises(ValueError, match="Unsupported collection"):
            store.put_record("sponsor-1", "unknown_table", {"id": "x"})
    finally:
        store.close()


def test_backup_and_restore_preserves_integrity(tmp_path: Path) -> None:
    store = TenantStore(tmp_path / "live.db")
    try:
        store.save_signal("sponsor-1", {"id": "s-1", "deviation": "missed_dose"})
        backup_path = store.backup_to(tmp_path / "backups" / "snapshot.db")
        assert backup_path.exists()
    finally:
        store.close()

    restored = TenantStore(tmp_path / "restored.db")
    try:
        restored.restore_from(tmp_path / "backups" / "snapshot.db")
        assert restored.get_signal("sponsor-1", "s-1") is not None
        assert restored.verify_record_integrity("sponsor-1", "signals", "s-1") is True
        ok, errors = restored.verify_audit_chain("sponsor-1")
        assert ok is True and errors == []
    finally:
        restored.close()
