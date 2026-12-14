"""PR 4.2 — Concurrent load burst, chaos failover & end-to-end verification suite.

Covers:
1. 40-request concurrent load burst across multiple tenants with zero errors and intact audit chains.
2. Backup/restore chaos failover verifying data recovery, SHA-256 integrity, and audit continuity.
3. Full E2E signal -> discrepancy -> triage -> audit & embeddable UI flow.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pytest
from app.store import TenantStore
from fastapi.testclient import TestClient

from app.main import create_app


def test_concurrent_load_burst_40_requests(tmp_path: Path) -> None:
    """Execute 40 concurrent requests across 4 tenants and verify zero errors & audit integrity."""
    db_path = tmp_path / "burst.db"
    store = TenantStore(db_path)
    app = create_app(store=store)
    client = TestClient(app)
    tenants = ["tenant-alpha", "tenant-beta", "tenant-gamma", "tenant-delta"]

    def _run_request(idx: int) -> tuple[int, str, int]:
        tenant = tenants[idx % len(tenants)]
        op = (idx // len(tenants)) % 4
        if op == 0:
            resp = client.post(
                "/api/v1/signals/ingest",
                json={
                    "tenant_id": tenant,
                    "connector": "edc",
                    "use_synthetic_fallback": True,
                    "trial_id": f"TRIAL-BURST-{idx:03d}",
                },
            )
            return idx, "ingest", resp.status_code
        if op == 1:
            resp = client.post(
                "/api/v1/discrepancies/analyze",
                json={"tenant_id": tenant, "auto_triage": True, "persist": True},
            )
            return idx, "analyze", resp.status_code
        if op == 2:
            resp = client.get("/api/v1/discrepancies", params={"tenant_id": tenant})
            return idx, "list_discrepancies", resp.status_code
        resp = client.get("/health")
        return idx, "health", resp.status_code

    total_requests = 40
    results: list[tuple[int, str, int]] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(_run_request, i) for i in range(total_requests)]
        for fut in as_completed(futures):
            results.append(fut.result())

    assert len(results) == total_requests
    failures = [(i, op, code) for i, op, code in results if code != 200]
    assert failures == [], f"Unexpected non-200 responses during 40-request burst: {failures}"

    for tenant in tenants:
        signals_resp = client.get("/api/v1/signals", params={"tenant_id": tenant})
        assert signals_resp.status_code == 200
        assert signals_resp.json()["count"] >= 1
        ok, errors = store.verify_audit_chain(tenant)
        assert ok, f"Audit chain broken for {tenant}: {errors}"

    store.close()


def test_chaos_backup_restore_failover(tmp_path: Path) -> None:
    """Verify backup/restore failover preserves signals, discrepancies, triage state, and hashes."""
    primary_db = tmp_path / "primary.db"
    backup_db = tmp_path / "backups" / "snapshot.db"
    failover_db = tmp_path / "failover.db"

    primary_store = TenantStore(primary_db)
    primary_client = TestClient(create_app(store=primary_store))
    tenant_id = "tenant-chaos-01"

    # Populate primary instance with protocol deviation records
    ingest_resp = primary_client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": tenant_id,
            "connector": "edc",
            "use_synthetic_fallback": False,
            "trial_id": "TRIAL-CHAOS-101",
            "records": [
                {
                    "trial_id": "TRIAL-CHAOS-101",
                    "site_id": "site-chaos-01",
                    "protocol_version": "v2.1",
                    "informed_consent_signed": False,
                    "visit_window_days_overdue": 12,
                    "workflow_status": "blocked",
                    "hours_pending": 96,
                }
            ],
        },
    )
    assert ingest_resp.status_code == 200
    expected_signal_ids = [s["id"] for s in ingest_resp.json()["signals"]]
    assert len(expected_signal_ids) >= 1

    analyze_resp = primary_client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": tenant_id, "auto_triage": False, "persist": True},
    )
    assert analyze_resp.status_code == 200
    discrepancies = analyze_resp.json()["discrepancies"]
    assert len(discrepancies) >= 1
    target_disc_id = discrepancies[0]["id"]

    triage_resp = primary_client.post(
        f"/api/v1/discrepancies/{target_disc_id}/triage",
        json={
            "tenant_id": tenant_id,
            "action_type": "escalate_capa",
            "status": "triaged",
            "actor": "chaos-drill-operator",
            "rationale": "Pre-failover regulatory triage",
        },
    )
    assert triage_resp.status_code == 200

    # Take consistent backup snapshot
    snapshot_path = primary_store.backup_to(backup_db)
    assert snapshot_path.is_file()

    # Simulate catastrophic loss on primary by deleting all records
    for sig_id in expected_signal_ids:
        primary_store.delete_record(tenant_id, "signals", sig_id, actor="chaos-fault")
    primary_store.delete_record(tenant_id, "discrepancies", target_disc_id, actor="chaos-fault")
    assert primary_store.list_signals(tenant_id) == []
    primary_store.close()

    # Failover: restore snapshot into a brand-new standby store & FastAPI app
    failover_store = TenantStore(failover_db)
    failover_store.restore_from(snapshot_path)
    failover_client = TestClient(create_app(store=failover_store))

    restored_signals = failover_client.get("/api/v1/signals", params={"tenant_id": tenant_id})
    assert restored_signals.status_code == 200
    restored_sig_ids = [s["id"] for s in restored_signals.json()["signals"]]
    assert sorted(restored_sig_ids) == sorted(expected_signal_ids)

    restored_discs = failover_client.get(
        "/api/v1/discrepancies",
        params={"tenant_id": tenant_id, "status": "triaged"},
    )
    assert restored_discs.status_code == 200
    triaged_ids = [d["id"] for d in restored_discs.json()["items"]]
    assert target_disc_id in triaged_ids

    for sig_id in expected_signal_ids:
        assert failover_store.verify_record_integrity(tenant_id, "signals", sig_id)
    assert failover_store.verify_record_integrity(tenant_id, "discrepancies", target_disc_id)

    ok, errors = failover_store.verify_audit_chain(tenant_id)
    assert ok, f"Failover audit chain verification failed: {errors}"

    with pytest.raises(FileNotFoundError):
        failover_store.restore_from(tmp_path / "does-not-exist.db")

    failover_store.close()


def test_full_e2e_signal_discrepancy_triage_flow(tmp_path: Path) -> None:
    """Verify full E2E workflow: ops -> ingest -> analyze -> triage -> UI -> tenant isolation."""
    store = TenantStore(tmp_path / "e2e.db")
    client = TestClient(create_app(store=store))
    tenant_id = "tenant-e2e-clinical"
    other_tenant = "tenant-e2e-isolated"

    # 1. Ops & capability endpoints
    assert client.get("/health").status_code == 200
    assert client.get("/ready").json()["ready"] is True
    assert client.get("/version").status_code == 200
    assert client.get("/api/v1/capabilities/wired").json()["count"] >= 1
    assert client.get("/api/v1/connectors").json()["count"] >= 1

    # 2. Signal ingestion (clinical trial deviation records)
    ingest_resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": tenant_id,
            "connector": "edc",
            "use_synthetic_fallback": False,
            "trial_id": "NCT-E2E-2026",
            "records": [
                {
                    "trial_id": "NCT-E2E-2026",
                    "site_id": "site-e2e-07",
                    "protocol_version": "v3.0",
                    "informed_consent_signed": False,
                    "visit_window_days_overdue": 9,
                    "workflow_status": "blocked",
                    "hours_pending": 72,
                }
            ],
        },
    )
    assert ingest_resp.status_code == 200
    ingest_body = ingest_resp.json()
    assert ingest_body["ingested_count"] >= 1
    assert all(sig["content_hash"] for sig in ingest_body["signals"])

    # 3. Discrepancy analysis
    analyze_resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": tenant_id, "auto_triage": False, "persist": True},
    )
    assert analyze_resp.status_code == 200
    analyze_body = analyze_resp.json()
    assert analyze_body["signals_analyzed"] >= 1
    assert analyze_body["discrepancies_detected"] >= 1

    disc_id = analyze_body["discrepancies"][0]["id"]

    # 4. Operator triage resolution
    triage_resp = client.post(
        f"/api/v1/discrepancies/{disc_id}/triage",
        json={
            "tenant_id": tenant_id,
            "action_type": "regulatory_recovery_plan",
            "status": "resolved",
            "actor": "clinical-qa-lead",
            "rationale": "Protocol deviation documented and CAPA verified.",
        },
    )
    assert triage_resp.status_code == 200
    triage_body = triage_resp.json()
    assert triage_body["discrepancy"]["status"] == "resolved"
    assert triage_body["triage_action"]["status"] == "executed"

    # 5. Verify filtered listing reflects resolved status
    resolved_resp = client.get(
        "/api/v1/discrepancies",
        params={"tenant_id": tenant_id, "status": "resolved"},
    )
    assert resolved_resp.status_code == 200
    assert any(d["id"] == disc_id for d in resolved_resp.json()["items"])

    # 6. Verify tenant isolation
    assert client.get("/api/v1/signals", params={"tenant_id": other_tenant}).json()["count"] == 0
    assert (
        client.get("/api/v1/discrepancies", params={"tenant_id": other_tenant}).json()["count"] == 0
    )

    # 7. Verify embeddable UI routes & headers
    for route in ("/", "/ui"):
        ui_resp = client.get(route)
        assert ui_resp.status_code == 200
        assert "text/html" in ui_resp.headers.get("content-type", "")
        assert ui_resp.headers.get("access-control-allow-private-network") == "true"
        assert "frame-ancestors" in ui_resp.headers.get("content-security-policy", "")

    # 8. Verify immutable audit chain
    ok, errors = store.verify_audit_chain(tenant_id)
    assert ok, f"E2E audit chain invalid: {errors}"
    store.close()
