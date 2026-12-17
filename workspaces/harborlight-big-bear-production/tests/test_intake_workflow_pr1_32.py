"""Tests for PR 1.32 (PR 04) — Intake workflow completion."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.intake_workflow import intake_workflow_service
from app.main import create_app


@pytest.fixture(autouse=True)
def reset_intake_service() -> None:
    intake_workflow_service.reset()
    intake_workflow_service.rate_limiter.max_requests = 10
    intake_workflow_service.rate_limiter.window_seconds = 60.0


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_public_privacy_notice_and_ui(client: TestClient) -> None:
    resp = client.get("/api/v1/intake/public/privacy-notice")
    assert resp.status_code == 200
    data = resp.json()
    assert data["version"] == "2026-04-v1"
    assert data["enumeration_protection"] is True
    assert "emergency_food" in data["allowed_categories"]
    assert "critical" in data["allowed_urgency_levels"]

    ui_resp = client.get("/ui/intake-workflow")
    assert ui_resp.status_code == 200
    assert "Public Privacy Notice" in ui_resp.text
    assert "website_url" in ui_resp.text


def test_public_intake_creates_private_reviewable_request_without_enumeration(client: TestClient) -> None:
    # Seed an existing staff intake with the same household details
    staff_resp = client.post(
        "/api/v1/intake/staff/submit",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-1"},
        json={
            "primary_name": "Elena Pine",
            "household_size": 3,
            "phone": "909-555-0101",
            "source": "staff_walkin",
            "category": "weekly_pantry",
            "urgency": "normal",
            "linked_household_id": "hh-1001",
        },
    )
    assert staff_resp.status_code == 201

    # Public submits with matching name + phone: response must NOT reveal existing household or duplicates
    pub_resp = client.post(
        "/api/v1/intake/public/submit",
        headers={"X-Client-IP": "10.0.0.1"},
        json={
            "primary_name": "Elena Pine",
            "household_size": 3,
            "phone": "909-555-0101",
            "category": "emergency_food",
            "urgency": "high",
            "privacy_notice_acknowledged": True,
        },
    )
    assert pub_resp.status_code == 201
    pub_data = pub_resp.json()
    assert pub_data["status"] == "submitted"
    assert pub_data["source"] == "public_web"
    assert pub_data["category"] == "emergency_food"
    assert pub_data["urgency"] == "high"
    assert pub_data["submitted_at"] is not None
    assert "linked_household_id" not in pub_data
    assert "duplicate_indicators" not in pub_data

    # Staff can privately review the request and see duplicate indicators
    review_resp = client.get(
        f"/api/v1/intake/staff/requests/{pub_data['request_id']}",
        headers={"X-Actor-Role": "staff"},
    )
    assert review_resp.status_code == 200
    review_data = review_resp.json()
    assert len(review_data["duplicate_indicators"]) == 1
    assert review_data["duplicate_indicators"][0]["existing_household_id"] == "hh-1001"
    assert "matching_phone" in review_data["duplicate_indicators"][0]["match_reasons"]


def test_public_draft_resume_missing_info_and_submit(client: TestClient) -> None:
    draft_resp = client.post(
        "/api/v1/intake/public/drafts",
        headers={"X-Client-IP": "10.0.0.2"},
        json={
            "primary_name": "Marcus Cedar",
            "category": "family_produce",
            "urgency": "normal",
        },
    )
    assert draft_resp.status_code == 201
    draft = draft_resp.json()
    assert draft["status"] == "draft"
    assert "household_size" in draft["missing_fields"]
    assert "contact_method" in draft["missing_fields"]
    token = draft["resume_token"]
    assert token

    # Wrong resume token returns generic 404 (no enumeration)
    bad_resume = client.patch(
        f"/api/v1/intake/public/drafts/{draft['request_id']}",
        headers={"X-Client-IP": "10.0.0.2", "X-Resume-Token": "wrong-token"},
        json={"household_size": 4},
    )
    assert bad_resume.status_code == 404
    assert bad_resume.json()["detail"] == "Intake request not found."

    # Submit incomplete with allow_incomplete=True -> missing_information state
    incomplete_resp = client.post(
        "/api/v1/intake/public/submit",
        headers={"X-Client-IP": "10.0.0.2", "X-Resume-Token": token},
        json={
            "request_id": draft["request_id"],
            "privacy_notice_acknowledged": True,
            "allow_incomplete": True,
        },
    )
    assert incomplete_resp.status_code == 201
    assert incomplete_resp.json()["status"] == "missing_information"

    # Resume draft to supply missing info
    patch_resp = client.patch(
        f"/api/v1/intake/public/drafts/{draft['request_id']}",
        headers={"X-Client-IP": "10.0.0.2", "X-Resume-Token": token},
        json={"household_size": 4, "email": "marcus@example.test"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["missing_fields"] == []

    # Final submit succeeds
    submit_resp = client.post(
        "/api/v1/intake/public/submit",
        headers={"X-Client-IP": "10.0.0.2", "X-Resume-Token": token},
        json={
            "request_id": draft["request_id"],
            "privacy_notice_acknowledged": True,
        },
    )
    assert submit_resp.status_code == 201
    assert submit_resp.json()["status"] == "submitted"

    # Status lookup with valid token works; invalid token returns safe 404
    ok_status = client.get(
        f"/api/v1/intake/public/status/{draft['reference_code']}",
        headers={"X-Client-IP": "10.0.0.2", "X-Resume-Token": token},
    )
    assert ok_status.status_code == 200
    assert ok_status.json()["status"] == "submitted"

    bad_status = client.get(
        f"/api/v1/intake/public/status/{draft['reference_code']}",
        headers={"X-Client-IP": "10.0.0.2", "X-Resume-Token": "invalid"},
    )
    assert bad_status.status_code == 404


def test_staff_intake_linking_idempotency_and_missing_info(client: TestClient) -> None:
    # Staff submit with idempotency key
    payload = {
        "primary_name": "Nora Summit",
        "household_size": 2,
        "phone": "909-555-0202",
        "source": "staff_phone",
        "category": "senior_box",
        "urgency": "high",
        "idempotency_key": "idem-nora-1",
    }
    first = client.post(
        "/api/v1/intake/staff/submit",
        headers={"X-Actor-Role": "coordinator", "X-Actor-Id": "coord-1"},
        json=payload,
    )
    second = client.post(
        "/api/v1/intake/staff/submit",
        headers={"X-Actor-Role": "coordinator", "X-Actor-Id": "coord-1"},
        json=payload,
    )
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["request_id"] == second.json()["request_id"]

    req_id = first.json()["request_id"]

    # Staff requests missing information
    miss_resp = client.post(
        f"/api/v1/intake/staff/requests/{req_id}/request-info",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-2"},
        json={
            "missing_fields": ["zip_code"],
            "staff_note": "Confirm Big Bear service zip code.",
        },
    )
    assert miss_resp.status_code == 200
    assert miss_resp.json()["status"] == "missing_information"
    assert miss_resp.json()["missing_fields"] == ["zip_code"]

    # Staff links household
    link_resp = client.post(
        f"/api/v1/intake/staff/requests/{req_id}/link-household",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-2"},
        json={"household_id": "hh-2040", "reason": "Verified phone and name match"},
    )
    assert link_resp.status_code == 200
    assert link_resp.json()["linked_household_id"] == "hh-2040"
    assert len(link_resp.json()["audit_events"]) == 3


def test_invalid_unauthorized_and_abuse_cases(client: TestClient) -> None:
    # Prohibited sensitive field rejected (extra="forbid")
    prohibited = client.post(
        "/api/v1/intake/public/submit",
        headers={"X-Client-IP": "10.0.0.3"},
        json={
            "primary_name": "Test Person",
            "household_size": 2,
            "phone": "909-555-0303",
            "privacy_notice_acknowledged": True,
            "ssn": "000-00-0000",
        },
    )
    assert prohibited.status_code == 422

    # Unacknowledged privacy notice rejected
    no_privacy = client.post(
        "/api/v1/intake/public/submit",
        headers={"X-Client-IP": "10.0.0.3"},
        json={
            "primary_name": "Test Person",
            "household_size": 2,
            "phone": "909-555-0303",
            "privacy_notice_acknowledged": False,
        },
    )
    assert no_privacy.status_code == 422

    # Unauthorized public access to staff endpoints blocked
    unauth_list = client.get(
        "/api/v1/intake/staff/requests",
        headers={"X-Actor-Role": "public"},
    )
    assert unauth_list.status_code == 403

    unauth_submit = client.post(
        "/api/v1/intake/staff/submit",
        headers={"X-Actor-Role": "volunteer"},
        json={"primary_name": "Blocked", "household_size": 1},
    )
    assert unauth_submit.status_code == 403

    # Honeypot abuse rejected with safe error
    honeypot = client.post(
        "/api/v1/intake/public/submit",
        headers={"X-Client-IP": "10.0.0.4"},
        json={
            "primary_name": "Bot Account",
            "household_size": 1,
            "phone": "909-555-0404",
            "privacy_notice_acknowledged": True,
            "website_url": "https://spam.example.test",
        },
    )
    assert honeypot.status_code == 400
    assert honeypot.json()["detail"] == "Unable to process intake request."

    # Rate limit abuse returns 429 safe error
    intake_workflow_service.rate_limiter.max_requests = 2
    for _ in range(2):
        r = client.post(
            "/api/v1/intake/public/drafts",
            headers={"X-Client-IP": "10.0.0.99"},
            json={"primary_name": "Rate Test"},
        )
        assert r.status_code == 201
    limited = client.post(
        "/api/v1/intake/public/drafts",
        headers={"X-Client-IP": "10.0.0.99"},
        json={"primary_name": "Rate Test"},
    )
    assert limited.status_code == 429
    assert "Too many requests" in limited.json()["detail"]
