"""Unit and API tests for Daily Operations Brief & Exception Queue (PR 1.15 / Roadmap 7.3)."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.case_lifecycle import case_service
from app.daily_ops import daily_ops_service
from app.distribution import distribution_service
from app.food_safety import food_safety_service
from app.main import create_app
from app.volunteers import volunteer_service


def _reset_service(svc: object) -> None:
    if hasattr(svc, "reset"):
        svc.reset()
    elif hasattr(svc, "clear"):
        svc.clear()
    elif hasattr(svc, "_cases") and isinstance(svc._cases, dict):
        svc._cases.clear()


def _make_client() -> TestClient:
    daily_ops_service.reset()
    _reset_service(case_service)
    _reset_service(distribution_service)
    _reset_service(food_safety_service)
    _reset_service(volunteer_service)
    app = create_app()
    return TestClient(app)


def test_deterministic_daily_brief_aggregates_all_sources_with_links() -> None:
    client = _make_client()
    target_date = date(2026, 12, 16)
    target_iso = target_date.isoformat()

    # 1. Scheduled distribution session
    sess_resp = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Wednesday Morning Pantry",
            "date": target_iso,
            "window_start": "09:00",
            "window_end": "12:00",
            "capacity": 25,
            "allow_walk_ins": True,
        },
    )
    assert sess_resp.status_code == 201, sess_resp.text

    # 2. Urgent unassigned case
    case_resp = client.post(
        "/api/v1/cases",
        json={
            "household_ref": "hh-bigbear-101",
            "urgency": "urgent",
            "summary": "Emergency food box needed after snowstorm",
            "actor_id": "staff-1",
            "actor_role": "intake_staff",
        },
    )
    assert case_resp.status_code == 201, case_resp.text
    case_id = case_resp.json()["case_id"]

    # 3. Low-stock inventory item (available 2 <= min_threshold 10)
    inv_resp = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "OATS-1LB",
            "name": "Rolled Oats 1lb",
            "category": "grains",
            "unit": "bag",
            "location": "dry-pantry-a",
            "min_threshold": 10,
            "initial_quantity": 2,
            "actor_id": "staff-1",
        },
    )
    assert inv_resp.status_code == 201, inv_resp.text

    # 4. Near-expiry food-safety lot
    lot_resp = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "MILK-1GAL",
            "item_name": "Whole Milk 1 Gal",
            "batch_code": "LOT-BB-99",
            "quantity": 12,
            "unit": "gallon",
            "storage_location": "cooler-1",
            "expiration_date": (target_date + timedelta(days=2)).isoformat(),
            "received_by": "staff-1",
        },
    )
    assert lot_resp.status_code == 201, lot_resp.text

    # 5. Understaffed volunteer shift
    shift_resp = client.post(
        "/api/v1/volunteers/shifts",
        json={
            "title": "Morning Packing Crew",
            "shift_date": target_iso,
            "start_time": "08:30",
            "end_time": "11:30",
            "capacity": 6,
            "min_volunteers": 3,
            "actor": "coord-1",
            "actor_role": "coordinator",
        },
    )
    assert shift_resp.status_code == 201, shift_resp.text

    # 6. Failed outbound communication
    comm_resp = client.post(
        "/api/v1/daily-ops/failed-communications",
        json={
            "channel": "sms",
            "recipient_ref": "household:hh-bigbear-101",
            "reason": "Carrier unreachable",
            "actor": "staff-1",
            "actor_role": "staff",
        },
    )
    assert comm_resp.status_code == 201, comm_resp.text
    comm_id = comm_resp.json()["comm_id"]

    # Fetch deterministic daily brief
    brief_resp = client.get(
        "/api/v1/daily-ops/brief",
        params={"brief_date": target_iso, "include_ai_summary": "true"},
    )
    assert brief_resp.status_code == 200, brief_resp.text
    brief = brief_resp.json()

    assert brief["deterministic"] is True
    counts = brief["counts"]
    assert counts["scheduled_distributions"] == 1
    assert counts["urgent_unassigned_requests"] == 1
    assert counts["low_stock_items"] == 1
    assert counts["expiry_or_hold_lots"] == 1
    assert counts["volunteer_gaps"] == 1
    assert counts["failed_communications"] == 1
    assert counts["total_open_exceptions"] == 5

    # Every exception has an authorized source link and non-empty next_action
    for exc in brief["exceptions"]:
        assert exc["source"]["source_id"]
        assert exc["source"]["source_link"].startswith("/")
        assert exc["next_action"]
        assert exc["severity"] in {"critical", "high", "medium", "low"}

    # Verify failed comm source link resolves
    comm_get = client.get(f"/api/v1/daily-ops/failed-communications/{comm_id}")
    assert comm_get.status_code == 200
    assert comm_get.json()["recipient_ref"] == "household:hh-bigbear-101"

    # Advisory AI summary does not replace deterministic counts and references real sources
    ai = brief["ai_summary"]
    assert ai is not None
    assert ai["advisory_only"] is True
    assert ai["replaces_deterministic_counts"] is False
    assert case_id in ai["referenced_source_ids"]
    assert comm_id in ai["referenced_source_ids"]


def test_exception_assignment_status_lifecycle_and_audit() -> None:
    client = _make_client()
    target_iso = date(2026, 12, 16).isoformat()

    comm_resp = client.post(
        "/api/v1/daily-ops/failed-communications",
        json={
            "channel": "email",
            "recipient_ref": "household:hh-202",
            "reason": "Mailbox full",
            "actor": "coord-1",
            "actor_role": "coordinator",
        },
    )
    assert comm_resp.status_code == 201
    comm_id = comm_resp.json()["comm_id"]
    exc_id = f"exc:failed_comm:{comm_id}"

    # Unauthorized viewer cannot assign/update exception
    forbid_resp = client.patch(
        f"/api/v1/daily-ops/exceptions/{exc_id}",
        params={"brief_date": target_iso},
        json={
            "owner": "staff-2",
            "status": "in_progress",
            "actor": "viewer-1",
            "actor_role": "viewer",
        },
    )
    assert forbid_resp.status_code == 403

    # Authorized coordinator assigns owner and updates next_action
    upd_resp = client.patch(
        f"/api/v1/daily-ops/exceptions/{exc_id}",
        params={"brief_date": target_iso},
        json={
            "owner": "staff-2",
            "status": "in_progress",
            "next_action": "Call household during afternoon window",
            "actor": "coord-1",
            "actor_role": "coordinator",
        },
    )
    assert upd_resp.status_code == 200, upd_resp.text
    updated = upd_resp.json()
    assert updated["owner"] == "staff-2"
    assert updated["status"] == "in_progress"
    assert updated["next_action"] == "Call household during afternoon window"

    # Resolve exception and verify open count drops to 0
    res_resp = client.patch(
        f"/api/v1/daily-ops/exceptions/{exc_id}",
        params={"brief_date": target_iso},
        json={
            "status": "resolved",
            "resolution_note": "Reached household by phone and confirmed pickup.",
            "actor": "staff-2",
            "actor_role": "staff",
        },
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["status"] == "resolved"

    brief_after = client.get(
        "/api/v1/daily-ops/brief", params={"brief_date": target_iso}
    ).json()
    assert brief_after["counts"]["total_open_exceptions"] == 0

    # Audit trail records all actions
    audit = client.get(
        "/api/v1/daily-ops/audit", params={"exception_id": exc_id}
    ).json()
    assert len(audit) == 3
    assert audit[0]["action"] == "communication_failure_logged"
    assert audit[1]["action"] == "exception_updated"
    assert audit[2]["action"] == "exception_updated"


def test_daily_ops_ui_renders_deterministic_brief_and_advisory_banner() -> None:
    client = _make_client()
    target_iso = date(2026, 12, 16).isoformat()

    resp = client.get(
        "/ui/daily-ops",
        params={"brief_date": target_iso, "include_ai_summary": "true"},
    )
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    body = resp.text
    assert "PR 1.15" in body
    assert "Daily Operations Brief" in body
    assert "Advisory AI Summary" in body
    assert "Operational Exception Queue" in body
