"""Unit and API tests for PR 1.2 — 5.2 Evidence-Backed Capability Audit."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.capability_audit import (
    CapabilityAuditService,
    CapabilityStatus,
    EvidenceSubmission,
    ReadinessLevel,
)
from app.main import app

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


def test_verified_requires_evidence() -> None:
    """A capability cannot be marked verified without test_name, ci_run_url, or manual_verification."""
    svc = CapabilityAuditService()
    with pytest.raises(ValueError, match="Cannot mark capability as 'verified'"):
        svc.add_evidence(
            "CAP-002",
            EvidenceSubmission(
                source_path="app/households.py",
                notes="Model exists in code only.",
                new_status=CapabilityStatus.VERIFIED,
            ),
        )


def test_add_valid_evidence_allows_verified_transition() -> None:
    svc = CapabilityAuditService()
    updated = svc.add_evidence(
        "CAP-002",
        EvidenceSubmission(
            source_path="app/households.py",
            test_name="tests/test_households_pr03.py::test_duplicate_warning",
            notes="Verified via automated test.",
            new_status=CapabilityStatus.VERIFIED,
        ),
    )
    assert updated.status == CapabilityStatus.VERIFIED
    assert len(updated.evidence) == 1
    assert updated.has_verifiable_evidence()


def test_audit_summary_endpoint() -> None:
    resp = client.get("/api/v1/audit/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_capabilities"] >= 10
    assert data["verified"] >= 1
    assert data["missing"] >= 1
    assert data["readiness"] == ReadinessLevel.NOT_READY.value


def test_list_and_filter_capabilities() -> None:
    resp = client.get("/api/v1/audit/capabilities", params={"status": "verified"})
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) >= 1
    assert all(item["status"] == "verified" for item in items)

    resp_q = client.get("/api/v1/audit/capabilities", params={"q": "Inventory"})
    assert resp_q.status_code == 200
    assert any("Inventory" in item["name"] for item in resp_q.json())


def test_get_capability_and_404() -> None:
    resp = client.get("/api/v1/audit/capabilities/CAP-001")
    assert resp.status_code == 200
    assert resp.json()["capability_id"] == "CAP-001"

    missing = client.get("/api/v1/audit/capabilities/CAP-999")
    assert missing.status_code == 404


def test_submit_evidence_api_rejects_unverifiable_verified_status() -> None:
    resp = client.post(
        "/api/v1/audit/capabilities/CAP-003/evidence",
        json={
            "source_path": "app/intake.py",
            "notes": "README says it works",
            "new_status": "verified",
        },
    )
    assert resp.status_code == 422


def test_limitations_test_catalog_and_evidence_register_endpoints() -> None:
    lim_resp = client.get("/api/v1/audit/limitations")
    assert lim_resp.status_code == 200
    assert len(lim_resp.json()) >= 3

    cat_resp = client.get("/api/v1/audit/test-catalog")
    assert cat_resp.status_code == 200
    assert len(cat_resp.json()) >= 5

    reg_resp = client.get("/api/v1/audit/evidence-register")
    assert reg_resp.status_code == 200
    assert any(item["pr_code"] == "PR 1.2" for item in reg_resp.json())


def test_health_and_ui_dashboard_routes() -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    resp = client.get("/ui/audit")
    assert resp.status_code == 200
    assert "Harborlight" in resp.text
    assert "Capability Matrix" in resp.text
    assert "CAP-001" in resp.text


def test_required_audit_docs_and_design_md_exist() -> None:
    required_files = [
        WORKSPACE_ROOT / "DESIGN.md",
        WORKSPACE_ROOT / "docs" / "CAPABILITY_MATRIX.md",
        WORKSPACE_ROOT / "docs" / "KNOWN_LIMITATIONS.md",
        WORKSPACE_ROOT / "docs" / "END_TO_END_TEST_CATALOG.md",
        WORKSPACE_ROOT / "docs" / "PRODUCTION_EVIDENCE_REGISTER.md",
    ]
    for path in required_files:
        assert path.exists(), f"Missing required file: {path}"
        assert path.read_text(encoding="utf-8").strip(), f"Empty file: {path}"
