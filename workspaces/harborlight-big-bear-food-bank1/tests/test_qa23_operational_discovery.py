"""Unit, API, and UI tests for PR QA-23 — Big Bear Food Bank Operational Discovery."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.discovery import (
    DOCS_PRODUCTION_DIR,
    REQUIRED_DISCOVERY_DOCS,
    VERIFICATION_PUBLIC,
    VERIFICATION_UNVERIFIED,
)
from app.main import app

client = TestClient(app)


def test_all_seven_required_discovery_documents_exist_and_are_non_empty() -> None:
    expected_files = {
        "BIG_BEAR_OPERATIONAL_REQUIREMENTS.md",
        "BIG_BEAR_ROLE_MATRIX.md",
        "BIG_BEAR_INTAKE_SPECIFICATION.md",
        "BIG_BEAR_DISTRIBUTION_SPECIFICATION.md",
        "BIG_BEAR_INVENTORY_SPECIFICATION.md",
        "BIG_BEAR_COMPLIANCE_MATRIX.md",
        "BIG_BEAR_ACCEPTANCE_CRITERIA.md",
    }
    assert {d["filename"] for d in REQUIRED_DISCOVERY_DOCS} == expected_files

    for filename in expected_files:
        path = DOCS_PRODUCTION_DIR / filename
        assert path.is_file(), f"Missing required discovery doc: {path}"
        content = path.read_text(encoding="utf-8")
        assert len(content) > 200, f"Discovery doc is unexpectedly short: {filename}"


def test_discovery_docs_separate_public_vs_unverified_information() -> None:
    req_doc = (DOCS_PRODUCTION_DIR / "BIG_BEAR_OPERATIONAL_REQUIREMENTS.md").read_text(
        encoding="utf-8"
    )
    assert "[PUBLICLY DOCUMENTED]" in req_doc
    assert "[UNVERIFIED — REQUIRES ORG CONFIRMATION]" in req_doc
    assert "Gap Analysis" in req_doc
    assert "Open Questions" in req_doc


def test_health_endpoints() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"


def test_discovery_summary_api() -> None:
    resp = client.get("/api/v1/discovery/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pr_code"] == "PR QA-23"
    assert data["documents_total"] == 7
    assert data["documents_present"] == 7
    assert data["requirements_publicly_documented"] >= 4
    assert data["requirements_unverified"] >= 4
    assert data["gaps_total"] >= 5
    assert data["open_questions_total"] >= 5
    assert data["assumptions_hardcoded"] is False


def test_discovery_documents_list_and_detail_api() -> None:
    resp = client.get("/api/v1/discovery/documents")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["count"] == 7
    assert all(doc["exists"] is True for doc in payload["documents"])

    detail = client.get("/api/v1/discovery/documents/operational-requirements")
    assert detail.status_code == 200
    assert "Big Bear Food Bank" in detail.json()["content"]

    missing = client.get("/api/v1/discovery/documents/does-not-exist")
    assert missing.status_code == 404


def test_discovery_requirements_filtering() -> None:
    all_resp = client.get("/api/v1/discovery/requirements")
    assert all_resp.status_code == 200
    all_items = all_resp.json()["requirements"]
    assert len(all_items) >= 10
    for item in all_items:
        assert item["verification_status"] in {VERIFICATION_PUBLIC, VERIFICATION_UNVERIFIED}
        assert item["source"]

    pub_resp = client.get(f"/api/v1/discovery/requirements?status={VERIFICATION_PUBLIC}")
    assert pub_resp.status_code == 200
    assert pub_resp.json()["count"] > 0
    assert all(
        r["verification_status"] == VERIFICATION_PUBLIC for r in pub_resp.json()["requirements"]
    )

    unv_resp = client.get(f"/api/v1/discovery/requirements?status={VERIFICATION_UNVERIFIED}")
    assert unv_resp.status_code == 200
    assert unv_resp.json()["count"] > 0
    assert all(
        r["verification_status"] == VERIFICATION_UNVERIFIED for r in unv_resp.json()["requirements"]
    )


def test_discovery_gaps_and_open_questions_api() -> None:
    gaps_resp = client.get("/api/v1/discovery/gaps")
    assert gaps_resp.status_code == 200
    assert gaps_resp.json()["count"] >= 6

    q_resp = client.get("/api/v1/discovery/open-questions")
    assert q_resp.status_code == 200
    assert q_resp.json()["count"] >= 5


def test_ui_dashboard_routes_and_design_doc() -> None:
    resp = client.get("/discovery")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "Big Bear Food Bank Operational Discovery" in resp.text
    assert "PR QA-23" in resp.text

    design_path = Path(__file__).resolve().parent.parent / "DESIGN.md"
    assert design_path.is_file()
