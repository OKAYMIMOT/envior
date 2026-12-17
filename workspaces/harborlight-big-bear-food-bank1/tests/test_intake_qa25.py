"""Regression and unit tests for PR QA-25 — Household and Walk-In Intake Improvements."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import intake_store

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_store() -> None:
    intake_store.reset()


def test_health_and_ui_routes() -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/health").json()["module"] == "intake-qa-25"

    for path in ("/intake", "/ui/intake"):
        res = client.get(path)
        assert res.status_code == 200
        assert "No government ID or documentation is required" in res.text
        assert "Walk-In Intake" in res.text


def test_walk_in_intake_minimal_pii_no_id_required() -> None:
    """Staff can process a walk-in household with only name and household_size (no ID)."""
    res = client.post(
        "/api/v1/intake/walk-in",
        json={
            "primary_contact_name": "Maria Lopez",
            "household_size": 4,
            "adults_count": 2,
            "children_count": 2,
            "zip_code": "92315",
            "consent": {
                "contact_consent": True,
                "preferred_contact": "in_person",
                "sms_opt_in": False,
                "email_opt_in": False,
                "data_sharing_consent": False,
            },
            "notes": "Walk-in morning distribution",
        },
    )
    assert res.status_code == 201
    data = res.json()
    assert data["household"]["primary_contact_name"] == "Maria Lopez"
    assert data["household"]["household_size"] == 4
    assert data["household"]["consent"]["preferred_contact"] == "in_person"
    assert data["intake_request"]["intake_method"] == "walk_in"
    assert data["intake_request"]["status"] == "pending_review"
    assert data["intake_request"]["household_size_at_intake"] == 4
    assert len(data["intake_request"]["history"]) == 1


def test_other_confirmed_intake_methods_and_request_history() -> None:
    hh = client.post(
        "/api/v1/households",
        json={"primary_contact_name": "Carlos Rivera", "household_size": 3, "phone": "909-555-0142"},
    ).json()

    for method in ("appointment", "phone", "referral", "online"):
        r = client.post(
            "/api/v1/intake/requests",
            json={
                "household_id": hh["id"],
                "intake_method": method,
                "notes": f"Intake via {method}",
            },
        )
        assert r.status_code == 201
        assert r.json()["intake_method"] == method
        assert r.json()["status"] == "submitted"

    history = client.get(f"/api/v1/households/{hh['id']}/requests")
    assert history.status_code == 200
    assert len(history.json()) == 4


def test_household_lookup_and_duplicate_detection() -> None:
    created = client.post(
        "/api/v1/households",
        json={
            "primary_contact_name": "Elena Martinez",
            "household_size": 2,
            "phone": "(909) 555-0199",
            "email": "elena@example.org",
            "zip_code": "92314",
        },
    )
    assert created.status_code == 201

    # Lookup by phone digits, name, and zip
    assert len(client.get("/api/v1/households?q=5550199").json()) == 1
    assert len(client.get("/api/v1/households?q=Elena").json()) == 1
    assert len(client.get("/api/v1/households?zip_code=92314").json()) == 1

    # Duplicate check endpoint
    dup_check = client.post(
        "/api/v1/households/check-duplicates",
        json={"primary_contact_name": "Elena Martinez", "phone": "9095550199", "zip_code": "92314"},
    )
    assert dup_check.status_code == 200
    assert dup_check.json()["has_duplicates"] is True
    assert "exact_phone_match" in dup_check.json()["matches"][0]["match_reasons"]

    # Creating duplicate blocked with 409 unless allow_duplicate=True
    conflict = client.post(
        "/api/v1/households",
        json={"primary_contact_name": "Elena Martinez", "household_size": 2, "phone": "909-555-0199"},
    )
    assert conflict.status_code == 409

    allowed = client.post(
        "/api/v1/households",
        json={
            "primary_contact_name": "Elena Martinez",
            "household_size": 2,
            "phone": "909-555-0199",
            "allow_duplicate": True,
        },
    )
    assert allowed.status_code == 201


def test_staff_review_missing_info_and_record_correction() -> None:
    wi = client.post(
        "/api/v1/intake/walk-in",
        json={"primary_contact_name": "Samir Patel", "household_size": 5, "zip_code": "92315"},
    ).json()
    hh_id = wi["household"]["id"]
    req_id = wi["intake_request"]["id"]

    # Request missing info
    mi = client.post(
        f"/api/v1/intake/requests/{req_id}/request-info",
        json={
            "missing_fields": ["dietary_notes"],
            "note": "Confirm allergy or dietary restrictions",
            "requested_by": "reviewer-ana",
        },
    )
    assert mi.status_code == 200
    assert mi.json()["status"] == "needs_info"
    assert mi.json()["missing_info_fields"] == ["dietary_notes"]

    # Correct household record with audit trail
    corr = client.patch(
        f"/api/v1/households/{hh_id}/correct",
        json={
            "household_size": 6,
            "dietary_notes": "Nut-free",
            "reason": "Household confirmed newborn and nut allergy",
            "corrected_by": "reviewer-ana",
        },
    )
    assert corr.status_code == 200
    corr_data = corr.json()
    assert corr_data["household_size"] == 6
    assert corr_data["dietary_notes"] == "Nut-free"
    assert len(corr_data["correction_history"]) == 2

    # Resolve missing info
    res_info = client.post(
        f"/api/v1/intake/requests/{req_id}/resolve-info",
        json={"resolution_note": "Dietary notes updated", "resolved_by": "reviewer-ana"},
    )
    assert res_info.status_code == 200
    assert res_info.json()["status"] == "pending_review"
    assert res_info.json()["missing_info_fields"] == []

    # Staff approves intake
    approved = client.post(
        f"/api/v1/intake/requests/{req_id}/review",
        json={
            "decision": "approved",
            "reviewer": "reviewer-ana",
            "review_notes": "Approved for distribution",
        },
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["staff_reviewer"] == "reviewer-ana"
    assert len(approved.json()["history"]) == 4


def test_household_member_count_validation() -> None:
    res = client.post(
        "/api/v1/households",
        json={
            "primary_contact_name": "Invalid Counts",
            "household_size": 2,
            "adults_count": 2,
            "children_count": 1,
        },
    )
    assert res.status_code == 422
