"""Unit and API tests for PR QA-44 — Controlled Production Pilot."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.pilot_service import get_pilot_service

client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_pilot_state() -> None:
    get_pilot_service().reset()


def _verify_all_prerequisites() -> None:
    prereqs = client.get("/api/v1/pilot/prerequisites", headers={"X-User-Role": "admin"}).json()
    assert len(prereqs) == 11
    for item in prereqs:
        res = client.post(
            f"/api/v1/pilot/prerequisites/{item['prereq_id']}/verify",
            headers={"X-User-Role": "admin"},
            json={"verified_by": "qa-lead", "notes": "Verified for pilot"},
        )
        assert res.status_code == 200
        assert res.json()["status"] == "verified"


def test_pilot_launch_blocked_until_prerequisites_auth_and_admin_ready() -> None:
    # Blocked initially: prerequisites unverified
    res = client.post("/api/v1/pilot/start", headers={"X-User-Role": "admin"})
    assert res.status_code == 400
    assert "unverified prerequisites" in res.json()["detail"].lower()

    _verify_all_prerequisites()

    # Still blocked without organizational authorization
    res = client.post("/api/v1/pilot/start", headers={"X-User-Role": "admin"})
    assert res.status_code == 400
    assert "authorization" in res.json()["detail"].lower()

    # Authorize pilot
    auth_res = client.post(
        "/api/v1/pilot/authorize",
        headers={"X-User-Role": "executive_director"},
        json={
            "authorized_by": "Jane Doe",
            "approver_title": "Executive Director",
            "scope_summary": "Wednesday pantry parallel pilot",
            "real_data_authorized": True,
        },
    )
    assert auth_res.status_code == 200
    assert auth_res.json()["authorized"] is True
    assert auth_res.json()["sole_system_of_record"] is False

    # Still blocked without at least one MFA admin account
    res = client.post("/api/v1/pilot/start", headers={"X-User-Role": "admin"})
    assert res.status_code == 400
    assert "administrator account" in res.json()["detail"].lower()

    # MFA-disabled admin must be rejected
    bad_admin = client.post(
        "/api/v1/pilot/admins",
        headers={"X-User-Role": "admin"},
        json={"username": "no_mfa_admin", "role": "admin", "mfa_enabled": False},
    )
    assert bad_admin.status_code == 400

    # Create valid MFA admin
    ok_admin = client.post(
        "/api/v1/pilot/admins",
        headers={"X-User-Role": "admin"},
        json={"username": "bb_prod_admin", "role": "admin", "mfa_enabled": True},
    )
    assert ok_admin.status_code == 201

    # Now launch succeeds
    start_res = client.post("/api/v1/pilot/start", headers={"X-User-Role": "admin"})
    assert start_res.status_code == 200
    body = start_res.json()
    assert body["stage"] == "active_pilot"
    assert body["all_prerequisites_met"] is True
    assert body["sole_system_of_record"] is False


def test_parallel_comparisons_issues_metrics_and_management_decision() -> None:
    _verify_all_prerequisites()
    client.post(
        "/api/v1/pilot/authorize",
        headers={"X-User-Role": "executive_director"},
        json={
            "authorized_by": "Jane Doe",
            "approver_title": "Executive Director",
            "scope_summary": "Controlled intake and distribution pilot",
            "real_data_authorized": True,
        },
    )
    client.post(
        "/api/v1/pilot/admins",
        headers={"X-User-Role": "admin"},
        json={"username": "ops_admin", "role": "admin", "mfa_enabled": True},
    )
    assert client.post("/api/v1/pilot/start", headers={"X-User-Role": "admin"}).status_code == 200

    # Record 2 matched and 1 mismatched comparison against legacy process
    for idx, matched in enumerate([True, True, False], start=1):
        res = client.post(
            "/api/v1/pilot/comparisons",
            headers={"X-User-Role": "staff"},
            json={
                "domain": "intake",
                "harborlight_record_id": f"HL-{idx}",
                "legacy_reference_id": f"LEG-{idx}",
                "matched": matched,
                "discrepancy_notes": "" if matched else "Household size differed by 1",
                "recorded_by": "intake-lead",
            },
        )
        assert res.status_code == 201

    # Log and resolve usability issue
    issue_res = client.post(
        "/api/v1/pilot/issues",
        headers={"X-User-Role": "staff"},
        json={
            "title": "Barcode scanner focus lag",
            "category": "usability",
            "severity": "medium",
            "description": "Focus did not return to SKU field after lot entry.",
            "reported_by": "warehouse-staff",
        },
    )
    assert issue_res.status_code == 201
    issue_id = issue_res.json()["issue_id"]

    resolve_res = client.post(
        f"/api/v1/pilot/issues/{issue_id}/resolve",
        headers={"X-User-Role": "admin"},
        json={"resolved_by": "ops_admin", "resolution_notes": "Added autofocus on submit."},
    )
    assert resolve_res.status_code == 200
    assert resolve_res.json()["status"] == "resolved"

    # Record operational performance metric
    metric_res = client.post(
        "/api/v1/pilot/metrics",
        headers={"X-User-Role": "staff"},
        json={
            "metric_name": "intake_turnaround_seconds",
            "value": 85.0,
            "unit": "seconds",
            "target_threshold": 120.0,
            "lower_is_better": True,
            "recorded_by": "intake-lead",
        },
    )
    assert metric_res.status_code == 201
    assert metric_res.json()["within_target"] is True

    # Record explicit management decision (continue)
    dec_res = client.post(
        "/api/v1/pilot/decision",
        headers={"X-User-Role": "executive_director"},
        json={
            "decision": "continue",
            "decided_by": "Big Bear Leadership",
            "rationale": "66.67% initial match rate reviewed; continue parallel pilot for 2 weeks.",
            "next_review_date": "2027-01-15",
        },
    )
    assert dec_res.status_code == 200
    assert dec_res.json()["decision"] == "continue"
    assert dec_res.json()["sole_system_of_record"] is False

    # Verify summary & audit trail
    summary = client.get("/api/v1/pilot/summary", headers={"X-User-Role": "readonly"}).json()
    assert summary["comparisons_total"] == 3
    assert summary["comparisons_matched"] == 2
    assert summary["match_rate_pct"] == 66.67
    assert summary["open_issues_count"] == 0
    assert summary["performance_metrics_count"] == 1
    assert summary["management_decision"]["decision"] == "continue"
    assert summary["sole_system_of_record"] is False

    audit = client.get("/api/v1/pilot/audit", headers={"X-User-Role": "admin"}).json()
    assert len(audit) >= 15


def test_rbac_enforcement_and_ui_and_report_doc() -> None:
    # Readonly cannot authorize or make management decisions
    res = client.post(
        "/api/v1/pilot/authorize",
        headers={"X-User-Role": "readonly"},
        json={
            "authorized_by": "Unauthorized",
            "approver_title": "Guest",
            "scope_summary": "Should fail",
            "real_data_authorized": True,
        },
    )
    assert res.status_code == 403

    # UI routes mount cleanly
    for path in ("/pilot", "/ui/pilot"):
        ui_res = client.get(path)
        assert ui_res.status_code == 200
        assert "Controlled Production Pilot" in ui_res.text
        assert "sole system of record" in ui_res.text

    # Required report doc exists
    report_path = Path("docs/production/BIG_BEAR_PILOT_REPORT.md")
    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "Organizational Authorization" in content
    assert "sole system of record" in content.lower()
