"""POC Lab E2E verification suite for PR 4.2.

Covers:
- 40-request concurrent load burst across multiple tenants
- Backup/restore chaos failover with SHA-256 & audit-chain verification
- Full signal -> discrepancy -> triage end-to-end workflow
"""

from __future__ import annotations

import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from app.store import TenantStore
from fastapi.testclient import TestClient

from app.main import create_app


def test_concurrent_40_request_load_burst(tmp_path: Path) -> None:
    """Execute a 40-request concurrent burst and verify zero errors & strict tenancy."""
    db_path = tmp_path / "burst.db"
    store = TenantStore(db_path=db_path)
    app = create_app(store=store)
    tenants = ["tenant-alpha", "tenant-beta", "tenant-gamma", "tenant-delta"]

    def _run_request(idx: int) -> tuple[int, str, int]:
        tenant_id = tenants[idx % len(tenants)]
        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/signals/ingest",
                json={
                    "tenant_id": tenant_id,
                    "source": "logistics",
                    "actor": f"burst-worker-{idx}",
                    "records": [
                        {
                            "vendor_id": f"vendor-{idx % 5}",
                            "tier": (idx % 3) + 1,
                            "signal_type": "shipment_delay",
                            "delay_hours": 12 + (idx % 36),
                            "status": "customs_hold" if idx % 2 == 0 else "in_transit",
                            "burst_index": idx,
                        }
                    ],
                },
            )
            return idx, tenant_id, resp.status_code

    results: list[tuple[int, str, int]] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(_run_request, i) for i in range(40)]
        for fut in as_completed(futures):
            results.append(fut.result())

    assert len(results) == 40
    assert all(status == 201 for _, _, status in results)

    # Verify exact per-tenant counts, isolation, and audit-chain integrity
    with TestClient(app) as client:
        for tenant_id in tenants:
            list_resp = client.get(
                "/api/v1/signals", params={"tenant_id": tenant_id, "limit": 100}
            )
            assert list_resp.status_code == 200
            body = list_resp.json()
            assert body["count"] == 10
            assert all(sig["tenant_id"] == tenant_id for sig in body["signals"])

            chain_ok, errors = store.verify_audit_chain(tenant_id)
            assert chain_ok is True, f"Audit chain broken for {tenant_id}: {errors}"

    store.close()


def test_backup_restore_chaos_failover(tmp_path: Path) -> None:
    """Verify consistent backup, primary DB loss/corruption, and clean failover restore."""
    primary_db = tmp_path / "primary.db"
    backup_db = tmp_path / "backup.db"
    failover_db = tmp_path / "failover.db"

    primary_store = TenantStore(db_path=primary_db)
    primary_app = create_app(store=primary_store)

    with TestClient(primary_app) as client:
        # 1. Ingest a disruptive signal
        ingest_resp = client.post(
            "/api/v1/signals/ingest",
            json={
                "tenant_id": "tenant-chaos",
                "source": "logistics",
                "actor": "chaos-ingest",
                "records": [
                    {
                        "vendor_id": "vendor-tier2-foundry",
                        "tier": 2,
                        "signal_type": "logistics_customs_hold",
                        "eta_slip_hours": 72,
                        "status": "customs_hold",
                    }
                ],
            },
        )
        assert ingest_resp.status_code == 201
        signal_id = ingest_resp.json()["signals"][0]["id"]

        # 2. Analyze and detect discrepancy
        analyze_resp = client.post(
            "/api/v1/discrepancies/analyze",
            json={"tenant_id": "tenant-chaos", "auto_triage": False},
        )
        assert analyze_resp.status_code == 200
        discrepancies = analyze_resp.json()["discrepancies"]
        assert len(discrepancies) == 1
        disc_id = discrepancies[0]["id"]

        # 3. Take a consistent SQLite backup before chaos event
        primary_store.backup_to(backup_db)
        assert backup_db.exists()

    # 4. Simulate catastrophic primary DB loss & corruption
    primary_store.close()
    primary_db.write_bytes(b"CORRUPTED_PRIMARY_DATABASE_BYTES")
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{primary_db}{suffix}")
        if sidecar.exists():
            sidecar.unlink()

    # 5. Restore backup onto failover node and boot a fresh app instance
    shutil.copy2(backup_db, failover_db)
    failover_store = TenantStore(db_path=failover_db)
    failover_app = create_app(store=failover_store)

    try:
        # Verify record integrity and audit hash chain on restored store
        assert failover_store.verify_record_integrity("tenant-chaos", "signals", signal_id)
        assert failover_store.verify_record_integrity("tenant-chaos", "discrepancies", disc_id)
        chain_ok, errors = failover_store.verify_audit_chain("tenant-chaos")
        assert chain_ok is True, f"Restored audit chain invalid: {errors}"

        with TestClient(failover_app) as failover_client:
            # Verify previously ingested signal and discrepancy are readable
            sig_resp = failover_client.get(
                "/api/v1/signals", params={"tenant_id": "tenant-chaos"}
            )
            assert sig_resp.status_code == 200
            assert sig_resp.json()["count"] == 1

            disc_resp = failover_client.get(
                "/api/v1/discrepancies", params={"tenant_id": "tenant-chaos"}
            )
            assert disc_resp.status_code == 200
            assert disc_resp.json()["count"] == 1
            assert disc_resp.json()["discrepancies"][0]["id"] == disc_id

            # Verify failover node accepts new triage mutations cleanly
            triage_resp = failover_client.post(
                f"/api/v1/discrepancies/{disc_id}/triage",
                json={
                    "tenant_id": "tenant-chaos",
                    "action_type": "activate_backup_vendor",
                    "actor": "failover-operator",
                    "rationale": "Failover node activating secondary tier-2 supplier.",
                    "parameters": {"backup_vendor_id": "vendor-tier2-backup"},
                },
            )
            assert triage_resp.status_code == 200
            assert triage_resp.json()["action_type"] == "activate_backup_vendor"

        chain_ok_after, errors_after = failover_store.verify_audit_chain("tenant-chaos")
        assert chain_ok_after is True, f"Post-failover audit chain invalid: {errors_after}"
    finally:
        failover_store.close()


