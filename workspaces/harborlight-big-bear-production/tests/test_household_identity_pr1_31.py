"""Tests for PR 1.31 (PR 03) — Household identity, privacy-minimized records, and duplicate handling."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest

from app.household_identity import household_identity_service
from app.main import create_app


@pytest.fixture(autouse=True)
def reset_identity_service() -> None:
    household_identity_service.reset()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


STAFF_HEADERS = {
    "X-Tenant-Id": "big-bear-main",
    "X-Actor-Id": "staff-ana",
    "X-Actor-Role": "staff",
}

COORD_HEADERS = {
    "X-Tenant-Id": "big-bear-main",
    "X-Actor-Id": "coord-ben",
    "X-Actor-Role": "coordinator",
}

OTHER_TENANT_STAFF = {
    "X-Tenant-Id": "big-bear-east",
    "X-Actor-Id": "staff-east",
    "X-Actor-Role": "staff",
}


def test_policy_and_privacy_minimized_field_enforcement(client: TestClient) -> None:
    policy_resp = client.get("/api/v1/household-identity/policy")
    assert policy_resp.status_code == 200
    policy = policy_resp.json()
    assert policy["silent_merge_allowed"] is False
    assert "ssn" in policy["prohibited_fields"]
    assert "primary_name" in policy["approved_fields"]

    # Prohibited sensitive field must be rejected (extra="forbid")
    bad_resp = client.post(
        "/api/v1/household-identity/households",
        headers=STAFF_HEADERS,
        json={
            "primary_name": "Maria Lopez",
            "household_size": 3,
            "ssn": "123-45-6789",
        },
    )
    assert bad_resp.status_code == 422

    # Approved fields with contact preferences & language/accessibility succeed
    ok_resp = client.post(
        "/api/v1/household-identity/households",
        headers=STAFF_HEADERS,
        json={
            "primary_name": "Maria Lopez",
            "household_size": 3,
            "zip_code": "92315",
            "phone": "(909) 555-0142",
            "email": "maria@example.org",
            "contact_preferences": {
                "preferred_channel": "sms",
                "allow_sms": True,
                "best_time": "afternoons",
            },
            "accessibility": {
                "preferred_language": "es",
                "interpreter_needed": True,
                "mobility_assistance": True,
                "large_print_needed": True,
                "dietary_notes": "low sodium",
            },
        },
    )
    assert ok_resp.status_code == 201
    body = ok_resp.json()
    assert body["silent_merge_performed"] is False
    assert body["household"]["accessibility"]["preferred_language"] == "es"
    assert body["household"]["contact_preferences"]["preferred_channel"] == "sms"


def test_role_and_tenant_isolation_no_permission_bypass(client: TestClient) -> None:
    created = client.post(
        "/api/v1/household-identity/households",
        headers=STAFF_HEADERS,
        json={"primary_name": "Sam Rivera", "household_size": 2, "zip_code": "92315"},
    )
    assert created.status_code == 201
    hh_id = created.json()["household"]["id"]

    # Public and volunteer roles cannot search, create, or read PII
    for role in ("public", "volunteer"):
        headers = {"X-Tenant-Id": "big-bear-main", "X-Actor-Role": role}
        assert client.get("/api/v1/household-identity/households", headers=headers).status_code == 403
        assert client.get(f"/api/v1/household-identity/households/{hh_id}", headers=headers).status_code == 403
        assert (
            client.post(
                "/api/v1/household-identity/households",
                headers=headers,
                json={"primary_name": "Unauthorized", "household_size": 1},
            ).status_code
            == 403
        )

    # Another tenant cannot see or fetch the household
    other_search = client.get("/api/v1/household-identity/households", headers=OTHER_TENANT_STAFF)
    assert other_search.status_code == 200
    assert other_search.json() == []

    other_get = client.get(
        f"/api/v1/household-identity/households/{hh_id}",
        headers=OTHER_TENANT_STAFF,
    )
    assert other_get.status_code == 404


def test_duplicate_warnings_without_silent_merge_and_reviewed_merge_workflow(client: TestClient) -> None:
    first = client.post(
        "/api/v1/household-identity/households",
        headers=STAFF_HEADERS,
        json={
            "primary_name": "Jordan Lee",
            "household_size": 2,
            "zip_code": "92315",
            "phone": "909-555-0199",
        },
    ).json()["household"]

    # Pre-check detects duplicate
    dup_check = client.post(
        "/api/v1/household-identity/duplicates/check",
        headers=STAFF_HEADERS,
        json={"primary_name": "Jordan Lee", "zip_code": "92315", "phone": "(909) 555-0199"},
    )
    assert dup_check.status_code == 200
    warnings = dup_check.json()
    assert len(warnings) == 1
    assert warnings[0]["household_id"] == first["id"]
    assert warnings[0]["confidence"] == "high"
    assert "matching_phone" in warnings[0]["match_reasons"]

    # Creating a second record returns duplicate warning and NEVER silently merges
    second_resp = client.post(
        "/api/v1/household-identity/households",
        headers=STAFF_HEADERS,
        json={
            "primary_name": "Jordan Lee",
            "household_size": 2,
            "zip_code": "92315",
            "phone": "9095550199",
        },
    )
    assert second_resp.status_code == 201
    second_body = second_resp.json()
    assert second_body["silent_merge_performed"] is False
    assert len(second_body["duplicate_warnings"]) == 1
    second = second_body["household"]
    assert second["id"] != first["id"]

    # Staff proposes merge
    proposal_resp = client.post(
        "/api/v1/household-identity/merges/propose",
        headers=STAFF_HEADERS,
        json={
            "source_household_id": second["id"],
            "target_household_id": first["id"],
            "reason": "Duplicate intake created during walk-in rush",
        },
    )
    assert proposal_resp.status_code == 201
    proposal_id = proposal_resp.json()["id"]

    # Staff cannot self-approve merge
    staff_approve = client.post(
        f"/api/v1/household-identity/merges/{proposal_id}/review",
        headers=STAFF_HEADERS,
        json={"decision": "approve", "review_notes": "Trying to bypass", "confirm_explicit": True},
    )
    assert staff_approve.status_code == 403

    # Coordinator approval without confirm_explicit=True is rejected
    unconfirmed = client.post(
        f"/api/v1/household-identity/merges/{proposal_id}/review",
        headers=COORD_HEADERS,
        json={"decision": "approve", "review_notes": "Verified duplicate", "confirm_explicit": False},
    )
    assert unconfirmed.status_code == 400

    # Coordinator approves with explicit confirmation
    approved = client.post(
        f"/api/v1/household-identity/merges/{proposal_id}/review",
        headers=COORD_HEADERS,
        json={"decision": "approve", "review_notes": "Verified same household", "confirm_explicit": True},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    # Source is now marked merged and points to target
    src_after = client.get(
        f"/api/v1/household-identity/households/{second['id']}",
        headers=STAFF_HEADERS,
    ).json()
    assert src_after["status"] == "merged"
    assert src_after["merged_into_id"] == first["id"]


def test_reviewed_correction_export_retention_and_audit(client: TestClient) -> None:
    hh = client.post(
        "/api/v1/household-identity/households",
        headers=STAFF_HEADERS,
        json={
            "primary_name": "Elena Cruz",
            "household_size": 4,
            "zip_code": "92314",
            "phone": "909-555-0111",
        },
    ).json()["household"]
    hh_id = hh["id"]

    # Audited correction
    corrected = client.patch(
        f"/api/v1/household-identity/households/{hh_id}/correct",
        headers=STAFF_HEADERS,
        json={
            "household_size": 5,
            "correction_reason": "Updated household size after family verification",
        },
    )
    assert corrected.status_code == 200
    assert corrected.json()["household_size"] == 5

    # Export requires reviewer role
    assert (
        client.get(f"/api/v1/household-identity/households/{hh_id}/export", headers=STAFF_HEADERS).status_code
        == 403
    )
    exported = client.get(f"/api/v1/household-identity/households/{hh_id}/export", headers=COORD_HEADERS)
    assert exported.status_code == 200
    assert exported.json()["household"]["id"] == hh_id

    # Simulate inactivity beyond retention window and check retention candidates
    rec = household_identity_service._households[hh_id]
    household_identity_service._households[hh_id] = rec.model_copy(
        update={"last_activity_at": datetime.now(timezone.utc) - timedelta(days=400)}
    )
    candidates = client.get(
        "/api/v1/household-identity/retention/candidates",
        headers=COORD_HEADERS,
    )
    assert candidates.status_code == 200
    assert any(c["id"] == hh_id for c in candidates.json())

    # Anonymize under retention policy
    anon = client.post(
        f"/api/v1/household-identity/households/{hh_id}/retention-action",
        headers=COORD_HEADERS,
        json={
            "mode": "anonymize",
            "reason": "Retention window exceeded (365+ days inactive)",
            "confirm_explicit": True,
        },
    )
    assert anon.status_code == 200
    assert anon.json()["status"] == "anonymized"

    after_anon = client.get(
        f"/api/v1/household-identity/households/{hh_id}",
        headers=COORD_HEADERS,
    ).json()
    assert after_anon["primary_name"] == "REDACTED"
    assert after_anon["phone"] is None
    assert after_anon["zip_code"] == "92314"

    # Audit log contains created, corrected, exported, anonymize events
    audit = client.get("/api/v1/household-identity/audit", headers=COORD_HEADERS)
    assert audit.status_code == 200
    actions = {e["action"] for e in audit.json()}
    assert {
        "household_identity.created",
        "household_identity.corrected",
        "household_identity.exported",
        "household_identity.anonymize",
    }.issubset(actions)


def test_ui_household_identity_view_renders(client: TestClient) -> None:
    resp = client.get("/ui/household-identity")
    assert resp.status_code == 200
    assert "PR 1.31 (PR 03)" in resp.text
    assert "No Silent Merge" in resp.text
    assert "Privacy-Minimized Data Policy" in resp.text
