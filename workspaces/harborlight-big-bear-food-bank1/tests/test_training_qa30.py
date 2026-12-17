"""Tests for PR QA-30 — Staff and Volunteer Training Management."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.training_service import training_service


@pytest.fixture(autouse=True)
def reset_training_store() -> None:
    training_service.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _create_person(
    client: TestClient,
    *,
    name: str = "Jordan Lee",
    person_type: str = "volunteer",
    role: str = "distribution_volunteer",
    email: str = "jordan@example.org",
    phone: str = "555-0199",
    emergency_contact: str = "Casey Lee 555-0100",
) -> dict:
    resp = client.post(
        "/api/v1/training/personnel",
        json={
            "display_name": name,
            "person_type": person_type,
            "role": role,
            "email": email,
            "phone": phone,
            "emergency_contact": emergency_contact,
        },
    )
    assert resp.status_code == 201
    return resp.json()


def test_privacy_minimization_excludes_personal_info(client: TestClient) -> None:
    created = _create_person(client)
    for forbidden in ("email", "phone", "emergency_contact"):
        assert forbidden not in created

    list_resp = client.get("/api/v1/training/personnel")
    assert list_resp.status_code == 200
    rows = list_resp.json()
    assert len(rows) == 1
    for forbidden in ("email", "phone", "emergency_contact"):
        assert forbidden not in rows[0]

    readiness = client.get(f"/api/v1/training/personnel/{created['person_id']}/readiness")
    assert readiness.status_code == 200
    body = readiness.json()
    for forbidden in ("email", "phone", "emergency_contact"):
        assert forbidden not in body["person"]
    assert body["is_ready"] is False
    assert "orientation" in body["missing_categories"]
    assert "food_safety" in body["missing_categories"]


def test_training_records_certifications_and_readiness(client: TestClient) -> None:
    person = _create_person(client, role="distribution_volunteer")
    pid = person["person_id"]

    # Add orientation (no expiration)
    r1 = client.post(
        "/api/v1/training/records",
        json={
            "person_id": pid,
            "title": "Pantry Orientation",
            "category": "orientation",
            "completion_date": "2026-01-10",
        },
    )
    assert r1.status_code == 201
    assert r1.json()["status"] == "no_expiration"

    # Add food safety certification (valid through 2027-06-01)
    c1 = client.post(
        "/api/v1/training/certifications",
        json={
            "person_id": pid,
            "name": "California Food Handler Card",
            "issuer": "San Bernardino County",
            "certificate_number": "SB-2026-991",
            "issued_date": "2026-01-15",
            "expiration_date": "2027-06-01",
            "category": "food_safety",
        },
    )
    assert c1.status_code == 201
    assert c1.json()["certificate_number"] == "SB-2026-991"

    # Invalid expiration before completion should fail
    bad = client.post(
        "/api/v1/training/records",
        json={
            "person_id": pid,
            "title": "Bad Dates",
            "category": "other",
            "completion_date": "2026-05-10",
            "expiration_date": "2026-05-01",
        },
    )
    assert bad.status_code == 400

    readiness = client.get(
        f"/api/v1/training/personnel/{pid}/readiness",
        params={"as_of": "2026-06-01"},
    )
    assert readiness.status_code == 200
    data = readiness.json()
    assert data["is_ready"] is True
    assert data["missing_categories"] == []
    assert len(data["training_records"]) == 1
    assert len(data["certifications"]) == 1


def test_document_upload_authorization_and_sanitization(client: TestClient) -> None:
    person = _create_person(client)
    rec = client.post(
        "/api/v1/training/records",
        json={
            "person_id": person["person_id"],
            "title": "Civil Rights Annual",
            "category": "civil_rights",
            "completion_date": "2026-02-01",
            "expiration_date": "2027-02-01",
        },
    ).json()

    # Unauthorized volunteer cannot upload
    denied = client.post(
        f"/api/v1/training/records/{rec['record_id']}/documents",
        headers={"X-Actor-Role": "volunteer"},
        json={
            "filename": "cert.pdf",
            "content_type": "application/pdf",
            "size_bytes": 1024,
        },
    )
    assert denied.status_code == 403

    # Authorized staff upload succeeds and strips path traversal
    ok = client.post(
        f"/api/v1/training/records/{rec['record_id']}/documents",
        headers={"X-Actor-Role": "staff", "X-Actor-Id": "coord-01"},
        json={
            "filename": "../../secret/cert_2026.pdf",
            "content_type": "application/pdf",
            "size_bytes": 2048,
            "description": "Signed acknowledgment",
        },
    )
    assert ok.status_code == 201
    doc = ok.json()
    assert doc["filename"] == "cert_2026.pdf"
    assert doc["uploaded_by"] == "coord-01"

    # Unsupported content type rejected
    bad_type = client.post(
        f"/api/v1/training/records/{rec['record_id']}/documents",
        headers={"X-Actor-Role": "admin"},
        json={
            "filename": "script.exe",
            "content_type": "application/x-msdownload",
            "size_bytes": 512,
        },
    )
    assert bad_type.status_code == 400


def test_shifts_assignments_attendance_and_volunteer_hours(client: TestClient) -> None:
    p1 = _create_person(client, name="Samira Patel", role="intake_volunteer")
    p2 = _create_person(client, name="Devon Brooks", role="intake_volunteer")

    shift_resp = client.post(
        "/api/v1/training/shifts",
        json={
            "title": "Thursday Morning Pantry",
            "site_name": "Big Bear Main Pantry",
            "shift_date": "2026-06-18",
            "start_time": "08:30",
            "end_time": "12:00",
            "required_role": "intake_volunteer",
            "capacity": 1,
        },
    )
    assert shift_resp.status_code == 201
    shift_id = shift_resp.json()["shift_id"]

    # Assign p1
    asg1 = client.post(
        "/api/v1/training/assignments",
        json={"shift_id": shift_id, "person_id": p1["person_id"], "station": "Check-In Desk"},
    )
    assert asg1.status_code == 201

    # Capacity reached -> assigning p2 fails
    asg2 = client.post(
        "/api/v1/training/assignments",
        json={"shift_id": shift_id, "person_id": p2["person_id"], "station": "Check-In Desk"},
    )
    assert asg2.status_code == 400

    # Attendance check-in and check-out (3.5 hours)
    ci = client.post(
        "/api/v1/training/attendance/check-in",
        json={
            "shift_id": shift_id,
            "person_id": p1["person_id"],
            "check_in_time": datetime(2026, 6, 18, 8, 30, tzinfo=timezone.utc).isoformat(),
        },
    )
    assert ci.status_code == 201
    att_id = ci.json()["attendance_id"]

    co = client.post(
        f"/api/v1/training/attendance/{att_id}/check-out",
        json={
            "check_out_time": datetime(2026, 6, 18, 12, 0, tzinfo=timezone.utc).isoformat(),
            "status": "completed",
        },
    )
    assert co.status_code == 200
    assert co.json()["hours_logged"] == 3.5

    hours_resp = client.get("/api/v1/training/hours", params={"person_id": p1["person_id"]})
    assert hours_resp.status_code == 200
    summary = hours_resp.json()
    assert len(summary) == 1
    assert summary[0]["completed_shifts"] == 1
    assert summary[0]["total_hours"] == 3.5


def test_reminders_and_admin_report(client: TestClient) -> None:
    p1 = _create_person(client, name="Taylor Kim", person_type="staff", role="food_safety_lead")
    pid = p1["person_id"]

    # Expired food safety record
    client.post(
        "/api/v1/training/records",
        json={
            "person_id": pid,
            "title": "Food Safety 2025",
            "category": "food_safety",
            "completion_date": "2025-01-01",
            "expiration_date": "2026-01-01",
        },
    )
    # Expiring soon orientation record (within 30 days of 2026-06-01)
    client.post(
        "/api/v1/training/records",
        json={
            "person_id": pid,
            "title": "Annual Orientation",
            "category": "orientation",
            "completion_date": "2025-06-15",
            "expiration_date": "2026-06-15",
        },
    )

    rem_resp = client.get(
        "/api/v1/training/reminders",
        params={"as_of": "2026-06-01", "expiring_within_days": 30},
    )
    assert rem_resp.status_code == 200
    reminders = rem_resp.json()
    types = {r["reminder_type"] for r in reminders}
    assert "expired" in types
    assert "expiring_soon" in types
    assert "missing_required" in types

    # Staff role denied admin report
    denied = client.get(
        "/api/v1/training/reports/admin",
        headers={"X-Actor-Role": "staff"},
    )
    assert denied.status_code == 403

    # Admin role succeeds and preserves privacy minimization
    report_resp = client.get(
        "/api/v1/training/reports/admin",
        params={"as_of": "2026-06-01"},
        headers={"X-Actor-Role": "admin"},
    )
    assert report_resp.status_code == 200
    report = report_resp.json()
    assert report["total_personnel"] == 1
    assert report["active_staff"] == 1
    assert report["expired_records_count"] == 1
    assert report["expiring_soon_count"] == 1
    for forbidden in ("email", "phone", "emergency_contact"):
        assert forbidden not in report["personnel_status"][0]


def test_training_ui_routes_render(client: TestClient) -> None:
    for path in ("/training", "/ui/training"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "PR QA-30" in resp.text
        assert "Privacy-Minimized" in resp.text
