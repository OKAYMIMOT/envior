"""PR 3.1 tests: Autonomous Remediation Engine & Immutable Audit Ledger."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app
from app.remediator import GENESIS_HASH

client = TestClient(app)


def _create_discrepancy(tenant_id: str, title: str, severity: str = "high") -> str:
    resp = client.post(
        "/api/v1/discrepancies",
        json={
            "tenant_id": tenant_id,
            "title": title,
            "description": f"Details for {title}",
            "severity": severity,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_remediation_updates_status_and_appends_audit_chain(tmp_path) -> None:
    """Remediating a discrepancy updates its status to remediated and appends an audit entry."""
    init_db()
    tenant_id = f"tenant-{uuid4().hex[:8]}"
    disc_id = _create_discrepancy(tenant_id, "Drift in prompt config", severity="high")

    resp = client.post(
        f"/api/v1/discrepancies/{disc_id}/remediate",
        headers={"X-Tenant-ID": tenant_id},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["discrepancy_id"] == disc_id
    assert body["status"] == "remediated"
    assert body["remediation_plan"]["mode"] == "deterministic_fallback"
    assert body["audit_entry"]["prev_hash"] == GENESIS_HASH
    assert len(body["audit_entry"]["entry_hash"]) == 64

    get_resp = client.get(
        f"/api/v1/discrepancies/{disc_id}",
        headers={"X-Tenant-ID": tenant_id},
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["status"] == "remediated"


def test_audit_chain_hashes_link_sequentially() -> None:
    """Sequential remediations link prev_hash -> entry_hash in the tenant's audit ledger."""
    init_db()
    tenant_id = f"tenant-{uuid4().hex[:8]}"
    disc_1 = _create_discrepancy(tenant_id, "First discrepancy", severity="medium")
    disc_2 = _create_discrepancy(tenant_id, "Second discrepancy", severity="critical")

    r1 = client.post(
        f"/api/v1/discrepancies/{disc_1}/remediate",
        headers={"X-Tenant-ID": tenant_id},
    )
    r2 = client.post(
        f"/api/v1/discrepancies/{disc_2}/remediate",
        headers={"X-Tenant-ID": tenant_id},
    )
    assert r1.status_code == 200
    assert r2.status_code == 200

    audit_resp = client.get("/api/v1/audit", headers={"X-Tenant-ID": tenant_id})
    assert audit_resp.status_code == 200
    entries = audit_resp.json()
    assert len(entries) == 2
    assert entries[0]["prev_hash"] == GENESIS_HASH
    assert entries[1]["prev_hash"] == entries[0]["entry_hash"]
    assert entries[0]["entry_hash"] != entries[1]["entry_hash"]


def test_remediation_invalid_id_returns_404() -> None:
    """Remediating a nonexistent discrepancy ID returns 404."""
    init_db()
    tenant_id = f"tenant-{uuid4().hex[:8]}"
    resp = client.post(
        "/api/v1/discrepancies/nonexistent-id-999/remediate",
        headers={"X-Tenant-ID": tenant_id},
    )
    assert resp.status_code == 404
