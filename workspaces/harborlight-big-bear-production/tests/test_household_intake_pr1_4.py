"""Unit and API tests for PR 1.4 — 6.1 Household and intake."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.store import store


@pytest.fixture(autouse=True)
def reset_store() -> None:
    store.reset()


client = TestClient(app)

STAFF_HEADERS = {
    "X-Tenant-Id": "big-bear-main",
    "X-Actor-Id": "staff-alice",
    "X-Actor-Role": "staff",
}

COORDINATOR_HEADERS = {
    "X-Tenant-Id": "big-bear-main",
    "X-Actor-Id": "coord-bob",
    "X-Actor-Role": "coordinator",
}

OTHER_TENANT_HEADERS = {
    "X-Tenant-Id": "other-pantry",
    "X-Actor-Id": "staff-zoe",
    "X-Actor-Role": "staff",
}


def test_health_and_privacy_notice() -> None:
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["pr"] == "PR 1.4"

    notice = client.get("/api/v1/public/privacy-notice")
    assert notice.status_code == 200
    body = notice.json()
    assert body["version"] == "2026.1"
    assert "advisory" in body["ai_advisory_notice"].lower()


def test_public_intake_non_enumeration_and_missing_info() -> None:
    payload = {
        "contact_name": "Jordan Pine",
        "household_size": 3,
        "zip_code": "92315",
        "phone": "555-0101",
        "preferred_language": "es",
        "urgency": "high",
        "privacy_acknowledged": True,
    }
    first = client.post("/api/v1/public/intake", json=payload, headers={"X-Client-Id": "pub-1"})
    second = client.post("/api/v1/public/intake", json=payload, headers={"X-Client-Id": "pub-1"})

    assert first.status_code == 201
    assert second.status_code == 201
    # Non-enumerating: both return opaque receipts with distinct reference codes
    assert first.json()["status"] == "received"
    assert second.json()["status"] == "received"
    assert first.json()["reference_code"] != second.json()["reference_code"]
    assert "duplicate" not in second.json()["message"].lower()

    # Missing contact method + zip puts private staff record into missing_info
    incomplete = client.post(
        "/api/v1/public/intake",
        json={
            "contact_name": "Alex Summit",
            "household_size": 1,
            "privacy_acknowledged": True,
        },
        headers={"X-Client-Id": "pub-2"},
    )
    assert incomplete.status_code == 201

    queue = client.get("/api/v1/intakes?source=public", headers=STAFF_HEADERS)
    assert queue.status_code == 200
    statuses = {item["public_contact_name"]: item["status"] for item in queue.json()}
    assert statuses["Jordan Pine"] == "received"
    assert statuses["Alex Summit"] == "missing_info"


def test_public_intake_honeypot_privacy_and_rate_limit() -> None:
    # Honeypot triggered
    bot = client.post(
        "/api/v1/public/intake",
        json={
            "contact_name": "Spam Bot",
            "privacy_acknowledged": True,
            "website": "https://spam.example",
        },
        headers={"X-Client-Id": "bot-1"},
    )
    assert bot.status_code == 400

    # Missing privacy acknowledgement
    no_ack = client.post(
        "/api/v1/public/intake",
        json={"contact_name": "No Ack", "privacy_acknowledged": False},
        headers={"X-Client-Id": "pub-ack"},
    )
    assert no_ack.status_code == 400

    # Rate limit (5 allowed per window, 6th returns 429)
    for _ in range(5):
        ok = client.post(
            "/api/v1/public/intake",
            json={"contact_name": "Rate User", "phone": "555-0199", "privacy_acknowledged": True},
            headers={"X-Client-Id": "rate-client"},
        )
        assert ok.status_code == 201

    blocked = client.post(
        "/api/v1/public/intake",
        json={"contact_name": "Rate User", "phone": "555-0199", "privacy_acknowledged": True},
        headers={"X-Client-Id": "rate-client"},
    )
    assert blocked.status_code == 429


def test_household_duplicate_warning_without_silent_merge_and_role_isolation() -> None:
    # Public role cannot create or search households
    unauth = client.get("/api/v1/households")
    assert unauth.status_code == 403

    first = client.post(
        "/api/v1/households",
        json={
            "primary_name": "Maria Bear",
            "household_size": 4,
            "zip_code": "92315",
            "phone": "(909) 555-0123",
            "contact_preferences": {"preferred_channel": "sms", "allow_sms": True},
            "accessibility": {"preferred_language": "es", "interpreter_needed": True},
        },
        headers=STAFF_HEADERS,
    )
    assert first.status_code == 201
    hh1_id = first.json()["household"]["id"]
    assert first.json()["duplicate_warnings"] == []

    # Second household with same phone triggers duplicate warning, no silent merge
    second = client.post(
        "/api/v1/households",
        json={
            "primary_name": "Maria B.",
            "household_size": 4,
            "zip_code": "92315",
            "phone": "909-555-0123",
        },
        headers=STAFF_HEADERS,
    )
    assert second.status_code == 201
    hh2_id = second.json()["household"]["id"]
    assert hh2_id != hh1_id
    warnings = second.json()["duplicate_warnings"]
    assert len(warnings) == 1
    assert warnings[0]["household_id"] == hh1_id
    assert "matching_phone" in warnings[0]["match_reasons"]

    # Tenant isolation: another tenant cannot see Big Bear households
    other_search = client.get("/api/v1/households?q=Maria", headers=OTHER_TENANT_HEADERS)
    assert other_search.status_code == 200
    assert other_search.json() == []
    assert client.get(f"/api/v1/households/{hh1_id}", headers=OTHER_TENANT_HEADERS).status_code == 404


def test_reviewed_merge_relinks_intakes_and_records_audit() -> None:
    hh1 = client.post(
        "/api/v1/households",
        json={"primary_name": "Sam Cedar", "household_size": 2, "phone": "555-0144"},
        headers=STAFF_HEADERS,
    ).json()["household"]
    hh2 = client.post(
        "/api/v1/households",
        json={"primary_name": "Samuel Cedar", "household_size": 2, "phone": "555-0144"},
        headers=STAFF_HEADERS,
    ).json()["household"]

    intake = client.post(
        "/api/v1/intakes",
        json={
            "household_id": hh2["id"],
            "category": "emergency_box",
            "urgency": "urgent",
            "save_as_draft": True,
        },
        headers=STAFF_HEADERS,
    )
    assert intake.status_code == 201
    intake_id = intake.json()["id"]
    assert intake.json()["status"] == "draft"

    # Resume draft and assign staff
    resumed = client.patch(
        f"/api/v1/intakes/{intake_id}",
        json={"status": "assigned", "assigned_to": "staff-alice", "reason": "Verified phone"},
        headers=STAFF_HEADERS,
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "assigned"

    # Staff cannot merge; coordinator requires confirm=True
    assert (
        client.post(
            "/api/v1/households/merge",
            json={
                "source_household_id": hh2["id"],
                "target_household_id": hh1["id"],
                "reason": "Confirmed duplicate record",
                "confirm": True,
            },
            headers=STAFF_HEADERS,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/households/merge",
            json={
                "source_household_id": hh2["id"],
                "target_household_id": hh1["id"],
                "reason": "Confirmed duplicate record",
                "confirm": False,
            },
            headers=COORDINATOR_HEADERS,
        ).status_code
        == 400
    )

    merged = client.post(
        "/api/v1/households/merge",
        json={
            "source_household_id": hh2["id"],
            "target_household_id": hh1["id"],
            "reason": "Confirmed duplicate record",
            "confirm": True,
        },
        headers=COORDINATOR_HEADERS,
    )
    assert merged.status_code == 200
    assert merged.json()["relinked_intake_count"] == 1

    # Intake is now linked to target household and included in export
    export = client.get(f"/api/v1/households/{hh1['id']}/export", headers=STAFF_HEADERS)
    assert export.status_code == 200
    assert len(export.json()["intake_history"]) == 1
    assert export.json()["intake_history"][0]["id"] == intake_id

    audit = client.get("/api/v1/audit", headers=COORDINATOR_HEADERS)
    assert audit.status_code == 200
    actions = [event["action"] for event in audit.json()]
    assert "household.merge" in actions
    assert "household.export" in actions


def test_ui_views_render() -> None:
    for path in ("/", "/ui"):
        res = client.get(path)
        assert res.status_code == 200
        assert "Harborlight Big Bear Food Pantry" in res.text
        assert "Big Bear Food Pantry Privacy Notice" in res.text
