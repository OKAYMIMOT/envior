"""Pytest suite for PR 1.12 — 6.9 Communications and Consent."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.communications import (
    DeliveryEnvironment,
    MessageRecord,
    ProviderResult,
    communications_service,
)
from app.main import create_app


@pytest.fixture(autouse=True)
def reset_communications():
    communications_service.reset(production_credentials_configured=False)
    yield
    communications_service.reset(production_credentials_configured=False)


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _setup_approved_template(
    client: TestClient,
    channel: str = "sms",
    purpose: str = "appointment_reminder",
    body: str = "Hi {name}, your Big Bear pantry pickup is {slot}.",
) -> str:
    create_resp = client.post(
        "/api/v1/communications/templates",
        json={
            "name": "Pickup Reminder",
            "channel": channel,
            "purpose": purpose,
            "subject_template": "Pickup {slot}" if channel == "email" else "",
            "body_template": body,
            "created_by": "staff-ana",
            "actor_role": "staff",
        },
    )
    assert create_resp.status_code == 201
    template_id = create_resp.json()["template_id"]
    assert create_resp.json()["approved"] is False

    # Staff cannot self-approve templates
    denied = client.post(
        f"/api/v1/communications/templates/{template_id}/approve",
        json={"approved_by": "staff-ana", "actor_role": "staff"},
    )
    assert denied.status_code == 403

    approve_resp = client.post(
        f"/api/v1/communications/templates/{template_id}/approve",
        json={"approved_by": "director-lee", "actor_role": "director"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["approved"] is True
    return template_id


def _grant_consent(
    client: TestClient,
    recipient_id: str = "hh-test-001",
    channel: str = "sms",
    purpose: str = "appointment_reminder",
) -> dict:
    resp = client.post(
        "/api/v1/communications/consents",
        json={
            "recipient_id": recipient_id,
            "channel": channel,
            "purpose": purpose,
            "source": "staff_intake",
            "recorded_by": "staff-ana",
            "actor_role": "staff",
        },
    )
    assert resp.status_code == 201
    return resp.json()


def test_consent_required_and_template_approval_enforced(client: TestClient) -> None:
    # Create unapproved template
    tpl_resp = client.post(
        "/api/v1/communications/templates",
        json={
            "name": "Unapproved Notice",
            "channel": "sms",
            "purpose": "appointment_reminder",
            "body_template": "Hello {name}",
            "created_by": "staff-ana",
            "actor_role": "staff",
        },
    )
    tpl_id = tpl_resp.json()["template_id"]
    _grant_consent(client)

    # Unapproved template rejected
    blocked_tpl = client.post(
        "/api/v1/communications/messages",
        json={
            "recipient_id": "hh-test-001",
            "destination": "+15550101",
            "template_id": tpl_id,
            "variables": {"name": "Alex"},
            "idempotency_key": "idem-unapproved-1",
            "created_by": "staff-ana",
            "actor_role": "staff",
        },
    )
    assert blocked_tpl.status_code == 400
    assert "not approved" in blocked_tpl.json()["detail"].lower()

    # Approve template, try recipient without consent
    approved_id = _setup_approved_template(client)
    no_consent = client.post(
        "/api/v1/communications/messages",
        json={
            "recipient_id": "hh-no-consent",
            "destination": "+15550102",
            "template_id": approved_id,
            "variables": {"name": "Sam", "slot": "Tue 10am"},
            "idempotency_key": "idem-no-consent-1",
            "created_by": "staff-ana",
            "actor_role": "staff",
        },
    )
    assert no_consent.status_code == 403
    assert "no consent" in no_consent.json()["detail"].lower()


def test_preview_and_human_authorization_and_idempotency(client: TestClient) -> None:
    template_id = _setup_approved_template(client)
    _grant_consent(client)

    # Preview renders without sending
    preview = client.post(
        "/api/v1/communications/preview",
        json={
            "recipient_id": "hh-test-001",
            "template_id": template_id,
            "variables": {"name": "Alex", "slot": "Wed 2pm"},
        },
    )
    assert preview.status_code == 200
    pdata = preview.json()
    assert pdata["consent_valid"] is True
    assert "Wed 2pm" in pdata["body"]

    # Draft message
    draft_payload = {
        "recipient_id": "hh-test-001",
        "destination": "+15550101",
        "template_id": template_id,
        "variables": {"name": "Alex", "slot": "Wed 2pm"},
        "idempotency_key": "idem-msg-001",
        "created_by": "staff-ana",
        "actor_role": "staff",
    }
    first = client.post("/api/v1/communications/messages", json=draft_payload)
    assert first.status_code == 201
    msg_id = first.json()["message_id"]
    assert first.json()["status"] == "pending_authorization"

    # Duplicate idempotency key returns same message without duplicating
    second = client.post("/api/v1/communications/messages", json=draft_payload)
    assert second.status_code == 201
    assert second.json()["message_id"] == msg_id

    # AI assistant cannot authorize sends
    ai_attempt = client.post(
        f"/api/v1/communications/messages/{msg_id}/authorize",
        json={"authorized_by": "gemini-agent", "actor_role": "ai_assistant"},
    )
    assert ai_attempt.status_code == 403

    # Human staff authorizes and sends
    sent = client.post(
        f"/api/v1/communications/messages/{msg_id}/authorize",
        json={"authorized_by": "staff-ana", "actor_role": "staff"},
    )
    assert sent.status_code == 200
    assert sent.json()["status"] == "sent"
    assert sent.json()["attempt_count"] == 1
    assert sent.json()["provider_message_id"].startswith("test-msg-")

    # Re-authorizing an already sent message is idempotent and does not re-send
    again = client.post(
        f"/api/v1/communications/messages/{msg_id}/authorize",
        json={"authorized_by": "staff-ana", "actor_role": "staff"},
    )
    assert again.status_code == 200
    assert again.json()["attempt_count"] == 1


def test_opt_out_blocks_authorization_and_retry(client: TestClient) -> None:
    template_id = _setup_approved_template(client)
    _grant_consent(client, recipient_id="hh-optout")

    # Draft while consent is valid
    draft = client.post(
        "/api/v1/communications/messages",
        json={
            "recipient_id": "hh-optout",
            "destination": "+15550199",
            "template_id": template_id,
            "variables": {"name": "Jordan", "slot": "Thu 1pm"},
            "idempotency_key": "idem-optout-1",
            "created_by": "staff-ana",
            "actor_role": "staff",
        },
    )
    assert draft.status_code == 201
    msg_id = draft.json()["message_id"]

    # Recipient opts out of SMS channel before authorization
    revoke = client.post(
        "/api/v1/communications/consents/revoke",
        json={
            "recipient_id": "hh-optout",
            "channel": "sms",
            "reason": "replied STOP",
            "recorded_by": "staff-ana",
            "actor_role": "staff",
        },
    )
    assert revoke.status_code == 200

    # Authorization is now blocked
    auth = client.post(
        f"/api/v1/communications/messages/{msg_id}/authorize",
        json={"authorized_by": "staff-ana", "actor_role": "staff"},
    )
    assert auth.status_code == 403
    assert "opted out" in auth.json()["detail"].lower()

    # Message status reflects blocked_opt_out
    msgs = client.get("/api/v1/communications/messages?status=blocked_opt_out").json()
    assert len(msgs) == 1
    assert msgs[0]["message_id"] == msg_id


def test_provider_failure_safe_retry_and_bounce_handling(client: TestClient) -> None:
    template_id = _setup_approved_template(
        client,
        channel="email",
        purpose="distribution_update",
        body="Distribution update for {name}: {slot}",
    )
    _grant_consent(client, recipient_id="hh-retry", channel="email", purpose="distribution_update")

    # Transient failure destination ("fail" triggers 503 in default local transport)
    draft = client.post(
        "/api/v1/communications/messages",
        json={
            "recipient_id": "hh-retry",
            "destination": "fail-user@example.test",
            "template_id": template_id,
            "variables": {"name": "Taylor", "slot": "Fri 9am"},
            "idempotency_key": "idem-fail-1",
            "created_by": "staff-ana",
            "actor_role": "staff",
            "max_retries": 2,
        },
    )
    assert draft.status_code == 201
    msg_id = draft.json()["message_id"]

    # First attempt fails
    first_send = client.post(
        f"/api/v1/communications/messages/{msg_id}/authorize",
        json={"authorized_by": "staff-ana", "actor_role": "staff"},
    )
    assert first_send.status_code == 200
    assert first_send.json()["status"] == "failed"
    assert first_send.json()["attempt_count"] == 1

    # Switch provider to succeed on retry
    def _succeed_transport(msg: MessageRecord, env: DeliveryEnvironment) -> ProviderResult:
        return ProviderResult(success=True, provider_message_id="test-msg-retry-ok")

    communications_service.set_provider_transport(_succeed_transport)
    retried = client.post(
        f"/api/v1/communications/messages/{msg_id}/retry",
        json={"retried_by": "staff-ana", "actor_role": "staff"},
    )
    assert retried.status_code == 200
    assert retried.json()["status"] == "sent"
    assert retried.json()["attempt_count"] == 2

    # Bounced destination cannot be retried
    communications_service.reset()
    template_id = _setup_approved_template(
        client,
        channel="email",
        purpose="distribution_update",
        body="Update for {name}: {slot}",
    )
    _grant_consent(client, recipient_id="hh-bounce", channel="email", purpose="distribution_update")
    b_draft = client.post(
        "/api/v1/communications/messages",
        json={
            "recipient_id": "hh-bounce",
            "destination": "bounce@example.test",
            "template_id": template_id,
            "variables": {"name": "Casey", "slot": "Sat 11am"},
            "idempotency_key": "idem-bounce-1",
            "created_by": "staff-ana",
            "actor_role": "staff",
        },
    )
    b_id = b_draft.json()["message_id"]
    b_send = client.post(
        f"/api/v1/communications/messages/{b_id}/authorize",
        json={"authorized_by": "staff-ana", "actor_role": "staff"},
    )
    assert b_send.status_code == 200
    assert b_send.json()["status"] == "bounced"

    b_retry = client.post(
        f"/api/v1/communications/messages/{b_id}/retry",
        json={"retried_by": "staff-ana", "actor_role": "staff"},
    )
    assert b_retry.status_code == 409


def test_environment_separation_audit_and_ui(client: TestClient) -> None:
    template_id = _setup_approved_template(client, channel="email", purpose="intake_follow_up")
    _grant_consent(client, recipient_id="hh-env", channel="email", purpose="intake_follow_up")

    # Test environment rejects non-test email addresses
    non_test = client.post(
        "/api/v1/communications/messages",
        json={
            "recipient_id": "hh-env",
            "destination": "realperson@gmail.com",
            "template_id": template_id,
            "variables": {"name": "Pat", "slot": "Mon 10am"},
            "idempotency_key": "idem-env-test-1",
            "created_by": "staff-ana",
            "actor_role": "staff",
            "environment": "test",
        },
    )
    assert non_test.status_code == 400

    # Production environment blocked when production credentials are not configured
    prod_blocked = client.post(
        "/api/v1/communications/messages",
        json={
            "recipient_id": "hh-env",
            "destination": "realperson@gmail.com",
            "template_id": template_id,
            "variables": {"name": "Pat", "slot": "Mon 10am"},
            "idempotency_key": "idem-env-prod-1",
            "created_by": "staff-ana",
            "actor_role": "staff",
            "environment": "production",
        },
    )
    assert prod_blocked.status_code == 503

    # Audit trail records events
    audit = client.get("/api/v1/communications/audit").json()
    event_types = {entry["event_type"] for entry in audit}
    assert "consent_granted" in event_types
    assert "template_approved" in event_types

    # UI renders with civic pantry layout and security headers
    ui_resp = client.get("/ui/communications")
    assert ui_resp.status_code == 200
    assert "PR 1.12" in ui_resp.text
    assert "Consent Register" in ui_resp.text
    assert ui_resp.headers["X-Frame-Options"] == "DENY"
