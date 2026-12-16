"""Unit, API, and UI tests for PR 1.30 — Phase 1: Identity, intake, and case management."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.phase1_identity_intake_case import phase1_service


@pytest.fixture(autouse=True)
def _reset_phase1_service() -> None:
    phase1_service.reset()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_phase1_overview_and_readiness(client: TestClient) -> None:
    resp = client.get("/api/v1/phase1/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pr"] == "PR 1.30"
    assert data["ready"] is True
    assert data["field_policy_version"] == "phase1-privacy-min-v1"

    readiness = client.get("/api/v1/phase1/readiness")
    assert readiness.status_code == 200
    r_data = readiness.json()
    assert r_data["ready"] is True
    assert [g["pr"] for g in r_data["gates"]] == ["PR 03", "PR 04", "PR 05"]


def test_privacy_minimized_field_policy_validation(client: TestClient) -> None:
    policy_resp = client.get("/api/v1/phase1/field-policy")
    assert policy_resp.status_code == 200
    policy = policy_resp.json()
    assert policy["no_silent_merge"] is True
    assert policy["enumeration_prevention"] is True
    assert "ssn" in policy["prohibited_pii_fields"]
    assert "preferred_language" in policy["approved_fields"]

    ok_resp = client.post(
        "/api/v1/phase1/field-policy/validate",
        json={
            "fields": {
                "primary_name": "Alex Rivera",
                "zip_code": "92315",
                "preferred_language": "es",
                "accessibility_needs": "large_print",
            }
        },
    )
    assert ok_resp.status_code == 200
    ok_data = ok_resp.json()
    assert ok_data["valid"] is True
    assert ok_data["prohibited_detected"] == []

    bad_resp = client.post(
        "/api/v1/phase1/field-policy/validate",
        json={
            "fields": {
                "primary_name": "Alex Rivera",
                "ssn": "000-00-0000",
                "immigration_status": "undisclosed",
            }
        },
    )
    assert bad_resp.status_code == 200
    bad_data = bad_resp.json()
    assert bad_data["valid"] is False
    assert set(bad_data["prohibited_detected"]) == {"ssn", "immigration_status"}


def test_retention_policy_endpoint(client: TestClient) -> None:
    resp = client.get("/api/v1/phase1/retention-policy")
    assert resp.status_code == 200
    data = resp.json()
    assert data["policy_version"] == "phase1-retention-v1"
    record_types = {r["record_type"] for r in data["rules"]}
    assert record_types == {
        "household_identity",
        "intake_request",
        "case_lifecycle_audit",
    }


def test_promote_intake_enforces_role_and_advisory_ai_guard(client: TestClient) -> None:
    payload = {
        "intake_id": "int-1001",
        "household_id": "hh-2001",
        "category": "emergency_food",
        "urgency": "urgent",
        "reason": "Verified urgent household need after intake review",
    }

    # Public role blocked
    public_resp = client.post(
        "/api/v1/phase1/promote-intake",
        json=payload,
        headers={"X-Actor-Role": "public", "X-Tenant-ID": "big-bear-main"},
    )
    assert public_resp.status_code == 403

    # AI actor blocked from binding decisions
    ai_resp = client.post(
        "/api/v1/phase1/promote-intake",
        json=payload,
        headers={"X-Actor-Role": "ai_assistant", "X-Tenant-ID": "big-bear-main"},
    )
    assert ai_resp.status_code == 403

    # AI-suggested without human confirmation rejected
    unconfirmed_resp = client.post(
        "/api/v1/phase1/promote-intake",
        json={**payload, "ai_suggested": True, "human_confirmed": False},
        headers={"X-Actor-Role": "caseworker", "X-Tenant-ID": "big-bear-main"},
    )
    assert unconfirmed_resp.status_code == 422

    # Authorized caseworker with human confirmation succeeds
    ok_resp = client.post(
        "/api/v1/phase1/promote-intake",
        json={**payload, "ai_suggested": True, "human_confirmed": True},
        headers={
            "X-Actor-Role": "caseworker",
            "X-Actor-ID": "cw-42",
            "X-Tenant-ID": "big-bear-main",
        },
    )
    assert ok_resp.status_code == 201
    case = ok_resp.json()
    assert case["status"] == "in_review"
    assert case["ai_advisory_only"] is True
    assert case["created_by"] == "cw-42"
    assert len(phase1_service.audit_log) == 1


def test_queues_are_role_and_tenant_isolated(client: TestClient) -> None:
    # Public cannot view queues
    unauth = client.get("/api/v1/phase1/queues", headers={"X-Actor-Role": "public"})
    assert unauth.status_code == 403

    # Seed one urgent unassigned case in big-bear-main and one assigned case in satellite-west
    client.post(
        "/api/v1/phase1/promote-intake",
        json={
            "intake_id": "int-a",
            "household_id": "hh-a",
            "urgency": "emergency",
            "reason": "Immediate storm relief needed",
        },
        headers={"X-Actor-Role": "supervisor", "X-Tenant-ID": "big-bear-main"},
    )
    client.post(
        "/api/v1/phase1/promote-intake",
        json={
            "intake_id": "int-b",
            "household_id": "hh-b",
            "urgency": "standard",
            "assigned_to": "cw-9",
            "reason": "Routine weekly pantry box",
        },
        headers={"X-Actor-Role": "supervisor", "X-Tenant-ID": "satellite-west"},
    )

    main_q = client.get(
        "/api/v1/phase1/queues",
        headers={"X-Actor-Role": "staff", "X-Tenant-ID": "big-bear-main"},
    )
    assert main_q.status_code == 200
    m_data = main_q.json()
    assert m_data["counts"]["total"] == 1
    assert m_data["counts"]["unassigned"] == 1
    assert m_data["counts"]["urgent"] == 1

    west_q = client.get(
        "/api/v1/phase1/queues",
        headers={"X-Actor-Role": "staff", "X-Tenant-ID": "satellite-west"},
    )
    assert west_q.status_code == 200
    w_data = west_q.json()
    assert w_data["counts"]["total"] == 1
    assert w_data["counts"]["unassigned"] == 0
    assert w_data["counts"]["urgent"] == 0


def test_phase1_ui_renders_cleanly_with_security_headers(client: TestClient) -> None:
    resp = client.get("/ui/phase1")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    body = resp.text
    assert "Phase 1 — Identity, Intake &amp; Case Management (PR 1.30)" in body
    assert "PR 03" in body
    assert "PR 04" in body
    assert "PR 05" in body
    assert "Privacy-Minimized Field Policy" in body
