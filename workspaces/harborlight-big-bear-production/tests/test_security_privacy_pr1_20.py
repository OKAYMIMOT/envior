"""Tests for PR 1.20 — 9.2 Security and privacy approval."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.security_privacy import (
    ApprovalType,
    FlowReviewStatus,
    redact_sensitive_payload,
    security_privacy_service,
)


@pytest.fixture(autouse=True)
def _reset_service():
    security_privacy_service.reset()
    yield
    security_privacy_service.reset()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_initial_live_data_readiness_blocked_until_reviews_and_approvals(client: TestClient):
    res = client.get("/api/v1/security-privacy/readiness")
    assert res.status_code == 200
    body = res.json()
    assert body["live_records_permitted"] is False
    assert body["independent_review_approved"] is False
    assert body["organizational_approval_recorded"] is False
    assert body["blocker_count"] >= 3


def test_unreviewed_external_transfer_blocked_then_allowed_after_review(client: TestClient):
    # flow-ai starts as pending_review
    blocked = client.post("/api/v1/security-privacy/data-flows/flow-ai/check-transfer")
    assert blocked.status_code == 403
    assert "blocked" in blocked.json()["detail"].lower()

    # Approve flow-ai with DPA
    review = client.post(
        "/api/v1/security-privacy/data-flows/flow-ai/review",
        json={
            "status": FlowReviewStatus.APPROVED.value,
            "reviewer": "privacy-auditor-1",
            "dpa_in_place": True,
            "notes": "Zero-retention DPA verified.",
        },
    )
    assert review.status_code == 200
    assert review.json()["review_status"] == "approved"
    assert review.json()["dpa_in_place"] is True

    allowed = client.post("/api/v1/security-privacy/data-flows/flow-ai/check-transfer")
    assert allowed.status_code == 200
    assert allowed.json()["allowed"] is True


def test_privileged_role_requires_mfa_and_offboarding_revokes_sessions(client: TestClient):
    # Director without MFA must be rejected
    denied = client.post(
        "/api/v1/security-privacy/sessions",
        json={"user_id": "dir-1", "role": "director", "mfa_verified": False},
    )
    assert denied.status_code == 403
    assert "mfa" in denied.json()["detail"].lower()

    # Director with MFA succeeds and is capped at role max_session_minutes (60)
    created = client.post(
        "/api/v1/security-privacy/sessions",
        json={"user_id": "dir-1", "role": "director", "mfa_verified": True, "ttl_minutes": 180},
    )
    assert created.status_code == 201
    sess = created.json()
    assert sess["mfa_verified"] is True
    assert sess["revoked"] is False

    # Offboarding revokes all active sessions for dir-1
    offboard = client.post(
        "/api/v1/security-privacy/offboard",
        json={"user_id": "dir-1", "actor": "sysadmin-1", "reason": "role_change"},
    )
    assert offboard.status_code == 200
    assert offboard.json()["revoked_count"] == 1
    assert sess["session_id"] in offboard.json()["revoked_session_ids"]


def test_redact_sensitive_payload_strips_pii_and_secrets(client: TestClient):
    sample = {
        "household_id": "hh-101",
        "phone": "909-555-0199",
        "email": "test@example.org",
        "nested": {"api_key": "sk-secret", "notes": "Needs gluten-free items"},
    }
    res = client.post("/api/v1/security-privacy/redact", json={"payload": sample})
    assert res.status_code == 200
    redacted = res.json()["redacted"]
    assert redacted["household_id"] == "hh-101"
    assert redacted["phone"] == "[REDACTED]"
    assert redacted["email"] == "[REDACTED]"
    assert redacted["nested"]["api_key"] == "[REDACTED]"
    assert redacted["nested"]["notes"] == "Needs gluten-free items"
    assert redact_sensitive_payload({"ssn": "123-45-6789"})["ssn"] == "[REDACTED]"


def test_full_approval_gate_enables_live_records(client: TestClient):
    # Approve all pending external flows (ai, email, sms)
    for flow_id in ("flow-ai", "flow-email", "flow-sms"):
        r = client.post(
            f"/api/v1/security-privacy/data-flows/{flow_id}/review",
            json={
                "status": FlowReviewStatus.APPROVED.value,
                "reviewer": "independent-sec-reviewer",
                "dpa_in_place": True,
                "notes": "Verified.",
            },
        )
        assert r.status_code == 200

    # Record independent security/privacy review
    r1 = client.post(
        "/api/v1/security-privacy/approvals",
        json={
            "approval_type": ApprovalType.INDEPENDENT_SECURITY_PRIVACY.value,
            "approver_name": "Jordan Lee",
            "approver_role": "Independent Security Reviewer",
            "organization": "Civic Security Partners",
            "approved": True,
            "notes": "Threat model, encryption, and data flows verified.",
            "commit_sha": "abc1234",
        },
    )
    assert r1.status_code == 201

    # Still blocked until organizational leadership signs
    mid = client.get("/api/v1/security-privacy/readiness").json()
    assert mid["live_records_permitted"] is False
    assert mid["independent_review_approved"] is True
    assert mid["organizational_approval_recorded"] is False

    # Record written organizational leadership approval
    r2 = client.post(
        "/api/v1/security-privacy/approvals",
        json={
            "approval_type": ApprovalType.ORGANIZATIONAL_LEADERSHIP.value,
            "approver_name": "Morgan Rivera",
            "approver_role": "Executive Director",
            "organization": "Big Bear Food Pantry",
            "approved": True,
            "notes": "Written approval granted for live records.",
            "commit_sha": "abc1234",
        },
    )
    assert r2.status_code == 201

    final = client.get("/api/v1/security-privacy/readiness").json()
    assert final["live_records_permitted"] is True
    assert final["blocker_count"] == 0


def test_inventory_encryption_threat_model_privacy_notice_and_ui(client: TestClient):
    assert client.get("/api/v1/security-privacy/inventory").json()["count"] >= 5
    assert client.get("/api/v1/security-privacy/data-flows").json()["count"] >= 6
    assert client.get("/api/v1/security-privacy/threat-model").json()["count"] >= 5
    assert client.get("/api/v1/security-privacy/access-matrix").json()["count"] >= 7
    assert client.get("/api/v1/security-privacy/encryption").json()["count"] >= 4

    notice_res = client.get("/api/v1/security-privacy/privacy-notice")
    assert notice_res.status_code == 200
    assert "privacy_notice" in notice_res.json()
    assert "incident_response_plan" in notice_res.json()

    ui_res = client.get("/ui/security-privacy")
    assert ui_res.status_code == 200
    assert "PR 1.20" in ui_res.text
    assert "LIVE RECORDS BLOCKED" in ui_res.text
    assert "Data Flows" in ui_res.text
