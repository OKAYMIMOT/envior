"""Tests for PR 1.10 — 6.7 Volunteers: profiles, shifts, capacity, attendance, roster, privacy, and audit."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.volunteers import volunteer_service


@pytest.fixture(autouse=True)
def _reset_volunteers() -> None:
    volunteer_service.reset()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def _create_volunteer(
    client: TestClient,
    name: str = "Jordan Pine",
    phone: str = "555-0101",
    email: str = "jordan.pine@example.test",
    skills: list[str] | None = None,
) -> dict:
    resp = client.post(
        "/api/v1/volunteers",
        json={
            "display_name": name,
            "contact_phone": phone,
            "contact_email": email,
            "skills": skills or ["packing", "distribution"],
            "availability": ["Saturday AM", "Wednesday PM"],
            "training_completed": ["food-safety-basics"],
            "actor": "coord-maya",
            "actor_role": "coordinator",
        },
    )
    assert resp.status_code == 201
    return resp.json()


def _create_shift(
    client: TestClient,
    shift_date: str = "2026-12-19",
    title: str = "Saturday Distribution Morning",
    min_volunteers: int = 2,
    capacity: int = 2,
) -> dict:
    resp = client.post(
        "/api/v1/volunteers/shifts",
        json={
            "shift_date": shift_date,
            "start_time": "08:00",
            "end_time": "12:00",
            "title": title,
            "required_role": "distribution",
            "min_volunteers": min_volunteers,
            "capacity": capacity,
            "location": "Big Bear Main Pantry",
            "actor": "coord-maya",
            "actor_role": "coordinator",
        },
    )
    assert resp.status_code == 201
    return resp.json()


def test_volunteer_profile_privacy_and_role_restrictions(client: TestClient) -> None:
    # Non-privileged role cannot create volunteer profiles
    denied = client.post(
        "/api/v1/volunteers",
        json={
            "display_name": "Unauthorized Attempt",
            "contact_phone": "555-0199",
            "actor": "vol-1",
            "actor_role": "volunteer",
        },
    )
    assert denied.status_code == 403

    created = _create_volunteer(client, name="Alex Cedar", phone="555-0123", email="alex@example.test")
    vol_id = created["volunteer_id"]

    # Viewer / staff sees redacted contact details
    viewer_resp = client.get(f"/api/v1/volunteers/{vol_id}?viewer_role=staff")
    assert viewer_resp.status_code == 200
    viewer_data = viewer_resp.json()
    assert viewer_data["contact_redacted"] is True
    assert viewer_data["contact_phone"] is None
    assert viewer_data["contact_email"] is None

    # Coordinator sees minimal contact details
    coord_resp = client.get(f"/api/v1/volunteers/{vol_id}?viewer_role=coordinator")
    assert coord_resp.status_code == 200
    coord_data = coord_resp.json()
    assert coord_data["contact_redacted"] is False
    assert coord_data["contact_phone"] == "555-0123"
    assert coord_data["contact_email"] == "alex@example.test"


def test_shift_capacity_duplicate_assignment_and_cancellation(client: TestClient) -> None:
    v1 = _create_volunteer(client, name="Sam Summit")
    v2 = _create_volunteer(client, name="Taylor Ridge")
    v3 = _create_volunteer(client, name="Casey Lake")

    # Invalid shift: min_volunteers > capacity
    bad_shift = client.post(
        "/api/v1/volunteers/shifts",
        json={
            "shift_date": "2026-12-19",
            "start_time": "09:00",
            "end_time": "12:00",
            "title": "Invalid Shift",
            "min_volunteers": 5,
            "capacity": 2,
            "actor": "coord-maya",
            "actor_role": "coordinator",
        },
    )
    assert bad_shift.status_code == 422

    shift = _create_shift(client, min_volunteers=2, capacity=2)
    shift_id = shift["shift_id"]

    # Assign v1
    a1 = client.post(
        f"/api/v1/volunteers/shifts/{shift_id}/assignments",
        json={"volunteer_id": v1["volunteer_id"], "actor": "coord-maya", "actor_role": "coordinator"},
    )
    assert a1.status_code == 201

    # Duplicate assignment of v1 blocked
    dup = client.post(
        f"/api/v1/volunteers/shifts/{shift_id}/assignments",
        json={"volunteer_id": v1["volunteer_id"], "actor": "coord-maya", "actor_role": "coordinator"},
    )
    assert dup.status_code == 409

    # Assign v2 (reaches capacity 2/2)
    a2 = client.post(
        f"/api/v1/volunteers/shifts/{shift_id}/assignments",
        json={"volunteer_id": v2["volunteer_id"], "actor": "coord-maya", "actor_role": "coordinator"},
    )
    assert a2.status_code == 201

    # Capacity exceeded for v3
    full = client.post(
        f"/api/v1/volunteers/shifts/{shift_id}/assignments",
        json={"volunteer_id": v3["volunteer_id"], "actor": "coord-maya", "actor_role": "coordinator"},
    )
    assert full.status_code == 409

    # Cancel a2 -> frees capacity for v3
    cancel = client.post(
        f"/api/v1/volunteers/assignments/{a2.json()['assignment_id']}/cancel",
        json={"actor": "coord-maya", "actor_role": "coordinator", "reason": "Schedule conflict"},
    )
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"

    a3 = client.post(
        f"/api/v1/volunteers/shifts/{shift_id}/assignments",
        json={"volunteer_id": v3["volunteer_id"], "actor": "coord-maya", "actor_role": "coordinator"},
    )
    assert a3.status_code == 201


def test_attendance_hours_roster_understaffed_warning_and_audit(client: TestClient) -> None:
    v1 = _create_volunteer(client, name="Morgan Trail")
    shift = _create_shift(client, shift_date="2026-12-20", min_volunteers=2, capacity=3)
    shift_id = shift["shift_id"]

    asgn = client.post(
        f"/api/v1/volunteers/shifts/{shift_id}/assignments",
        json={"volunteer_id": v1["volunteer_id"], "actor": "coord-maya", "actor_role": "coordinator"},
    ).json()
    asgn_id = asgn["assignment_id"]

    # Roster shows understaffed warning (1/2 minimum)
    roster = client.get("/api/v1/volunteers/roster?roster_date=2026-12-20")
    assert roster.status_code == 200
    roster_data = roster.json()
    assert roster_data["understaffed_count"] == 1
    assert roster_data["shifts"][0]["is_understaffed"] is True
    assert roster_data["shifts"][0]["staffing_gap"] == 1
    assert len(roster_data["understaffed_warnings"]) == 1

    # Check-in then complete with logged hours
    checkin = client.post(
        f"/api/v1/volunteers/assignments/{asgn_id}/attendance",
        json={"status": "checked_in", "actor": "coord-maya", "actor_role": "coordinator"},
    )
    assert checkin.status_code == 200
    assert checkin.json()["status"] == "checked_in"

    bad_complete = client.post(
        f"/api/v1/volunteers/assignments/{asgn_id}/attendance",
        json={"status": "completed", "hours_logged": 0, "actor": "coord-maya", "actor_role": "coordinator"},
    )
    assert bad_complete.status_code == 422

    complete = client.post(
        f"/api/v1/volunteers/assignments/{asgn_id}/attendance",
        json={"status": "completed", "hours_logged": 3.5, "actor": "coord-maya", "actor_role": "coordinator"},
    )
    assert complete.status_code == 200
    assert complete.json()["hours_logged"] == 3.5

    # Hours summary reconciles
    hours = client.get("/api/v1/volunteers/hours")
    assert hours.status_code == 200
    assert hours.json()[0]["total_hours"] == 3.5
    assert hours.json()[0]["completed_shifts"] == 1

    # Audit log captures lifecycle events
    audit = client.get("/api/v1/volunteers/audit")
    assert audit.status_code == 200
    actions = [e["action"] for e in audit.json()]
    assert "volunteer.created" in actions
    assert "shift.created" in actions
    assert "assignment.created" in actions
    assert "attendance.recorded" in actions


def test_volunteers_ui_renders_roster_warnings_and_redacts_contacts(client: TestClient) -> None:
    _create_volunteer(client, name="Riley Pine", phone="555-9999", email="riley.secret@example.test")
    _create_shift(client, shift_date="2026-12-21", title="Evening Packing", min_volunteers=2, capacity=4)

    ui_resp = client.get("/ui/volunteers?roster_date=2026-12-21")
    assert ui_resp.status_code == 200
    html = ui_resp.text
    assert "Harborlight Big Bear Food Pantry" in html
    assert "Understaffed Shift Warnings (1)" in html
    assert "Evening Packing" in html
    assert "Riley Pine" in html
    # Personal contact details must never appear in general UI
    assert "555-9999" not in html
    assert "riley.secret@example.test" not in html
