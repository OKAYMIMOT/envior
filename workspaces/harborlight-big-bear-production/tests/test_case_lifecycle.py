"""Unit and API tests for PR 1.5 — 6.2 Assessment and case lifecycle."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.case_lifecycle import (
    ActorRole,
    CaseStatus,
    EligibilityDecision,
    PriorityLevel,
    case_service,
)
from app.main import app


@pytest.fixture(autouse=True)
def _reset_store() -> None:
    case_service.clear()


client = TestClient(app)


def _create_sample_case(
    household_ref: str = "HH-BB-001",
    priority: str = PriorityLevel.NORMAL.value,
    due_at: str | None = None,
) -> dict:
    payload = {
        "household_ref": household_ref,
        "request_category": "emergency_food_box",
        "priority": priority,
        "summary": "Fictional test household requesting weekly food package.",
        "actor_id": "staff-intake-1",
        "actor_role": ActorRole.INTAKE_STAFF.value,
    }
    if due_at is not None:
        payload["due_at"] = due_at
    resp = client.post("/api/v1/cases", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_health_and_ui_routes_mount_cleanly() -> None:
    assert client.get("/health").status_code == 200
    ui_resp = client.get("/ui/cases")
    assert ui_resp.status_code == 200
    assert "Assessment &amp; Case Lifecycle" in ui_resp.text
    assert "Human-in-the-Loop Policy" in ui_resp.text
    assert "Operational Queues" in ui_resp.text


def test_state_machine_spec_endpoint() -> None:
    resp = client.get("/api/v1/cases/state-machine")
    assert resp.status_code == 200
    data = resp.json()
    assert "received" in data["states"]
    assert "authorized_decision" in data["states"]
    assert "reopened" in data["states"]
    assert "ai_agent" not in data["role_permissions"]["authorized_decision"]
    assert "advisory" in data["ai_policy"].lower()


def test_full_case_lifecycle_and_audit_trail() -> None:
    created = _create_sample_case()
    case_id = created["case_id"]
    assert created["status"] == CaseStatus.RECEIVED.value
    assert len(created["history"]) == 1

    # received -> review
    r = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "review",
            "actor_id": "cw-1",
            "actor_role": "case_worker",
            "reason": "Begin initial review",
            "assigned_to": "cw-1",
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "review"
    assert r.json()["assigned_to"] == "cw-1"

    # review -> information_needed -> review
    r = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "information_needed",
            "actor_id": "cw-1",
            "actor_role": "case_worker",
            "reason": "Need dietary preference confirmation",
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "information_needed"

    r = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "review",
            "actor_id": "staff-intake-1",
            "actor_role": "intake_staff",
            "reason": "Household confirmed preferences",
        },
    )
    assert r.status_code == 200

    # review -> assessed
    r = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "assessed",
            "actor_id": "cw-1",
            "actor_role": "case_worker",
            "reason": "Assessment complete; meets pantry guidelines",
            "priority": "high",
        },
    )
    assert r.status_code == 200
    assert r.json()["priority"] == "high"

    # assessed -> authorized_decision (requires supervisor/director + explicit decision)
    r = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "authorized_decision",
            "actor_id": "sup-1",
            "actor_role": "supervisor",
            "reason": "Supervisor approved weekly family package",
            "eligibility_decision": EligibilityDecision.APPROVED.value,
        },
    )
    assert r.status_code == 200
    assert r.json()["eligibility_decision"] == "approved"

    # authorized_decision -> scheduled_assigned -> in_progress -> partially_fulfilled -> fulfilled -> closed -> reopened
    steps = [
        ("scheduled_assigned", "cw-1", "case_worker", "Scheduled for Tuesday pickup"),
        ("in_progress", "vol-1", "volunteer", "Household checked in at pantry"),
        ("partially_fulfilled", "vol-1", "volunteer", "Produce out of stock; dry goods provided"),
        ("fulfilled", "vol-1", "volunteer", "Remaining produce delivered"),
        ("closed", "cw-1", "case_worker", "Fulfillment verified and closed"),
        ("reopened", "dir-1", "director", "Follow-up request for next week"),
    ]
    for target, actor, role, reason in steps:
        r = client.post(
            f"/api/v1/cases/{case_id}/transition",
            json={
                "target_status": target,
                "actor_id": actor,
                "actor_role": role,
                "reason": reason,
            },
        )
        assert r.status_code == 200, f"Failed transitioning to {target}: {r.text}"
        assert r.json()["status"] == target

    # Verify complete audit history
    hist_resp = client.get(f"/api/v1/cases/{case_id}/history")
    assert hist_resp.status_code == 200
    history = hist_resp.json()
    assert len(history) == 12  # initial intake + 11 transitions
    assert history[0]["to_status"] == "received"
    assert history[-1]["to_status"] == "reopened"
    assert history[-1]["actor_id"] == "dir-1"
    assert history[-1]["actor_role"] == "director"


def test_invalid_transition_rejected() -> None:
    created = _create_sample_case()
    case_id = created["case_id"]

    # Cannot jump directly from received -> fulfilled
    resp = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "fulfilled",
            "actor_id": "dir-1",
            "actor_role": "director",
            "reason": "Skipping workflow steps",
        },
    )
    assert resp.status_code == 400
    assert "Invalid transition" in resp.json()["detail"]


def test_unauthorized_role_and_ai_agent_blocked() -> None:
    created = _create_sample_case()
    case_id = created["case_id"]

    # AI agent cannot create a case
    ai_create = client.post(
        "/api/v1/cases",
        json={
            "household_ref": "HH-AI-001",
            "summary": "AI attempt",
            "actor_id": "ai-bot",
            "actor_role": "ai_agent",
        },
    )
    assert ai_create.status_code == 403

    # AI agent cannot transition a case
    ai_trans = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "review",
            "actor_id": "ai-bot",
            "actor_role": "ai_agent",
            "reason": "Autonomous transition attempt",
        },
    )
    assert ai_trans.status_code == 403
    assert "advisory only" in ai_trans.json()["detail"].lower()

    # Move to assessed first
    client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "review",
            "actor_id": "cw-1",
            "actor_role": "case_worker",
            "reason": "Start review",
        },
    )
    client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "assessed",
            "actor_id": "cw-1",
            "actor_role": "case_worker",
            "reason": "Assessment done",
        },
    )

    # Case worker cannot make authorized_decision (requires supervisor/director)
    unauth = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "authorized_decision",
            "actor_id": "cw-1",
            "actor_role": "case_worker",
            "reason": "Attempting unauthorized approval",
            "eligibility_decision": "approved",
        },
    )
    assert unauth.status_code == 403

    # Supervisor must provide explicit eligibility_decision
    missing_decision = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "authorized_decision",
            "actor_id": "sup-1",
            "actor_role": "supervisor",
            "reason": "Missing explicit decision field",
        },
    )
    assert missing_decision.status_code == 400


def test_ai_advisory_is_non_mutating() -> None:
    created = _create_sample_case()
    case_id = created["case_id"]

    adv_resp = client.post(
        f"/api/v1/cases/{case_id}/ai-advisory",
        json={
            "model_name": "local-ollama-advisory",
            "summary": "Household may qualify for urgent support; verify family size.",
            "suggested_priority": "urgent",
            "suggested_eligibility": "approved",
            "missing_info_hints": ["Confirm household size"],
        },
    )
    assert adv_resp.status_code == 201
    advisory = adv_resp.json()
    assert advisory["advisory_only"] is True
    assert advisory["human_reviewed"] is False

    # Case status, priority, and eligibility must remain untouched
    case_after = client.get(f"/api/v1/cases/{case_id}").json()
    assert case_after["status"] == "received"
    assert case_after["priority"] == "normal"
    assert case_after["eligibility_decision"] == "pending"
    assert len(case_after["ai_advisories"]) == 1


def test_operational_queues() -> None:
    past_due = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    future_due = (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()

    c_urgent = _create_sample_case("HH-URG-1", priority="urgent", due_at=future_due)
    c_overdue = _create_sample_case("HH-OVR-1", priority="normal", due_at=past_due)
    c_waiting = _create_sample_case("HH-WAI-1", priority="normal", due_at=future_due)

    # Assign c_overdue and move c_waiting to information_needed
    client.post(
        f"/api/v1/cases/{c_overdue['case_id']}/transition",
        json={
            "target_status": "review",
            "actor_id": "cw-1",
            "actor_role": "case_worker",
            "reason": "Assigned to case worker",
            "assigned_to": "cw-1",
        },
    )
    client.post(
        f"/api/v1/cases/{c_waiting['case_id']}/transition",
        json={
            "target_status": "information_needed",
            "actor_id": "cw-1",
            "actor_role": "case_worker",
            "reason": "Waiting on household callback",
            "assigned_to": "cw-1",
        },
    )

    unassigned = client.get("/api/v1/cases/queues/unassigned").json()
    assert [c["case_id"] for c in unassigned] == [c_urgent["case_id"]]

    urgent = client.get("/api/v1/cases/queues/urgent").json()
    assert [c["case_id"] for c in urgent] == [c_urgent["case_id"]]

    overdue = client.get("/api/v1/cases/queues/overdue").json()
    assert [c["case_id"] for c in overdue] == [c_overdue["case_id"]]

    waiting = client.get("/api/v1/cases/queues/waiting").json()
    assert [c["case_id"] for c in waiting] == [c_waiting["case_id"]]
