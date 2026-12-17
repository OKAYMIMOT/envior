"""Tests for PR QA-45 — Final Production Readiness Certification."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import certification_service
from app.main import create_app


@pytest.fixture()
def client() -> TestClient:
    certification_service.reset_certification_state()
    return TestClient(create_app())


def test_certification_summary_distinguishes_three_dimensions(
    client: TestClient,
) -> None:
    resp = client.get("/api/v1/certification/summary")
    assert resp.status_code == 200
    data = resp.json()

    assert data["candidate_commit_sha"]
    assert data["deployment_environment"]
    assert data["technical_readiness"]["dimension"] == "technical_readiness"
    assert data["operational_readiness"]["dimension"] == "operational_readiness"
    assert (
        data["organizational_authorization"]["dimension"]
        == "organizational_authorization"
    )

    # Default honest statuses: operational PASS, technical NOT VERIFIED, org BLOCKED
    assert data["operational_readiness"]["status"] == "PASS"
    assert data["technical_readiness"]["status"] == "NOT VERIFIED"
    assert data["organizational_authorization"]["status"] == "BLOCKED"
    assert data["final_recommendation"] == "CONDITIONAL_GO"
    assert len(data["evidence_items"]) == 20


def test_evidence_filtering_and_updates_transition_recommendation(
    client: TestClient,
) -> None:
    # Filter by status
    nv_resp = client.get(
        "/api/v1/certification/evidence", params={"status": "NOT VERIFIED"}
    )
    assert nv_resp.status_code == 200
    nv_keys = {item["key"] for item in nv_resp.json()}
    assert {"browser_test_results", "postgresql_verification"} == nv_keys

    # Mark remaining NOT VERIFIED technical items as PASS -> tech becomes PASS,
    # recommendation becomes BLOCKED_PENDING_APPROVAL (org still BLOCKED)
    for key in nv_keys:
        upd = client.patch(
            f"/api/v1/certification/evidence/{key}",
            json={"status": "PASS", "verified_by": "QA Lead"},
        )
        assert upd.status_code == 200
        assert upd.json()["status"] == "PASS"

    summary = client.get("/api/v1/certification/summary").json()
    assert summary["technical_readiness"]["status"] == "PASS"
    assert summary["organizational_authorization"]["status"] == "BLOCKED"
    assert summary["final_recommendation"] == "BLOCKED_PENDING_APPROVAL"

    # Approve org evidence and external approvals -> recommendation becomes GO
    for key in ("organizational_acceptance", "pilot_results"):
        assert (
            client.patch(
                f"/api/v1/certification/evidence/{key}",
                json={"status": "PASS", "verified_by": "Executive Director"},
            ).status_code
            == 200
        )
    for apr_id in ("APR-01", "APR-02"):
        assert (
            client.patch(
                f"/api/v1/certification/approvals/{apr_id}",
                json={
                    "status": "PASS",
                    "approver_name": "Sarah Jenkins",
                    "decision_notes": "Approved for production.",
                },
            ).status_code
            == 200
        )

    go_summary = client.get("/api/v1/certification/summary").json()
    assert go_summary["organizational_authorization"]["status"] == "PASS"
    assert go_summary["final_recommendation"] == "GO"


def test_fail_status_or_critical_risk_forces_no_go(client: TestClient) -> None:
    # Adding a critical open risk forces NO_GO
    risk_resp = client.post(
        "/api/v1/certification/risks",
        json={
            "title": "Unpatched TLS certificate expiry",
            "dimension": "technical_readiness",
            "severity": "critical",
            "mitigation": "Rotate TLS cert before cutover",
            "owner": "SecOps",
        },
    )
    assert risk_resp.status_code == 201
    risk_id = risk_resp.json()["risk_id"]

    summary = client.get("/api/v1/certification/summary").json()
    assert summary["critical_open_risks_count"] == 1
    assert summary["final_recommendation"] == "NO_GO"

    # Mitigating the risk clears the critical blocker
    patch_resp = client.patch(
        f"/api/v1/certification/risks/{risk_id}",
        json={"status": "mitigated"},
    )
    assert patch_resp.status_code == 200
    summary_after = client.get("/api/v1/certification/summary").json()
    assert summary_after["critical_open_risks_count"] == 0
    assert summary_after["final_recommendation"] != "NO_GO"

    # Marking any evidence item FAIL also forces NO_GO
    fail_resp = client.patch(
        "/api/v1/certification/evidence/security_review",
        json={"status": "FAIL", "notes": "Regression detected"},
    )
    assert fail_resp.status_code == 200
    assert (
        client.get("/api/v1/certification/summary").json()["final_recommendation"]
        == "NO_GO"
    )


def test_unknown_ids_return_404(client: TestClient) -> None:
    assert (
        client.patch(
            "/api/v1/certification/evidence/does_not_exist",
            json={"status": "PASS"},
        ).status_code
        == 404
    )
    assert (
        client.patch(
            "/api/v1/certification/risks/RISK-MISSING",
            json={"status": "mitigated"},
        ).status_code
        == 404
    )
    assert (
        client.patch(
            "/api/v1/certification/approvals/APR-MISSING",
            json={"status": "PASS"},
        ).status_code
        == 404
    )


def test_metadata_markdown_report_and_ui_dashboard(client: TestClient) -> None:
    meta_resp = client.patch(
        "/api/v1/certification/metadata",
        json={
            "candidate_commit_sha": "abc1234",
            "deployment_environment": "Big Bear Production Staging",
        },
    )
    assert meta_resp.status_code == 200
    assert meta_resp.json()["candidate_commit_sha"] == "abc1234"

    md_resp = client.get("/api/v1/certification/report/markdown")
    assert md_resp.status_code == 200
    md_text = md_resp.text
    assert "Final Production Readiness Certification Report" in md_text
    assert "abc1234" in md_text
    assert "Technical Readiness" in md_text
    assert "Operational Readiness" in md_text
    assert "Organizational Authorization" in md_text

    ui_resp = client.get("/ui/certification")
    assert ui_resp.status_code == 200
    assert "Final Production Readiness Certification" in ui_resp.text
    assert "Consolidated Evidence Matrix" in ui_resp.text
    assert "abc1234" in ui_resp.text


def test_production_readiness_report_doc_exists_with_required_sections() -> None:
    report_path = (
        Path(__file__).resolve().parent.parent
        / "docs"
        / "production"
        / "BIG_BEAR_PRODUCTION_READINESS_REPORT.md"
    )
    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    for required in (
        "Candidate Commit SHA",
        "Deployment Environment",
        "Technical Readiness",
        "Operational Readiness",
        "Organizational Authorization",
        "PASS",
        "FAIL",
        "BLOCKED",
        "NOT VERIFIED",
        "NOT APPLICABLE",
        "Outstanding Risks",
        "External Approvals",
        "Final Recommendation",
    ):
        assert required in content, f"Missing required section/status: {required}"
