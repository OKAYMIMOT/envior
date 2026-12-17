"""Tests for PR QA-42 — Big Bear Operational Acceptance Testing."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.acceptance_service import reset_acceptance_store
from app.main import create_app


@pytest.fixture(autouse=True)
def _reset_store() -> None:
    reset_acceptance_store()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_all_14_operational_domains_are_listed_and_mounted(client: TestClient) -> None:
    """Tasks 1–14: All 14 Big Bear operational domains are tracked and mounted in app."""
    wf_res = client.get("/api/v1/acceptance/workflows")
    assert wf_res.status_code == 200
    workflows = wf_res.json()
    assert len(workflows) == 14

    expected_domains = {
        "operational_requirements",
        "organization_configuration",
        "household_intake",
        "assistance_management",
        "inventory",
        "food_safety",
        "distribution",
        "volunteer_operations",
        "donor_operations",
        "referrals",
        "communications",
        "reporting",
        "ai_assistant_permissions",
        "administrative_controls",
    }
    assert {w["domain"] for w in workflows} == expected_domains

    probe_res = client.post(
        "/api/v1/acceptance/workflows/verify-all-mounted",
        params={"verified_by": "Big Bear QA Lead"},
    )
    assert probe_res.status_code == 200
    probes = probe_res.json()
    assert len(probes) == 14
    assert all(p["mounted"] is True for p in probes), [p for p in probes if not p["mounted"]]

    summary = client.get("/api/v1/acceptance/summary").json()
    assert summary["passed_domains"] == 14
    assert summary["ready_for_signoff"] is True
    assert summary["overall_status"] == "ready_for_signoff"


def test_single_workflow_verification_update(client: TestClient) -> None:
    """Individual workflow verification records actor, status, and evidence notes."""
    res = client.post(
        "/api/v1/acceptance/workflows/household_intake/verify",
        json={
            "status": "passed",
            "verified_by": "Maria Lopez",
            "evidence_notes": "Verified walk-in intake, consent capture, and household lookup.",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["domain"] == "household_intake"
    assert data["status"] == "passed"
    assert data["verified_by"] == "Maria Lopez"
    assert data["verified_at"] is not None


def test_staff_feedback_recording_and_listing(client: TestClient) -> None:
    """Task 15: Record and list staff feedback collected during acceptance testing."""
    create_res = client.post(
        "/api/v1/acceptance/feedback",
        json={
            "domain": "distribution",
            "staff_name": "Carlos Ramirez",
            "staff_role": "distribution_lead",
            "rating": 5,
            "comments": "Package builder FEFO reservation matches Saturday pantry flow.",
        },
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["feedback_id"].startswith("fb-")
    assert created["rating"] == 5

    list_res = client.get("/api/v1/acceptance/feedback")
    assert list_res.status_code == 200
    items = list_res.json()
    assert len(items) == 1
    assert items[0]["staff_name"] == "Carlos Ramirez"


def test_blocker_blocks_signoff_until_resolved_and_signoff_succeeds(client: TestClient) -> None:
    """Tasks 16–17: Open blockers block organizational acceptance; resolving enables sign-off."""
    # Attempting sign-off before workflows are verified fails with 409 Conflict
    early_signoff = client.post(
        "/api/v1/acceptance/signoff",
        json={
            "organization_name": "Big Bear Food Bank",
            "signer_name": "Sarah Jenkins",
            "signer_title": "Executive Director",
            "approved": True,
        },
    )
    assert early_signoff.status_code == 409

    # Verify all 14 mounted workflows
    client.post(
        "/api/v1/acceptance/workflows/verify-all-mounted",
        params={"verified_by": "Big Bear QA Lead"},
    )

    # Log an acceptance blocker
    blk_res = client.post(
        "/api/v1/acceptance/blockers",
        json={
            "domain": "reporting",
            "title": "Verify CSV export date range label",
            "description": "Confirm reporting export header shows selected date window.",
            "severity": "medium",
            "reported_by": "Sarah Jenkins",
        },
    )
    assert blk_res.status_code == 201
    blocker_id = blk_res.json()["blocker_id"]

    # Summary must now be blocked and sign-off must be rejected with 409
    blocked_summary = client.get("/api/v1/acceptance/summary").json()
    assert blocked_summary["overall_status"] == "blocked"
    assert blocked_summary["ready_for_signoff"] is False
    assert blocked_summary["open_blockers_count"] == 1

    blocked_signoff = client.post(
        "/api/v1/acceptance/signoff",
        json={
            "organization_name": "Big Bear Food Bank",
            "signer_name": "Sarah Jenkins",
            "signer_title": "Executive Director",
            "approved": True,
        },
    )
    assert blocked_signoff.status_code == 409

    # Resolve the blocker
    resolve_res = client.post(
        f"/api/v1/acceptance/blockers/{blocker_id}/resolve",
        json={
            "resolution_notes": "Confirmed reporting export header includes exact date range.",
            "resolved_by": "Engineering Lead",
        },
    )
    assert resolve_res.status_code == 200
    assert resolve_res.json()["status"] == "resolved"

    # Now organizational sign-off succeeds
    signoff_res = client.post(
        "/api/v1/acceptance/signoff",
        json={
            "organization_name": "Big Bear Food Bank",
            "signer_name": "Sarah Jenkins",
            "signer_title": "Executive Director",
            "approved": True,
            "conditions_or_notes": "All 14 operational workflows reviewed and accepted.",
        },
    )
    assert signoff_res.status_code == 201
    signoff = signoff_res.json()
    assert signoff["approved"] is True
    assert signoff["verified_domains_count"] == 14
    assert signoff["total_domains_count"] == 14

    final_summary = client.get("/api/v1/acceptance/summary").json()
    assert final_summary["overall_status"] == "accepted"
    assert final_summary["signoff"]["signer_name"] == "Sarah Jenkins"


def test_resolve_unknown_blocker_returns_404(client: TestClient) -> None:
    res = client.post(
        "/api/v1/acceptance/blockers/blk-missing/resolve",
        json={"resolution_notes": "N/A", "resolved_by": "Admin"},
    )
    assert res.status_code == 404


def test_acceptance_ui_routes_render(client: TestClient) -> None:
    """UI routes /acceptance and /ui/acceptance render the QA-42 operational view."""
    for path in ("/acceptance", "/ui/acceptance"):
        res = client.get(path)
        assert res.status_code == 200
        assert "Big Bear Operational Acceptance Testing" in res.text
        assert "14-Domain Operational Workflow Verification" in res.text
        assert "Organizational Acceptance Sign-Off" in res.text
