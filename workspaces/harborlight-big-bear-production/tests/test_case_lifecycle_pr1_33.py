"""Unit and API tests for PR 1.33 — PR 05 Assessment, assignment, and case lifecycle."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.case_lifecycle import (
    ALLOWED_TRANSITIONS,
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


def _create_case(
    household_ref: str = "HH-BB-3301",
    priority: str = PriorityLevel.NORMAL.value,
    due_at: str | None = None,
) -> dict:
    payload = {
        "household_ref": household_ref,
        "request_category": "weekly_pantry_box",
        "priority": priority,
        "summary": "Fictional household for PR 1.33 case lifecycle verification.",
        "actor_id": "intake-staff-1",
        "actor_role": ActorRole.INTAKE_STAFF.value,
    }
    if due_at is not None:
        payload["due_at"] = due_at
    resp = client.post("/api/v1/cases", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_state_transition_graph_doc_matches_code() -> None:
    doc_path = Path(__file__).resolve().parents[1] / "docs" / "CASE_LIFECYCLE_STATE_MACHINE.md"
    assert doc_path.exists(), "docs/CASE_LIFECYCLE_STATE_MACHINE.md must exist"
    content = doc_path.read_text(encoding="utf-8")
    for status in ALLOWED_TRANSITIONS:
        assert status.value in content


def test_dedicated_assignment_reassignment_and_audit_trail() -> None:
    created = _create_case(household_ref="HH-BB-ASSIGN-1")
    case_id = created["case_id"]
    scheduled_time = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    # Assign case to case worker
    resp = client.post(
        f"/api/v1/cases/{case_id}/assign",
        json={
            "assigned_to": "cw-maria",
            "actor_id": "sup-alex",
            "actor_role": "supervisor",
            "reason": "Assigning to Maria for Big Bear Tuesday intake review",
            "scheduled_at": scheduled_time,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["assigned_to"] == "cw-maria"
    assert data["status"] == CaseStatus.RECEIVED.value
    assert data["scheduled_at"] is not None

    # Reassign to another case worker
    resp2 = client.post(
        f"/api/v1/cases/{case_id}/assign",
        json={
            "assigned_to": "cw-devon",
            "actor_id": "dir-sam",
            "actor_role": "director",
            "reason": "Reassigning due to staff shift change",
        },
    )
    assert resp2.status_code == 200, resp2.text
    assert resp2.json()["assigned_to"] == "cw-devon"

    # Verify audit trail recorded actor, role, reason, and field diffs
    hist = client.get(f"/api/v1/cases/{case_id}/history").json()
    assert len(hist) == 3  # create + assign + reassign
    assert hist[1]["actor_id"] == "sup-alex"
    assert hist[1]["actor_role"] == "supervisor"
    assert hist[1]["changes"]["assigned_to"] == {"from": None, "to": "cw-maria"}
    assert hist[2]["changes"]["assigned_to"] == {"from": "cw-maria", "to": "cw-devon"}


def test_assignment_role_and_closed_case_guardrails() -> None:
    created = _create_case(household_ref="HH-BB-ASSIGN-2")
    case_id = created["case_id"]

    # AI agent blocked from assigning
    ai_resp = client.post(
        f"/api/v1/cases/{case_id}/assign",
        json={
            "assigned_to": "cw-1",
            "actor_id": "ai-assistant",
            "actor_role": "ai_agent",
            "reason": "Autonomous assignment attempt",
        },
    )
    assert ai_resp.status_code == 403
    assert "advisory only" in ai_resp.json()["detail"].lower()

    # Volunteer blocked from assigning
    vol_resp = client.post(
        f"/api/v1/cases/{case_id}/assign",
        json={
            "assigned_to": "cw-1",
            "actor_id": "vol-1",
            "actor_role": "volunteer",
            "reason": "Volunteer assignment attempt",
        },
    )
    assert vol_resp.status_code == 403

    # Close the case, then verify assignment is rejected
    close_resp = client.post(
        f"/api/v1/cases/{case_id}/transition",
        json={
            "target_status": "closed",
            "actor_id": "sup-1",
            "actor_role": "supervisor",
            "reason": "Duplicate request closed",
        },
    )
    assert close_resp.status_code == 200

    closed_assign = client.post(
        f"/api/v1/cases/{case_id}/assign",
        json={
            "assigned_to": "cw-1",
            "actor_id": "sup-1",
            "actor_role": "supervisor",
            "reason": "Assigning closed case",
        },
    )
    assert closed_assign.status_code == 400
    assert "closed" in closed_assign.json()["detail"].lower()


def test_ai_advisory_attachment_and_human_review_workflow() -> None:
    created = _create_case(household_ref="HH-BB-AI-33")
    case_id = created["case_id"]

    # Attach AI advisory note
    adv_resp = client.post(
        f"/api/v1/cases/{case_id}/ai-advisory",
        json={
            "model_name": "gemini-advisory",
            "summary": "Household notes mention infant formula need; suggest urgent review.",
            "suggested_priority": "urgent",
            "suggested_eligibility": "approved",
            "missing_info_hints": ["Confirm household size"],
        },
    )
    assert adv_resp.status_code == 201, adv_resp.text
    advisory = adv_resp.json()
    advisory_id = advisory["advisory_id"]
    assert advisory["advisory_only"] is True
    assert advisory["human_reviewed"] is False

    # Case status, priority, and eligibility remain unchanged by AI advisory
    case_after_ai = client.get(f"/api/v1/cases/{case_id}").json()
    assert case_after_ai["status"] == CaseStatus.RECEIVED.value
    assert case_after_ai["priority"] == PriorityLevel.NORMAL.value
    assert case_after_ai["eligibility_decision"] == EligibilityDecision.PENDING.value

    # AI cannot self-review its advisory
    ai_review = client.post(
        f"/api/v1/cases/{case_id}/ai-advisory/{advisory_id}/review",
        json={
            "actor_id": "ai-bot",
            "actor_role": "ai_agent",
            "reason": "Self-review attempt",
        },
    )
    assert ai_review.status_code == 403

    # Human case worker reviews the advisory
    human_review = client.post(
        f"/api/v1/cases/{case_id}/ai-advisory/{advisory_id}/review",
        json={
            "actor_id": "cw-maria",
            "actor_role": "case_worker",
            "reason": "Reviewed AI summary; will verify formula need with household",
        },
    )
    assert human_review.status_code == 200, human_review.text
    reviewed = human_review.json()
    assert reviewed["human_reviewed"] is True
    assert reviewed["reviewed_by"] == "cw-maria"
    assert reviewed["reviewed_at"] is not None


def test_queue_summary_and_ui_queue_filtering() -> None:
    past_due = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    c_urgent = _create_case(household_ref="HH-BB-Q1", priority="urgent", due_at=past_due)
    c_waiting = _create_case(household_ref="HH-BB-Q2", priority="normal")

    # Assign c_waiting and move to information_needed
    client.post(
        f"/api/v1/cases/{c_waiting['case_id']}/transition",
        json={
            "target_status": "information_needed",
            "actor_id": "cw-1",
            "actor_role": "case_worker",
            "reason": "Waiting on address verification",
            "assigned_to": "cw-1",
        },
    )

    summary_resp = client.get("/api/v1/cases/queues/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary == {
        "active_total": 2,
        "unassigned": 1,
        "urgent": 1,
        "overdue": 1,
        "waiting": 1,
    }

    # Verify UI renders all cases and filtered queue views cleanly
    ui_all = client.get("/ui/cases")
    assert ui_all.status_code == 200
    assert c_urgent["case_id"] in ui_all.text
    assert c_waiting["case_id"] in ui_all.text

    ui_waiting = client.get("/ui/cases?queue=waiting")
    assert ui_waiting.status_code == 200
    assert "Filtered Queue: waiting" in ui_waiting.text
    assert c_waiting["case_id"] in ui_waiting.text
    assert c_urgent["case_id"] not in ui_waiting.text
