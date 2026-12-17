"""Tests for PR QA-33 — Communication and Notification Improvements."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.communication_models import ChannelType
from app.communication_service import ProviderResult, reset_communication_service
from app.main import create_app


class ScriptedMockProvider:
    """Mock provider that returns a scripted sequence of ProviderResult objects."""

    def __init__(self, results: list[ProviderResult]) -> None:
        self._results = list(results)
        self.calls: list[dict[str, str]] = []

    def send(
        self,
        *,
        channel: ChannelType,
        recipient_address: str,
        subject: str,
        body: str,
        sender_identity: str,
    ) -> ProviderResult:
        self.calls.append(
            {
                "channel": channel.value,
                "recipient_address": recipient_address,
                "subject": subject,
                "body": body,
                "sender_identity": sender_identity,
            }
        )
        if self._results:
            return self._results.pop(0)
        return ProviderResult(success=True, provider_message_id="mock-default-ok")


@pytest.fixture()
def client() -> TestClient:
    reset_communication_service()
    return TestClient(create_app())


def test_approved_email_workflow_with_template_and_test_mode(client: TestClient) -> None:
    # Configure recipient consent & email
    pref_res = client.put(
        "/api/v1/communications/preferences/hh-100",
        json={"email": "family@example.org", "email_consent": True},
        headers={"X-Role": "staff"},
    )
    assert pref_res.status_code == 200
    assert pref_res.json()["email_consent"] is True

    # Default email provider is approved & in test_mode=True
    send_res = client.post(
        "/api/v1/communications/send",
        json={
            "recipient_id": "hh-100",
            "channel": "email",
            "template_id": "distribution_reminder",
            "variables": {
                "name": "Maria",
                "date": "2026-12-20",
                "location": "Big Bear Community Center",
            },
        },
        headers={"X-Role": "staff"},
    )
    assert send_res.status_code == 201
    data = send_res.json()
    assert data["status"] == "test_sent"
    assert data["test_mode"] is True
    assert "Maria" in data["body"]
    assert "2026-12-20" in data["subject"]
    assert data["attempt_count"] == 1


def test_sms_requires_provider_approval_and_admin_role(client: TestClient) -> None:
    client.put(
        "/api/v1/communications/preferences/hh-200",
        json={"phone": "+19095550199", "sms_consent": True},
        headers={"X-Role": "staff"},
    )

    # SMS is unapproved by default
    blocked = client.post(
        "/api/v1/communications/send",
        json={
            "recipient_id": "hh-200",
            "channel": "sms",
            "template_id": "sms_pickup_alert",
            "variables": {"date": "2026-12-21"},
        },
        headers={"X-Role": "staff"},
    )
    assert blocked.status_code == 400
    assert "not approved" in blocked.json()["detail"].lower()

    # Non-admin cannot approve SMS provider
    denied = client.put(
        "/api/v1/communications/providers/sms",
        json={"approved": True, "enabled": True, "test_mode": False},
        headers={"X-Role": "staff"},
    )
    assert denied.status_code == 403

    # Admin approves and enables SMS
    approved = client.put(
        "/api/v1/communications/providers/sms",
        json={"approved": True, "enabled": True, "test_mode": False},
        headers={"X-Role": "admin"},
    )
    assert approved.status_code == 200
    assert approved.json()["approved"] is True

    # Now SMS succeeds via mock provider
    sent = client.post(
        "/api/v1/communications/send",
        json={
            "recipient_id": "hh-200",
            "channel": "sms",
            "template_id": "sms_pickup_alert",
            "variables": {"date": "2026-12-21"},
        },
        headers={"X-Role": "staff"},
    )
    assert sent.status_code == 201
    assert sent.json()["status"] == "sent"
    assert sent.json()["provider_message_id"].startswith("mock-sms-")


def test_internal_notification_and_acknowledgement(client: TestClient) -> None:
    send_res = client.post(
        "/api/v1/communications/send",
        json={
            "recipient_id": "staff-07",
            "channel": "internal",
            "template_id": "staff_operational_alert",
            "variables": {
                "topic": "Cold Storage Check",
                "staff_name": "Alex",
                "message": "Verify Walk-In Cooler #2 temperature log.",
            },
        },
        headers={"X-Role": "volunteer"},
    )
    assert send_res.status_code == 201
    msg = send_res.json()
    assert msg["status"] == "delivered"
    assert msg["acknowledged"] is False

    ack_res = client.post(
        f"/api/v1/communications/{msg['message_id']}/acknowledge",
        headers={"X-Role": "staff"},
    )
    assert ack_res.status_code == 200
    assert ack_res.json()["acknowledged"] is True
    assert ack_res.json()["acknowledged_at"] is not None


def test_consent_and_opt_out_suppression(client: TestClient) -> None:
    # Missing consent suppresses delivery
    suppressed = client.post(
        "/api/v1/communications/send",
        json={
            "recipient_id": "hh-300",
            "channel": "email",
            "subject": "Notice",
            "body": "Hello",
        },
        headers={"X-Role": "staff"},
    )
    assert suppressed.status_code == 201
    assert suppressed.json()["status"] == "suppressed"
    assert suppressed.json()["suppressed_reason"] == "missing_email_consent"

    # Grant consent, then opt out
    client.put(
        "/api/v1/communications/preferences/hh-300",
        json={"email": "optout@example.org", "email_consent": True},
        headers={"X-Role": "staff"},
    )
    opt_res = client.post(
        "/api/v1/communications/opt-out",
        json={"recipient_id": "hh-300", "channel": "email", "reason": "unsubscribe_link"},
        headers={"X-Role": "staff"},
    )
    assert opt_res.status_code == 200
    assert opt_res.json()["email_opted_out"] is True

    after_opt_out = client.post(
        "/api/v1/communications/send",
        json={
            "recipient_id": "hh-300",
            "channel": "email",
            "subject": "Follow-up",
            "body": "Should be suppressed",
        },
        headers={"X-Role": "staff"},
    )
    assert after_opt_out.status_code == 201
    assert after_opt_out.json()["status"] == "suppressed"
    assert after_opt_out.json()["suppressed_reason"] == "recipient_opted_out_email"


def test_provider_failure_handling_and_retry_recovery() -> None:
    mock_email = ScriptedMockProvider(
        [
            ProviderResult(success=False, error_code="SMTP_503", error_message="Temporary outage"),
            ProviderResult(success=True, provider_message_id="smtp-recovered-999"),
        ]
    )
    reset_communication_service(providers={ChannelType.EMAIL: mock_email})
    client = TestClient(create_app())

    # Disable test_mode on email so live mock provider is called
    client.put(
        "/api/v1/communications/providers/email",
        json={"test_mode": False, "max_retries": 2},
        headers={"X-Role": "admin"},
    )
    client.put(
        "/api/v1/communications/preferences/hh-400",
        json={"email": "recover@example.org", "email_consent": True},
        headers={"X-Role": "staff"},
    )

    first = client.post(
        "/api/v1/communications/send",
        json={
            "recipient_id": "hh-400",
            "channel": "email",
            "subject": "Box Ready",
            "body": "Your box is ready.",
        },
        headers={"X-Role": "staff"},
    )
    assert first.status_code == 201
    msg = first.json()
    assert msg["status"] == "failed"
    assert "SMTP_503" in msg["last_error"]
    assert msg["attempt_count"] == 1

    # Retry succeeds
    retried = client.post(
        f"/api/v1/communications/{msg['message_id']}/retry",
        headers={"X-Role": "staff"},
    )
    assert retried.status_code == 200
    recovered = retried.json()
    assert recovered["status"] == "sent"
    assert recovered["attempt_count"] == 2
    assert recovered["provider_message_id"] == "smtp-recovered-999"
    assert recovered["last_error"] is None
    assert len(mock_email.calls) == 2

    # Audit log records both failure and recovery
    audit = client.get(f"/api/v1/communications/audit?message_id={msg['message_id']}").json()
    actions = [entry["action"] for entry in audit]
    assert "message_failed" in actions
    assert "message_sent" in actions


def test_retry_exhaustion_and_rbac_enforcement() -> None:
    always_fail = ScriptedMockProvider(
        [
            ProviderResult(success=False, error_code="ERR_1", error_message="Down"),
            ProviderResult(success=False, error_code="ERR_2", error_message="Still down"),
        ]
    )
    reset_communication_service(providers={ChannelType.EMAIL: always_fail})
    client = TestClient(create_app())

    client.put(
        "/api/v1/communications/providers/email",
        json={"test_mode": False, "max_retries": 1},
        headers={"X-Role": "admin"},
    )
    client.put(
        "/api/v1/communications/preferences/hh-500",
        json={"email": "fail@example.org", "email_consent": True},
        headers={"X-Role": "staff"},
    )

    # Readonly cannot send
    forbidden = client.post(
        "/api/v1/communications/send",
        json={"recipient_id": "hh-500", "channel": "email", "body": "Blocked"},
        headers={"X-Role": "readonly"},
    )
    assert forbidden.status_code == 403

    sent = client.post(
        "/api/v1/communications/send",
        json={"recipient_id": "hh-500", "channel": "email", "body": "Attempt 1"},
        headers={"X-Role": "staff"},
    ).json()
    assert sent["status"] == "failed"

    # Retry #1 (allowed, max_retries=1)
    r1 = client.post(f"/api/v1/communications/{sent['message_id']}/retry", headers={"X-Role": "staff"})
    assert r1.status_code == 200
    assert r1.json()["status"] == "failed"

    # Retry #2 (exhausted)
    r2 = client.post(f"/api/v1/communications/{sent['message_id']}/retry", headers={"X-Role": "staff"})
    assert r2.status_code == 400
    assert "exhausted" in r2.json()["detail"].lower()


def test_template_creation_history_and_ui_routes(client: TestClient) -> None:
    tpl_res = client.post(
        "/api/v1/communications/templates",
        json={
            "template_id": "volunteer_shift",
            "name": "Volunteer Shift Reminder",
            "channel": "email",
            "subject_template": "Shift on {day}",
            "body_template": "Thanks {volunteer}, see you {day}.",
            "required_variables": ["volunteer", "day"],
        },
        headers={"X-Role": "staff"},
    )
    assert tpl_res.status_code == 201

    # Missing variable validation
    client.put(
        "/api/v1/communications/preferences/vol-1",
        json={"email": "vol@example.org", "email_consent": True},
        headers={"X-Role": "staff"},
    )
    bad = client.post(
        "/api/v1/communications/send",
        json={
            "recipient_id": "vol-1",
            "channel": "email",
            "template_id": "volunteer_shift",
            "variables": {"volunteer": "Sam"},
        },
        headers={"X-Role": "staff"},
    )
    assert bad.status_code == 400
    assert "missing required template variables" in bad.json()["detail"].lower()

    # History & UI routes
    hist = client.get("/api/v1/communications/history")
    assert hist.status_code == 200

    for ui_path in ("/communications", "/ui/communications"):
        ui_res = client.get(ui_path)
        assert ui_res.status_code == 200
        assert "Communication &amp; Notification Center" in ui_res.text
