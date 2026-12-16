"""Unit and API tests for PR 1.11 — 6.8 Referrals and partner coordination."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_partner_directory_create_filter_and_stale_verification_reminders() -> None:
    client = _client()

    # Seeded partners include one recent and one stale (>90 days)
    list_resp = client.get("/api/v1/referrals/partners")
    assert list_resp.status_code == 200
    assert list_resp.json()["count"] >= 2

    stale_resp = client.get("/api/v1/referrals/partners/stale?stale_days=90")
    assert stale_resp.status_code == 200
    stale_data = stale_resp.json()
    assert stale_data["count"] == 1
    stale_partner_id = stale_data["reminders"][0]["partner_id"]
    assert stale_data["reminders"][0]["reminder_status"] == "verification_overdue"

    # Verify the stale partner -> clears the reminder
    verify_resp = client.post(
        f"/api/v1/referrals/partners/{stale_partner_id}/verify",
        json={"actor_id": "staff-lead-02", "notes": "Confirmed hours and phone by call"},
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["verified_by"] == "staff-lead-02"

    stale_after = client.get("/api/v1/referrals/partners/stale?stale_days=90")
    assert stale_after.status_code == 200
    assert stale_after.json()["count"] == 0

    # Create a new partner and filter by service and service_area
    old_ts = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
    create_resp = client.post(
        "/api/v1/referrals/partners",
        json={
            "name": "Bear Valley Legal Aid",
            "services": ["tenant_rights", "benefits_advocacy"],
            "service_area": "Big Bear City, Sugarloaf",
            "hours": "Wed-Thu 10:00-15:00",
            "contact_name": "Jordan Lee",
            "contact_phone": "909-555-0199",
            "contact_email": "help@bearvalley-legal.example",
            "eligibility_notes": "Low-income mountain households",
            "requires_consent": True,
            "actor_id": "staff-admin-01",
            "last_verified_at": old_ts,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["name"] == "Bear Valley Legal Aid"

    filtered = client.get(
        "/api/v1/referrals/partners?service=tenant_rights&service_area=Sugarloaf"
    )
    assert filtered.status_code == 200
    assert filtered.json()["count"] == 1
    assert filtered.json()["partners"][0]["partner_id"] == created["partner_id"]

    # Newly created partner with 100-day-old verification appears in stale reminders
    stale_check = client.get("/api/v1/referrals/partners/stale?stale_days=90")
    assert stale_check.status_code == 200
    assert stale_check.json()["count"] == 1
    assert stale_check.json()["reminders"][0]["partner_id"] == created["partner_id"]


def test_referral_consent_enforcement_and_lifecycle_audit() -> None:
    client = _client()
    partner_id = "ptr-pinecrest-housing"

    # Create referral without consent -> starts in pending_consent
    create_resp = client.post(
        "/api/v1/referrals",
        json={
            "household_id": "hh-fictional-101",
            "partner_id": partner_id,
            "service_requested": "utility_relief",
            "actor_id": "staff-case-01",
            "consent_recorded": False,
            "notes": "Household requested winter heating assistance",
        },
    )
    assert create_resp.status_code == 201
    ref = create_resp.json()
    ref_id = ref["referral_id"]
    assert ref["status"] == "pending_consent"
    assert ref["consent_required"] is True
    assert ref["consent_recorded"] is False

    # Sending before consent MUST be blocked
    blocked_send = client.post(
        f"/api/v1/referrals/{ref_id}/send",
        json={"actor_id": "staff-case-01"},
    )
    assert blocked_send.status_code == 400
    assert "consent is required" in blocked_send.json()["detail"].lower()

    # Record household consent -> moves to draft
    consent_resp = client.post(
        f"/api/v1/referrals/{ref_id}/consent",
        json={"actor_id": "staff-case-01", "consent_granted": True},
    )
    assert consent_resp.status_code == 200
    assert consent_resp.json()["status"] == "draft"
    assert consent_resp.json()["consent_recorded"] is True

    # Now send succeeds
    send_resp = client.post(
        f"/api/v1/referrals/{ref_id}/send",
        json={"actor_id": "staff-case-01"},
    )
    assert send_resp.status_code == 200
    assert send_resp.json()["status"] == "sent"
    assert send_resp.json()["sent_at"] is not None

    # Record follow-up -> moves to follow_up_scheduled
    fup_resp = client.post(
        f"/api/v1/referrals/{ref_id}/follow-up",
        json={
            "actor_id": "staff-case-02",
            "note": "Called partner; intake appointment scheduled for Friday",
            "next_due_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
        },
    )
    assert fup_resp.status_code == 200
    assert fup_resp.json()["status"] == "follow_up_scheduled"
    assert len(fup_resp.json()["follow_ups"]) == 1

    # Confirm service received
    outcome_resp = client.post(
        f"/api/v1/referrals/{ref_id}/outcome",
        json={
            "actor_id": "staff-case-02",
            "status": "service_received",
            "outcome": "utility_credit_issued",
            "outcome_notes": "Household confirmed heating bill credit applied.",
        },
    )
    assert outcome_resp.status_code == 200
    assert outcome_resp.json()["status"] == "service_received"
    assert outcome_resp.json()["service_received_at"] is not None

    # Audit trail captures full lifecycle
    audit_resp = client.get(f"/api/v1/referrals/audit?entity_id={ref_id}")
    assert audit_resp.status_code == 200
    actions = [e["action"] for e in audit_resp.json()["events"]]
    assert actions == [
        "referral_created",
        "referral_consent_recorded",
        "referral_sent",
        "referral_follow_up_recorded",
        "referral_outcome_recorded",
    ]


def test_report_distinguishes_referral_sent_from_service_received() -> None:
    client = _client()
    partner_id = "ptr-pinecrest-housing"

    # Referral 1: sent only (unconfirmed)
    r1 = client.post(
        "/api/v1/referrals",
        json={
            "household_id": "hh-fictional-201",
            "partner_id": partner_id,
            "service_requested": "housing_assistance",
            "consent_recorded": True,
        },
    ).json()
    client.post(f"/api/v1/referrals/{r1['referral_id']}/send", json={"actor_id": "staff-1"})

    # Referral 2: sent + closed_unconfirmed (MUST NOT count as service_received)
    r2 = client.post(
        "/api/v1/referrals",
        json={
            "household_id": "hh-fictional-202",
            "partner_id": partner_id,
            "service_requested": "winter_shelter",
            "consent_recorded": True,
        },
    ).json()
    client.post(f"/api/v1/referrals/{r2['referral_id']}/send", json={"actor_id": "staff-1"})
    client.post(
        f"/api/v1/referrals/{r2['referral_id']}/outcome",
        json={
            "actor_id": "staff-1",
            "status": "closed_unconfirmed",
            "outcome": "no_response",
        },
    )

    # Referral 3: sent + confirmed service_received
    r3 = client.post(
        "/api/v1/referrals",
        json={
            "household_id": "hh-fictional-203",
            "partner_id": partner_id,
            "service_requested": "utility_relief",
            "consent_recorded": True,
        },
    ).json()
    client.post(f"/api/v1/referrals/{r3['referral_id']}/send", json={"actor_id": "staff-1"})
    client.post(
        f"/api/v1/referrals/{r3['referral_id']}/outcome",
        json={
            "actor_id": "staff-1",
            "status": "service_received",
            "outcome": "assistance_delivered",
        },
    )

    report_resp = client.get("/api/v1/referrals/report/summary")
    assert report_resp.status_code == 200
    report = report_resp.json()
    assert report["total_referrals"] == 3
    assert report["referrals_sent_count"] == 3
    assert report["service_received_count"] == 1
    assert report["unconfirmed_referrals_count"] == 2
    assert "service_received" in report["delivered_service_definition"]


def test_referrals_ui_renders_cleanly() -> None:
    client = _client()
    resp = client.get("/ui/referrals")
    assert resp.status_code == 200
    html = resp.text
    assert "Referrals &amp; Partner Coordination" in html
    assert "Confirmed Service Received" in html
    assert "Stale Directory Reminders" in html
    assert "Pinecrest Mountain Housing Support" in html