def test_full_signal_discrepancy_triage_e2e_flow(tmp_path: Path) -> None:
    """Verify full E2E flow: readiness -> ingest -> analyze -> filter -> triage -> isolation."""
    store = TenantStore(db_path=tmp_path / "e2e.db")
    app = create_app(store=store)

    try:
        with TestClient(app) as client:
            # 1. System readiness & UI embeddability
            assert client.get("/health").status_code == 200
            assert client.get("/ready").json()["status"] == "ready"
            assert client.get("/api/v1/capabilities/wired").json()["count"] > 0
            assert client.get("/api/v1/connectors").json()["count"] >= 3
            ui_resp = client.get("/")
            assert ui_resp.status_code == 200
            assert "frame-ancestors" in ui_resp.headers.get("content-security-policy", "")

            # 2. Ingest multi-tier supply chain disruption signals
            erp_resp = client.post(
                "/api/v1/signals/ingest",
                json={
                    "tenant_id": "tenant-e2e",
                    "source": "logistics",
                    "records": [
                        {
                            "vendor_id": "vendor-erp-01",
                            "tier": 2,
                            "signal_type": "logistics_port_congestion",
                            "eta_slip_hours": 72,
                            "status": "port_congestion",
                        }
                    ],
                },
            )
            assert erp_resp.status_code == 201

            logistics_resp = client.post(
                "/api/v1/signals/ingest",
                json={
                    "tenant_id": "tenant-e2e",
                    "source": "logistics",
                    "records": [
                        {
                            "vendor_id": "vendor-port-02",
                            "tier": 1,
                            "signal_type": "logistics_customs_hold",
                            "eta_slip_hours": 48,
                            "status": "customs_hold",
                        }
                    ],
                },
            )
            assert logistics_resp.status_code == 201

            # 3. Analyze stored signals
            analyze_resp = client.post(
                "/api/v1/discrepancies/analyze",
                json={"tenant_id": "tenant-e2e", "auto_triage": False},
            )
            assert analyze_resp.status_code == 200
            analyze_body = analyze_resp.json()
            assert analyze_body["signals_analyzed"] == 2
            assert analyze_body["discrepancies_detected"] == 2
            assert all(d["severity"] in {"high", "critical"} for d in analyze_body["discrepancies"])

            # 4. Filter discrepancies and execute manual triage on each
            list_resp = client.get(
                "/api/v1/discrepancies",
                params={"tenant_id": "tenant-e2e", "status": "open"},
            )
            assert list_resp.status_code == 200
            open_discs = list_resp.json()["discrepancies"]
            assert len(open_discs) == 2

            for disc in open_discs:
                triage_resp = client.post(
                    f"/api/v1/discrepancies/{disc['id']}/triage",
                    json={
                        "tenant_id": "tenant-e2e",
                        "action_type": disc["recommended_action"],
                        "actor": "e2e-operator",
                        "rationale": f"Executing {disc['recommended_action']} for {disc['vendor_id']}",
                    },
                )
                assert triage_resp.status_code == 200
                assert triage_resp.json()["discrepancy_id"] == disc["id"]

            # 5. Confirm all discrepancies transitioned to triaged
            triaged_resp = client.get(
                "/api/v1/discrepancies",
                params={"tenant_id": "tenant-e2e", "status": "triaged"},
            )
            assert triaged_resp.status_code == 200
            assert triaged_resp.json()["count"] == 2

            # 6. Verify strict cross-tenant isolation
            other_resp = client.get(
                "/api/v1/discrepancies",
                params={"tenant_id": "tenant-other"},
            )
            assert other_resp.status_code == 200
            assert other_resp.json()["count"] == 0

            cross_triage = client.post(
                f"/api/v1/discrepancies/{open_discs[0]['id']}/triage",
                json={
                    "tenant_id": "tenant-other",
                    "action_type": "dismiss",
                    "actor": "intruder",
                    "rationale": "Cross-tenant attempt",
                },
            )
            assert cross_triage.status_code == 404

        chain_ok, errors = store.verify_audit_chain("tenant-e2e")
        assert chain_ok is True, f"E2E audit chain errors: {errors}"
    finally:
        store.close()
