"""PR 4.2 — Concurrent load burst, chaos failover & end-to-end verification suite.

Covers:
1. 40-request concurrent load bursts across multiple tenants with zero data loss
   and intact hash-chained audit ledgers.
2. Backup/restore chaos failover on file-backed SQLite TenantStore.
3. Full end-to-end signal -> discrepancy -> triage workflow plus readiness,
   L3 capability wiring, and embeddable UI headers.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pytest
from app.store import TenantStore
from fastapi.testclient import TestClient

from app.main import create_app

REQUIRED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def _sample_security_records(index: int, repo: str = "org/payments-api") -> list[dict[str, Any]]:
    """Build deterministic CI/CD security vulnerability records for E2E & load tests."""
    return [
        {
            "repo": repo,
            "pipeline": "ci-security-gate",
            "cve": f"CVE-2026-{10000 + index}",
            "severity": "critical" if index % 2 == 0 else "high",
            "package": "openssl",
            "status": "open",
            "compliance_framework": "SOC2",
            "summary": f"Unpatched vulnerability #{index} blocking release gate",
        }
    ]


def test_concurrent_40_request_load_burst(tmp_path: Path) -> None:
    """Execute a 40-request concurrent burst across tenants and verify integrity."""
    store = TenantStore(tmp_path / "burst.db")
    app = create_app(store=store)
    tenants = ["tenant-alpha", "tenant-beta", "tenant-gamma", "tenant-delta"]
    total_requests = 40

    def _worker(idx: int) -> tuple[int, str, int]:
        tenant_id = tenants[idx % len(tenants)]
        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/signals/ingest",
                json={
                    "tenant_id": tenant_id,
                    "source": "github_security",
                    "records": _sample_security_records(idx, repo=f"org/service-{idx % 5}"),
                    "use_synthetic_fallback": False,
                    "actor": f"burst-worker-{idx}",
                },
            )
            return resp.status_code, tenant_id, resp.json().get("ingested_count", 0)

    try:
        results: list[tuple[int, str, int]] = []
        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [pool.submit(_worker, i) for i in range(total_requests)]
            for fut in as_completed(futures):
                results.append(fut.result())

        assert len(results) == total_requests
        assert all(status == 200 for status, _, _ in results)
        assert sum(count for _, _, count in results) == total_requests

        with TestClient(app) as client:
            for tenant_id in tenants:
                listed = client.get("/api/v1/signals", params={"tenant_id": tenant_id, "limit": 100})
                assert listed.status_code == 200
                body = listed.json()
                assert body["count"] == total_requests // len(tenants)

                valid_chain, errors = store.verify_audit_chain(tenant_id)
                assert valid_chain, f"Audit chain broken for {tenant_id}: {errors}"
    finally:
        store.close()


def test_chaos_backup_restore_failover(tmp_path: Path) -> None:
    """Verify consistent backup and chaos failover restore preserves state and audit chain."""
    primary_db = tmp_path / "primary.db"
    backup_db = tmp_path / "backups" / "snapshot.db"
    failover_db = tmp_path / "failover.db"

    primary_store = TenantStore(primary_db)
    primary_app = create_app(store=primary_store)
    tenant_id = "tenant-failover"

    try:
        with TestClient(primary_app) as client:
            ingest_resp = client.post(
                "/api/v1/signals/ingest",
                json={
                    "tenant_id": tenant_id,
                    "source": "github_security",
                    "records": [],
                    "use_synthetic_fallback": True,
                    "actor": "chaos-setup",
                },
            )
            assert ingest_resp.status_code == 200
            assert ingest_resp.json()["ingested_count"] >= 1

            analyze_resp = client.post(
                "/api/v1/discrepancies/analyze",
                json={
                    "tenant_id": tenant_id,
                    "auto_triage": False,
                    "actor": "chaos-setup",
                },
            )
            assert analyze_resp.status_code == 200
            discrepancies = analyze_resp.json()["discrepancies"]
            assert len(discrepancies) >= 1
            target_id = discrepancies[0]["id"]

            triage_resp = client.post(
                f"/api/v1/discrepancies/{target_id}/triage",
                json={
                    "tenant_id": tenant_id,
                    "action_type": "acknowledge",
                    "status": "triaged",
                    "actor": "sre-oncall",
                    "rationale": "Pre-failover triage checkpoint",
                },
            )
            assert triage_resp.status_code == 200

        saved_backup = primary_store.backup_to(backup_db)
        assert saved_backup.is_file()

        expected_signals = primary_store.list_signals(tenant_id)
        expected_discrepancies = primary_store.list_discrepancies(tenant_id)
        expected_actions = primary_store.list_triage_actions(tenant_id)
        expected_audits = primary_store.list_audit_records(tenant_id)

        # Simulate primary data loss by deleting all signals from the primary store.
        for sig in expected_signals:
            assert primary_store.delete_record(tenant_id, "signals", sig["id"], actor="chaos-monkey")
        assert primary_store.list_signals(tenant_id) == []

        # Failover to a fresh standby store restored from the backup snapshot.
        failover_store = TenantStore(failover_db)
        try:
            failover_store.restore_from(saved_backup)

            assert len(failover_store.list_signals(tenant_id)) == len(expected_signals)
            assert len(failover_store.list_discrepancies(tenant_id)) == len(expected_discrepancies)
            assert len(failover_store.list_triage_actions(tenant_id)) == len(expected_actions)
            assert len(failover_store.list_audit_records(tenant_id)) == len(expected_audits)

            for sig in expected_signals:
                assert failover_store.verify_record_integrity(tenant_id, "signals", sig["id"])
            valid_chain, errors = failover_store.verify_audit_chain(tenant_id)
            assert valid_chain, f"Restored audit chain invalid: {errors}"

            # Confirm the restored service continues handling live API traffic.
            failover_app = create_app(store=failover_store)
            with TestClient(failover_app) as failover_client:
                res = failover_client.post(
                    f"/api/v1/discrepancies/{target_id}/triage",
                    json={
                        "tenant_id": tenant_id,
                        "action_type": "remediate",
                        "status": "remediated",
                        "actor": "sre-failover",
                        "rationale": "Remediated after failover recovery",
                    },
                )
                assert res.status_code == 200
                assert res.json()["status"] == "remediated"

            # Verify missing backup raises FileNotFoundError cleanly.
            with pytest.raises(FileNotFoundError):
                failover_store.restore_from(tmp_path / "does-not-exist.db")
        finally:
            failover_store.close()
    finally:
        primary_store.close()


def test_full_signal_discrepancy_triage_e2e_flow(tmp_path: Path) -> None:
    """Verify full E2E flow: health/capabilities -> UI -> ingest -> analyze -> triage -> audit."""
    store = TenantStore(tmp_path / "e2e.db")
    app = create_app(store=store)
    tenant_id = "tenant-e2e-secops"

    try:
        with TestClient(app) as client:
            # 1. System readiness and L3-verified ENVIOR capability wiring.
            assert client.get("/health").status_code == 200
            ready = client.get("/ready")
            assert ready.status_code == 200
            assert ready.json()["ready"] is True
            assert client.get("/version").status_code == 200

            caps_resp = client.get("/api/v1/capabilities/wired")
            assert caps_resp.status_code == 200
            wired = set(caps_resp.json()["capabilities"])
            assert REQUIRED_L3_CAPABILITIES.issubset(wired)

            # 2. Embeddable UI routes return 200 HTML with iframe & PNA headers.
            for ui_path in ("/", "/ui"):
                ui_resp = client.get(ui_path)
                assert ui_resp.status_code == 200
                assert "text/html" in ui_resp.headers["content-type"]
                assert "frame-ancestors" in ui_resp.headers.get("content-security-policy", "")
                assert ui_resp.headers.get("access-control-allow-private-network") == "true"

            # 3. Signal ingestion (synthetic fallback + explicit records).
            ingest_resp = client.post(
                "/api/v1/signals/ingest",
                json={
                    "tenant_id": tenant_id,
                    "source": "github_security",
                    "records": _sample_security_records(0, repo="org/checkout-svc")
                    + _sample_security_records(1, repo="org/auth-svc"),
                    "use_synthetic_fallback": False,
                    "actor": "e2e-runner",
                },
            )
            assert ingest_resp.status_code == 200
            ingest_body = ingest_resp.json()
            assert ingest_body["ingested_count"] == 2
            assert ingest_body["used_synthetic_fallback"] is False

            listed_signals = client.get("/api/v1/signals", params={"tenant_id": tenant_id})
            assert listed_signals.status_code == 200
            assert listed_signals.json()["count"] == 2

            # 4. Discrepancy detection & scoring.
            analyze_resp = client.post(
                "/api/v1/discrepancies/analyze",
                json={
                    "tenant_id": tenant_id,
                    "auto_triage": True,
                    "actor": "e2e-engine",
                },
            )
            assert analyze_resp.status_code == 200
            analyze_body = analyze_resp.json()
            assert analyze_body["analyzed_signals"] == 2
            assert len(analyze_body["discrepancies"]) >= 1

            # 5. List discrepancies and apply one-click triage remediation.
            list_disc_resp = client.get("/api/v1/discrepancies", params={"tenant_id": tenant_id})
            assert list_disc_resp.status_code == 200
            discrepancies = list_disc_resp.json()["discrepancies"]
            assert len(discrepancies) >= 1
            disc_id = discrepancies[0]["id"]

            triage_resp = client.post(
                f"/api/v1/discrepancies/{disc_id}/triage",
                json={
                    "tenant_id": tenant_id,
                    "action_type": "remediate",
                    "status": "remediated",
                    "actor": "e2e-operator",
                    "rationale": "Automated patch PR merged and verified in CI",
                },
            )
            assert triage_resp.status_code == 200
            assert triage_resp.json()["status"] == "remediated"

            # 6. Verify remediated status and immutable hash-chained audit ledger.
            remediated_list = client.get(
                "/api/v1/discrepancies",
                params={"tenant_id": tenant_id, "status": "remediated"},
            )
            assert remediated_list.status_code == 200
            remediated_ids = {d["id"] for d in remediated_list.json()["discrepancies"]}
            assert disc_id in remediated_ids

            valid_chain, errors = store.verify_audit_chain(tenant_id)
            assert valid_chain, f"E2E audit chain failed verification: {errors}"
    finally:
        store.close()
