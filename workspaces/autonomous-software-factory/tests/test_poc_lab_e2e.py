"""PR 4.2 — Concurrent load burst, chaos failover & end-to-end verification suite."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pytest
from app.config import WIRED_L3_CAPABILITIES, Settings
from app.store import PersistentStore
from fastapi.testclient import TestClient

from app.main import create_app


def _make_client(db_path: str | Path = ":memory:") -> tuple[TestClient, PersistentStore]:
    store = PersistentStore(db_path)
    app = create_app(settings=Settings(db_path=str(db_path)), store=store)
    return TestClient(app), store


def test_concurrent_load_burst_40_requests() -> None:
    """Fire 40 concurrent requests across ingest, analyze, list, health, and UI routes."""
    client, store = _make_client(":memory:")
    tenants = ["tenant-alpha", "tenant-beta", "tenant-gamma", "tenant-delta"]

    def _run_request(index: int) -> tuple[int, str, int]:
        tenant = tenants[index % len(tenants)]
        if index < 20:
            resp = client.post(
                "/api/v1/signals/ingest",
                json={
                    "tenant_id": tenant,
                    "source": "webhook",
                    "records": [
                        {
                            "event_type": "pipeline_stage",
                            "status": "failed" if index % 2 == 0 else "ok",
                            "queue_depth": 110 if index % 2 == 0 else 5,
                            "error_rate": 0.42 if index % 2 == 0 else 0.01,
                            "burst_index": index,
                        }
                    ],
                    "actor": f"load-worker-{index}",
                },
            )
            return index, "ingest", resp.status_code
        if index < 32:
            resp = client.post(
                "/api/v1/discrepancies/analyze",
                json={
                    "tenant_id": tenant,
                    "auto_triage": True,
                    "actor": f"analyzer-{index}",
                },
            )
            return index, "analyze", resp.status_code
        if index < 36:
            resp = client.get("/api/v1/discrepancies", params={"tenant_id": tenant})
            return index, "list_discrepancies", resp.status_code
        if index < 38:
            resp = client.get("/health")
            return index, "health", resp.status_code
        resp = client.get("/ui")
        return index, "ui", resp.status_code

    results: list[tuple[int, str, int]] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(_run_request, i) for i in range(40)]
        for fut in as_completed(futures):
            results.append(fut.result())

    assert len(results) == 40
    failures = [r for r in results if r[2] != 200]
    assert failures == [], f"Unexpected non-200 responses during burst: {failures}"

    # Verify each tenant received exactly 5 ingested signals and has a valid hash-chained ledger.
    for tenant in tenants:
        signals = store.list_records(tenant, "signal", limit=100)
        assert len(signals) == 5
        for sig in signals:
            assert store.verify_record_integrity(tenant, "signal", sig["id"])
        valid, errors = store.verify_ledger(tenant)
        assert valid, f"Ledger verification failed for {tenant}: {errors}"

    store.close()


def test_backup_restore_chaos_failover(tmp_path: Path) -> None:
    """Simulate primary database failure and verify full state + ledger recovery from backup."""
    primary_db = tmp_path / "primary.db"
    backup_db = tmp_path / "snapshots" / "backup.db"
    standby_db = tmp_path / "standby.db"

    primary_client, primary_store = _make_client(primary_db)

    # Populate primary with signals, discrepancies, and triage actions.
    ingest_resp = primary_client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "tenant-failover",
            "source": "github_actions",
            "records": [
                {
                    "workflow": "release-pipeline",
                    "status": "failed",
                    "queue_depth": 140,
                    "schema_mismatch": True,
                    "error_rate": 0.55,
                }
            ],
            "actor": "ci-bot",
        },
    )
    assert ingest_resp.status_code == 200

    analyze_resp = primary_client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": "tenant-failover", "auto_triage": True, "actor": "engine"},
    )
    assert analyze_resp.status_code == 200
    analyzed = analyze_resp.json()
    assert analyzed["discrepancies_detected"] >= 1

    # Take consistent SQLite snapshot before chaos event.
    snapshot_path = primary_store.backup_to(backup_db)
    assert snapshot_path.is_file()

    expected_signals = primary_store.list_records("tenant-failover", "signal", limit=100)
    expected_discrepancies = primary_store.list_records("tenant-failover", "discrepancy", limit=100)
    expected_audit = primary_store.list_audit("tenant-failover", limit=100)

    # Chaos event: close and corrupt/destroy primary DB file.
    primary_store.close()
    primary_db.write_bytes(b"CORRUPTED_PRIMARY_STORAGE")

    # Failover to standby store and restore from snapshot.
    standby_client, standby_store = _make_client(standby_db)
    assert standby_store.list_records("tenant-failover", "signal") == []

    standby_store.restore_from(snapshot_path)

    restored_signals = standby_store.list_records("tenant-failover", "signal", limit=100)
    restored_discrepancies = standby_store.list_records("tenant-failover", "discrepancy", limit=100)
    restored_audit = standby_store.list_audit("tenant-failover", limit=100)

    assert len(restored_signals) == len(expected_signals)
    assert len(restored_discrepancies) == len(expected_discrepancies)
    assert len(restored_audit) == len(expected_audit)

    for rec in restored_signals:
        assert standby_store.verify_record_integrity("tenant-failover", "signal", rec["id"])
    for rec in restored_discrepancies:
        assert standby_store.verify_record_integrity("tenant-failover", "discrepancy", rec["id"])

    valid, errors = standby_store.verify_ledger("tenant-failover")
    assert valid, f"Restored ledger verification failed: {errors}"

    # Verify standby API continues serving and mutating restored state cleanly.
    disc_id = restored_discrepancies[0]["id"]
    triage_resp = standby_client.post(
        f"/api/v1/discrepancies/{disc_id}/triage",
        json={
            "tenant_id": "tenant-failover",
            "action_type": "failover_verified_remediation",
            "actor": "sre-oncall",
            "notes": "Resolved post-failover",
            "resolve": True,
        },
    )
    assert triage_resp.status_code == 200
    assert triage_resp.json()["discrepancy"]["status"] == "resolved"

    valid_after, errors_after = standby_store.verify_ledger("tenant-failover")
    assert valid_after, f"Post-failover ledger verification failed: {errors_after}"

    with pytest.raises(FileNotFoundError):
        standby_store.restore_from(tmp_path / "does-not-exist.db")

    standby_store.close()


def test_full_signal_to_discrepancy_to_triage_e2e_flow() -> None:
    """Verify full E2E lifecycle: health/UI -> ingest -> analyze -> filter -> triage -> audit."""
    client, store = _make_client(":memory:")
    tenant = "tenant-e2e"

    # 1. Health, readiness, version, wired L3 capabilities, and embeddable UI.
    assert client.get("/health").status_code == 200
    assert client.get("/ready").json()["ready"] is True
    assert client.get("/version").status_code == 200

    caps_resp = client.get("/api/v1/capabilities/wired")
    assert caps_resp.status_code == 200
    wired_names = {c["name"] for c in caps_resp.json()["capabilities"]}
    assert set(WIRED_L3_CAPABILITIES).issubset(wired_names)

    ui_resp = client.get("/")
    assert ui_resp.status_code == 200
    assert "text/html" in ui_resp.headers["content-type"]
    assert "frame-ancestors" in ui_resp.headers.get("content-security-policy", "")
    assert ui_resp.headers.get("access-control-allow-private-network") == "true"

    # 2. Ingest both live records and deterministic synthetic fallback signals.
    live_ingest = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": tenant,
            "source": "webhook",
            "records": [
                {
                    "event_type": "worker_latency",
                    "status": "failed",
                    "queue_depth": 95,
                    "latency_ms": 4800,
                    "drift_score": 0.72,
                    "error_rate": 0.38,
                }
            ],
            "actor": "e2e-harness",
        },
    )
    assert live_ingest.status_code == 200
    assert live_ingest.json()["ingested"] == 1
    assert live_ingest.json()["used_synthetic_fallback"] is False

    synth_ingest = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": tenant,
            "source": "github_actions",
            "records": [],
            "use_synthetic_fallback": True,
            "actor": "e2e-harness",
        },
    )
    assert synth_ingest.status_code == 200
    assert synth_ingest.json()["used_synthetic_fallback"] is True
    assert synth_ingest.json()["ingested"] >= 1

    listed_signals = client.get("/api/v1/signals", params={"tenant_id": tenant})
    assert listed_signals.status_code == 200
    assert listed_signals.json()["count"] >= 2

    # 3. Analyze persisted signals into discrepancies + auto-triage actions.
    analyze_resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": tenant, "auto_triage": True, "actor": "e2e-engine"},
    )
    assert analyze_resp.status_code == 200
    analyze_data: dict[str, Any] = analyze_resp.json()
    assert analyze_data["discrepancies_detected"] >= 1

    # 4. List discrepancies and verify tenant isolation.
    disc_list_resp = client.get("/api/v1/discrepancies", params={"tenant_id": tenant})
    assert disc_list_resp.status_code == 200
    discrepancies = disc_list_resp.json()["discrepancies"]
    assert len(discrepancies) == analyze_data["discrepancies_detected"]

    other_tenant_list = client.get("/api/v1/discrepancies", params={"tenant_id": "tenant-other"})
    assert other_tenant_list.status_code == 200
    assert other_tenant_list.json()["count"] == 0

    # 5. Execute manual triage & resolution on the first discrepancy.
    target_id = discrepancies[0]["id"]
    triage_resp = client.post(
        f"/api/v1/discrepancies/{target_id}/triage",
        json={
            "tenant_id": tenant,
            "action_type": "rollback_and_resync",
            "actor": "e2e-operator",
            "notes": "Verified root cause and applied remediation",
            "resolve": True,
        },
    )
    assert triage_resp.status_code == 200
    assert triage_resp.json()["discrepancy"]["status"] == "resolved"

    # Cross-tenant triage must fail with 404.
    cross_tenant_triage = client.post(
        f"/api/v1/discrepancies/{target_id}/triage",
        json={
            "tenant_id": "tenant-other",
            "action_type": "unauthorized_attempt",
            "actor": "intruder",
            "resolve": True,
        },
    )
    assert cross_tenant_triage.status_code == 404

    resolved_list = client.get(
        "/api/v1/discrepancies",
        params={"tenant_id": tenant, "status": "resolved"},
    )
    assert resolved_list.status_code == 200
    assert any(d["id"] == target_id for d in resolved_list.json()["discrepancies"])

    # 6. Verify tamper-evident hash chain across the entire E2E audit trail.
    valid, errors = store.verify_ledger(tenant)
    assert valid, f"E2E ledger verification failed: {errors}"
    assert len(store.list_audit(tenant, limit=200)) >= 4

    store.close()
