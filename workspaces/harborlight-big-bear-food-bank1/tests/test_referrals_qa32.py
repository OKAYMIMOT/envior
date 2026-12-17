"""Pytest suite for PR QA-32 — Referral and Partner Management Improvements."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.referral_service import PartnerIntegrationError, referral_service

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_referral_state():
    referral_service.reset(seed_partners=True)
    yield
    referral_service.reset(seed_partners=True)


def test_partner_crud_and_category_filtering():
    # Default seeded partners exist
    res = client.get("/api/v1/partners", headers={"X-Actor-Role": "staff"})
    assert res.status_code == 200
    assert len(res.json()) >= 2

    # Create a new partner as case_manager
    create_res = client.post(
        "/api/v1/partners",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
        json={
            "name": "Big Bear Legal Aid Society",
            "categories": ["legal_aid", "housing"],
            "contact_name": "Elena Rostova",
            "contact_email": "intake@bblegalaid.example.org",
            "contact_phone": "(909) 555-0199",
            "integration_endpoint": "https://partners.bblegalaid.example.org/webhook",
            "accepts_electronic_referrals": True,
        },
    )
    assert create_res.status_code == 201
    partner = create_res.json()
    assert partner["name"] == "Big Bear Legal Aid Society"
    assert partner["status"] == "active"

    # Filter by category
    filtered = client.get(
        "/api/v1/partners",
        params={"category": "legal_aid"},
        headers={"X-Actor-Role": "staff"},
    )
    assert filtered.status_code == 200
    assert len(filtered.json()) == 1
    assert filtered.json()[0]["id"] == partner["id"]

    # Update partner status as admin
    upd = client.patch(
        f"/api/v1/partners/{partner['id']}",
        headers={"X-Actor-Role": "admin", "X-Actor-Id": "admin-01"},
        json={"status": "inactive"},
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "inactive"


def test_referral_full_lifecycle_tracking_and_closure():
    # Categories endpoint
    cat_res = client.get("/api/v1/referrals/categories")
    assert cat_res.status_code == 200
    assert "housing" in cat_res.json()
    assert "medical" in cat_res.json()

    # Create referral with consent
    create_res = client.post(
        "/api/v1/referrals",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
        json={
            "household_id": "HH-2001",
            "client_name": "Jordan Rivera",
            "contact_phone": "(909) 555-0101",
            "contact_email": "jordan@example.com",
            "household_size": 3,
            "partner_id": "prt-mountain-housing",
            "category": "housing",
            "urgency": "high",
            "summary_notes": "Needs winter utility & rent bridge assistance.",
            "consent": {
                "consent_obtained": True,
                "consented_by": "Jordan Rivera",
                "external_sharing_permitted": True,
                "allowed_share_fields": ["household_id", "client_name", "category", "urgency"],
            },
        },
    )
    assert create_res.status_code == 201
    ref = create_res.json()
    ref_id = ref["id"]
    assert ref["status"] == "submitted"

    # Assign staff
    assign_res = client.patch(
        f"/api/v1/referrals/{ref_id}/assign",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
        json={"assigned_staff_id": "staff-42", "note": "Primary housing coordinator"},
    )
    assert assign_res.status_code == 200
    assert assign_res.json()["assigned_staff_id"] == "staff-42"

    # Update status to accepted
    st_res = client.patch(
        f"/api/v1/referrals/{ref_id}/status",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-42"},
        json={"status": "accepted", "note": "Partner confirmed intake slot"},
    )
    assert st_res.status_code == 200
    assert st_res.json()["status"] == "accepted"

    # Schedule follow-up date (in the past to test overdue filter)
    past_date = (date.today() - timedelta(days=2)).isoformat()
    fu_res = client.patch(
        f"/api/v1/referrals/{ref_id}/follow-up",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-42"},
        json={"follow_up_date": past_date, "note": "Check voucher approval"},
    )
    assert fu_res.status_code == 200
    assert fu_res.json()["status"] == "follow_up_scheduled"

    overdue = client.get(
        "/api/v1/referrals",
        params={"overdue_follow_up": "true"},
        headers={"X-Actor-Role": "staff"},
    )
    assert overdue.status_code == 200
    assert any(r["id"] == ref_id for r in overdue.json())

    # Log communication history
    comm_res = client.post(
        f"/api/v1/referrals/{ref_id}/communications",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-42"},
        json={
            "direction": "outbound",
            "channel": "phone",
            "summary": "Confirmed client attended partner intake appointment.",
            "partner_contact": "David Chen",
            "contains_external_disclosure": True,
        },
    )
    assert comm_res.status_code == 200
    assert len(comm_res.json()["communications"]) == 1

    # Record outcome
    out_res = client.post(
        f"/api/v1/referrals/{ref_id}/outcome",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
        json={
            "status": "assistance_provided",
            "summary": "Emergency utility grant approved for $450.",
            "services_received": ["utility_grant", "housing_counseling"],
        },
    )
    assert out_res.status_code == 200
    assert out_res.json()["status"] == "completed"
    assert out_res.json()["outcome"]["status"] == "assistance_provided"

    # Close referral
    close_res = client.post(
        f"/api/v1/referrals/{ref_id}/close",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
        json={"closure_reason": "Client confirmed grant receipt and case resolved."},
    )
    assert close_res.status_code == 200
    closed = close_res.json()
    assert closed["status"] == "closed"
    assert closed["closed_at"] is not None

    # Closed referral cannot be mutated
    blocked = client.patch(
        f"/api/v1/referrals/{ref_id}/assign",
        headers={"X-Actor-Role": "admin", "X-Actor-Id": "admin-01"},
        json={"assigned_staff_id": "staff-99"},
    )
    assert blocked.status_code == 409


def test_rbac_permission_checks():
    # Volunteer cannot read referrals (prevents unauthorized disclosure)
    vol_read = client.get("/api/v1/referrals", headers={"X-Actor-Role": "volunteer"})
    assert vol_read.status_code == 403

    # Readonly cannot create referrals or partners
    ro_create = client.post(
        "/api/v1/partners",
        headers={"X-Actor-Role": "readonly"},
        json={
            "name": "Unauthorized Partner",
            "categories": ["medical"],
            "contact_name": "Test",
            "contact_email": "test@example.org",
        },
    )
    assert ro_create.status_code == 403

    # Intake worker can create a referral, but cannot close it
    create_res = client.post(
        "/api/v1/referrals",
        headers={"X-Actor-Role": "intake_worker", "X-Actor-Id": "intake-01"},
        json={
            "household_id": "HH-3001",
            "client_name": "Sam Taylor",
            "partner_id": "prt-bear-valley-clinic",
            "category": "medical",
            "consent": {"consent_obtained": True, "external_sharing_permitted": False},
        },
    )
    assert create_res.status_code == 201
    ref_id = create_res.json()["id"]

    close_attempt = client.post(
        f"/api/v1/referrals/{ref_id}/close",
        headers={"X-Actor-Role": "intake_worker", "X-Actor-Id": "intake-01"},
        json={"closure_reason": "Trying to close"},
    )
    assert close_attempt.status_code == 403


def test_consent_and_data_sharing_controls():
    # Create referral WITHOUT consent
    create_res = client.post(
        "/api/v1/referrals",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
        json={
            "household_id": "HH-4001",
            "client_name": "Alex Morgan",
            "contact_phone": "(909) 555-9999",
            "contact_email": "alex.private@example.com",
            "partner_id": "prt-bear-valley-clinic",
            "category": "mental_health",
            "summary_notes": "Sensitive behavioral health note.",
            "consent": {
                "consent_obtained": False,
                "external_sharing_permitted": False,
                "allowed_share_fields": ["household_id", "category"],
            },
        },
    )
    assert create_res.status_code == 201
    ref_id = create_res.json()["id"]
    assert create_res.json()["status"] == "pending_consent"

    # External dispatch is blocked without consent
    disp_blocked = client.post(
        f"/api/v1/referrals/{ref_id}/dispatch",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
    )
    assert disp_blocked.status_code == 403

    # External-disclosure communication is also blocked without consent
    comm_blocked = client.post(
        f"/api/v1/referrals/{ref_id}/communications",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
        json={
            "direction": "outbound",
            "channel": "email",
            "summary": "Sharing client phone",
            "contains_external_disclosure": True,
        },
    )
    assert comm_blocked.status_code == 403

    # Grant consent with minimized share fields (NO phone, NO email, NO summary_notes)
    consent_res = client.patch(
        f"/api/v1/referrals/{ref_id}/consent",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
        json={
            "consent_obtained": True,
            "consented_by": "Alex Morgan",
            "external_sharing_permitted": True,
            "allowed_share_fields": ["household_id", "category", "urgency"],
        },
    )
    assert consent_res.status_code == 200

    # Dispatch now succeeds and strictly minimizes payload
    disp_ok = client.post(
        f"/api/v1/referrals/{ref_id}/dispatch",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
    )
    assert disp_ok.status_code == 200
    payload = disp_ok.json()["shared_payload"]
    assert payload["household_id"] == "HH-4001"
    assert payload["category"] == "mental_health"
    assert "contact_phone" not in payload
    assert "contact_email" not in payload
    assert "summary_notes" not in payload
    assert "client_name" not in payload

    # Revoke consent -> subsequent dispatch is immediately blocked
    revoke_res = client.patch(
        f"/api/v1/referrals/{ref_id}/consent",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
        json={"consent_obtained": False, "revoke": True},
    )
    assert revoke_res.status_code == 200
    assert revoke_res.json()["consent"]["consent_revoked"] is True

    disp_after_revoke = client.post(
        f"/api/v1/referrals/{ref_id}/dispatch",
        headers={"X-Actor-Role": "case_manager", "X-Actor-Id": "cm-01"},
    )
    assert disp_after_revoke.status_code == 403


def test_partner_integration_failure_and_retry():
    # Create a partner with a failing timeout endpoint
    p_res = client.post(
        "/api/v1/partners",
        headers={"X-Actor-Role": "admin", "X-Actor-Id": "admin-01"},
        json={
            "name": "Mountain Transport Network",
            "categories": ["transportation"],
            "contact_name": "Dispatch Desk",
            "contact_email": "dispatch@mtntransport.example.org",
            "integration_endpoint": "https://partners.example.org/fail-timeout",
            "accepts_electronic_referrals": True,
        },
    )
    assert p_res.status_code == 201
    partner_id = p_res.json()["id"]

    # Create consented referral
    r_res = client.post(
        "/api/v1/referrals",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-01"},
        json={
            "household_id": "HH-5001",
            "client_name": "Casey Lee",
            "partner_id": partner_id,
            "category": "transportation",
            "consent": {
                "consent_obtained": True,
                "external_sharing_permitted": True,
                "allowed_share_fields": ["household_id", "category"],
            },
        },
    )
    assert r_res.status_code == 201
    ref_id = r_res.json()["id"]

    # Attempt 1: simulated timeout failure
    fail_res = client.post(
        f"/api/v1/referrals/{ref_id}/dispatch",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-01"},
    )
    assert fail_res.status_code == 200
    body = fail_res.json()
    assert body["dispatched"] is False
    assert body["status_code"] == 504
    assert body["retry_recommended"] is True
    assert "timed out" in body["error"].lower()

    # Verify failure was recorded in referral communications & audit log
    ref_state = client.get(
        f"/api/v1/referrals/{ref_id}", headers={"X-Actor-Role": "staff"}
    ).json()
    assert ref_state["dispatch_attempts"] == 1
    assert ref_state["last_dispatch_error"] is not None
    assert ref_state["communications"][-1]["delivery_status"] == "failed"

    # Attempt 2: custom transport simulating HTTP 503 failure
    def fail_503_transport(partner, payload):
        raise PartnerIntegrationError("Upstream 503", status_code=503, retryable=True)

    referral_service.set_transport(fail_503_transport)
    fail2 = client.post(
        f"/api/v1/referrals/{ref_id}/dispatch",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-01"},
    )
    assert fail2.status_code == 200
    assert fail2.json()["dispatched"] is False
    assert fail2.json()["status_code"] == 503

    # Attempt 3: partner recovers -> retry succeeds
    referral_service.set_transport(lambda partner, payload: 202)
    ok_res = client.post(
        f"/api/v1/referrals/{ref_id}/dispatch",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "staff-01"},
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["dispatched"] is True
    assert ok_res.json()["status_code"] == 202

    ref_final = client.get(
        f"/api/v1/referrals/{ref_id}", headers={"X-Actor-Role": "staff"}
    ).json()
    assert ref_final["dispatch_attempts"] == 3
    assert ref_final["last_dispatch_error"] is None
    assert ref_final["communications"][-1]["delivery_status"] == "delivered"


def test_referrals_ui_route_renders():
    res = client.get("/referrals")
    assert res.status_code == 200
    assert "Referral & Partner Management" in res.text
    assert "PR QA-32" in res.text
