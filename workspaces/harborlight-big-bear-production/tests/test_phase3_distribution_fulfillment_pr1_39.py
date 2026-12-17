"""Tests for PR 1.39 — Phase 3: Distribution and fulfillment."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.phase3_distribution_fulfillment import phase3_service


@pytest.fixture(autouse=True)
def reset_phase3_state() -> None:
    phase3_service.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


STAFF_HEADERS = {"X-Actor-ID": "staff-bb-1", "X-Actor-Role": "staff"}
COORD_HEADERS = {"X-Actor-ID": "coord-bb-1", "X-Actor-Role": "coordinator"}
DRIVER_HEADERS = {"X-Actor-ID": "driver-bb-1", "X-Actor-Role": "driver"}
VOLUNTEER_HEADERS = {"X-Actor-ID": "vol-bb-1", "X-Actor-Role": "volunteer"}


def test_pr10_session_capacity_waitlist_walkin_cancel_and_reschedule(client: TestClient) -> None:
    # Seed stock
    r_stock = client.post(
        "/api/v1/phase3/stock",
        json={"sku": "RICE-5LB", "item_name": "Brown Rice 5lb", "unit": "bag", "on_hand": 10},
        headers=STAFF_HEADERS,
    )
    assert r_stock.status_code == 201

    # Create session with capacity=2 and waitlist enabled
    s1 = client.post(
        "/api/v1/phase3/sessions",
        json={
            "name": "Tuesday Morning Distribution",
            "session_date": "2026-12-22",
            "window_start": "09:00",
            "window_end": "11:00",
            "capacity": 2,
            "allow_walk_ins": True,
            "enable_waitlist": True,
        },
        headers=STAFF_HEADERS,
    )
    assert s1.status_code == 201
    session1_id = s1.json()["session_id"]

    s2 = client.post(
        "/api/v1/phase3/sessions",
        json={
            "name": "Tuesday Afternoon Distribution",
            "session_date": "2026-12-22",
            "window_start": "13:00",
            "window_end": "15:00",
            "capacity": 2,
            "allow_walk_ins": False,
            "enable_waitlist": False,
        },
        headers=STAFF_HEADERS,
    )
    assert s2.status_code == 201
    session2_id = s2.json()["session_id"]

    # Book 1 scheduled + 1 walk-in (fills capacity=2)
    a1 = client.post(
        "/api/v1/phase3/appointments",
        json={"session_id": session1_id, "household_id": "hh-101", "household_size": 3},
        headers=STAFF_HEADERS,
    )
    assert a1.status_code == 201
    assert a1.json()["status"] == "scheduled"
    appt1_id = a1.json()["appointment_id"]

    a2 = client.post(
        "/api/v1/phase3/appointments",
        json={"session_id": session1_id, "household_id": "hh-102", "household_size": 2, "is_walk_in": True},
        headers=STAFF_HEADERS,
    )
    assert a2.status_code == 201
    assert a2.json()["status"] == "checked_in"

    # 3rd booking goes to waitlist because capacity is full
    a3 = client.post(
        "/api/v1/phase3/appointments",
        json={"session_id": session1_id, "household_id": "hh-103", "household_size": 4},
        headers=STAFF_HEADERS,
    )
    assert a3.status_code == 201
    assert a3.json()["status"] == "waitlisted"

    # Walk-in on session2 (allow_walk_ins=False) is rejected
    a_walkin_denied = client.post(
        "/api/v1/phase3/appointments",
        json={"session_id": session2_id, "household_id": "hh-104", "is_walk_in": True},
        headers=STAFF_HEADERS,
    )
    assert a_walkin_denied.status_code == 409

    # Allocate stock to appt1, then cancel appt1 -> reservation must release automatically
    alloc = client.post(
        "/api/v1/phase3/allocations",
        json={
            "appointment_id": appt1_id,
            "idempotency_key": "alloc-cancel-1",
            "lines": [{"sku": "RICE-5LB", "quantity": 3}],
            "staff_approved": True,
        },
        headers=STAFF_HEADERS,
    )
    assert alloc.status_code == 201

    cancel_res = client.post(
        f"/api/v1/phase3/appointments/{appt1_id}/cancel?reason=sick",
        headers=STAFF_HEADERS,
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"
    assert cancel_res.json()["released_units"] == 3

    # Stock reconciliation confirms reserved == 0
    recon = client.get("/api/v1/phase3/stock/reconciliation").json()
    assert recon["reconciled"] is True
    assert recon["items"][0]["reserved"] == 0
    assert recon["items"][0]["available"] == 10

    # Reschedule waitlisted appt3 to session2
    resched = client.post(
        f"/api/v1/phase3/appointments/{a3.json()['appointment_id']}/reschedule",
        json={"target_session_id": session2_id, "reason": "moved_to_afternoon"},
        headers=STAFF_HEADERS,
    )
    assert resched.status_code == 200
    assert resched.json()["session_id"] == session2_id
    assert resched.json()["status"] == "scheduled"


def test_pr11_templates_staff_approval_unavailable_items_and_concurrency(client: TestClient) -> None:
    client.post(
        "/api/v1/phase3/stock",
        json={"sku": "BEANS-CAN", "item_name": "Black Beans", "unit": "can", "on_hand": 5},
        headers=STAFF_HEADERS,
    )
    client.post(
        "/api/v1/phase3/stock",
        json={"sku": "MILK-1G", "item_name": "Milk 1 Gal", "unit": "gal", "on_hand": 0},
        headers=STAFF_HEADERS,
    )

    tmpl = client.post(
        "/api/v1/phase3/templates",
        json={
            "name": "Family Box (3-5)",
            "min_household_size": 3,
            "max_household_size": 5,
            "approved": True,
            "items": [
                {"sku": "BEANS-CAN", "item_name": "Black Beans", "quantity": 4, "unit": "can"},
                {"sku": "MILK-1G", "item_name": "Milk 1 Gal", "quantity": 1, "unit": "gal"},
            ],
        },
        headers=STAFF_HEADERS,
    )
    assert tmpl.status_code == 201

    # Suggestion highlights unavailable item clearly
    sug = client.get("/api/v1/phase3/templates/suggest?household_size=4")
    assert sug.status_code == 200
    body = sug.json()
    assert len(body["suggested_items"]) == 1
    assert len(body["unavailable_items"]) == 1
    assert body["unavailable_items"][0]["sku"] == "MILK-1G"
    assert body["requires_staff_approval"] is True

    # Create session and 2 appointments
    sess_id = client.post(
        "/api/v1/phase3/sessions",
        json={
            "name": "Concurrency Session",
            "session_date": "2026-12-23",
            "window_start": "10:00",
            "window_end": "12:00",
            "capacity": 5,
        },
        headers=STAFF_HEADERS,
    ).json()["session_id"]

    appt_ids = [
        client.post(
            "/api/v1/phase3/appointments",
            json={"session_id": sess_id, "household_id": f"hh-c-{i}", "household_size": 4},
            headers=STAFF_HEADERS,
        ).json()["appointment_id"]
        for i in range(2)
    ]

    # Allocation without staff_approved=True is rejected
    unapproved = client.post(
        "/api/v1/phase3/allocations",
        json={
            "appointment_id": appt_ids[0],
            "idempotency_key": "alloc-unapproved",
            "lines": [{"sku": "BEANS-CAN", "quantity": 3}],
            "staff_approved": False,
        },
        headers=STAFF_HEADERS,
    )
    assert unapproved.status_code == 400

    # Concurrent reservations for 4 cans each when only 5 exist: exactly 1 succeeds, 1 fails with 409
    def _try_alloc(idx: int) -> int:
        resp = client.post(
            "/api/v1/phase3/allocations",
            json={
                "appointment_id": appt_ids[idx],
                "idempotency_key": f"alloc-race-{idx}",
                "lines": [{"sku": "BEANS-CAN", "quantity": 4}],
                "staff_approved": True,
            },
            headers=STAFF_HEADERS,
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(_try_alloc, [0, 1]))

    assert sorted(statuses) == [201, 409]
    recon = client.get("/api/v1/phase3/stock/reconciliation").json()
    beans = next(i for i in recon["items"] if i["sku"] == "BEANS-CAN")
    assert beans["reserved"] == 4
    assert beans["available"] == 1
    assert beans["reconciled"] is True


def test_pr12_fulfillment_partial_idempotency_history_and_manifest(client: TestClient) -> None:
    client.post(
        "/api/v1/phase3/stock",
        json={"sku": "PASTA-1LB", "item_name": "Pasta 1lb", "unit": "box", "on_hand": 10},
        headers=STAFF_HEADERS,
    )
    sess_id = client.post(
        "/api/v1/phase3/sessions",
        json={
            "name": "Wednesday Pantry",
            "session_date": "2026-12-24",
            "window_start": "09:00",
            "window_end": "11:00",
            "capacity": 5,
        },
        headers=STAFF_HEADERS,
    ).json()["session_id"]

    appt_id = client.post(
        "/api/v1/phase3/appointments",
        json={"session_id": sess_id, "household_id": "hh-200", "household_size": 3},
        headers=STAFF_HEADERS,
    ).json()["appointment_id"]

    client.post(f"/api/v1/phase3/appointments/{appt_id}/checkin", headers=STAFF_HEADERS)
    client.post(
        "/api/v1/phase3/allocations",
        json={
            "appointment_id": appt_id,
            "idempotency_key": "alloc-200",
            "lines": [{"sku": "PASTA-1LB", "quantity": 4}],
            "staff_approved": True,
        },
        headers=STAFF_HEADERS,
    )

    # Partial fulfillment (3 distributed, 1 unmet -> follow-up required)
    fulf_payload = {
        "appointment_id": appt_id,
        "idempotency_key": "fulf-200-idem",
        "lines": [{"sku": "PASTA-1LB", "distributed_quantity": 3, "unmet_quantity": 1}],
        "follow_up_required": True,
        "follow_up_notes": "Follow up next week for remaining pasta box",
    }
    f1 = client.post("/api/v1/phase3/fulfillments", json=fulf_payload, headers=STAFF_HEADERS)
    assert f1.status_code == 201
    assert f1.json()["status"] == "partial"
    assert f1.json()["follow_up_required"] is True
    assert f1.json()["replayed"] is False

    # Replay same idempotency_key -> no double decrement
    f2 = client.post("/api/v1/phase3/fulfillments", json=fulf_payload, headers=STAFF_HEADERS)
    assert f2.status_code == 201
    assert f2.json()["replayed"] is True

    recon = client.get("/api/v1/phase3/stock/reconciliation").json()
    pasta = recon["items"][0]
    assert pasta["on_hand"] == 7
    assert pasta["reserved"] == 0
    assert pasta["available"] == 7
    assert pasta["reconciled"] is True

    # Household history updated
    hist = client.get("/api/v1/phase3/households/hh-200/history").json()
    assert hist["count"] == 1
    assert hist["history"][0]["status"] == "partial"

    # Printable manifest
    manifest = client.get(f"/api/v1/phase3/sessions/{sess_id}/manifest").json()
    assert manifest["household_count"] == 1
    assert "hh-200" in manifest["printable_text"]


def test_pr13_conditional_delivery_role_scoping_and_food_rescue(client: TestClient) -> None:
    sess_id = client.post(
        "/api/v1/phase3/sessions",
        json={
            "name": "Delivery Session",
            "session_date": "2026-12-25",
            "window_start": "10:00",
            "window_end": "13:00",
            "capacity": 5,
        },
        headers=COORD_HEADERS,
    ).json()["session_id"]

    appt_id = client.post(
        "/api/v1/phase3/appointments",
        json={"session_id": sess_id, "household_id": "hh-300", "household_size": 2},
        headers=COORD_HEADERS,
    ).json()["appointment_id"]

    # Consent required
    no_consent = client.post(
        "/api/v1/phase3/deliveries",
        json={
            "appointment_id": appt_id,
            "household_id": "hh-300",
            "recipient_consent": False,
            "household_address": "123 Pine St, Big Bear Lake, CA",
            "assigned_driver": "driver-bb-1",
            "stop_order": 1,
        },
        headers=COORD_HEADERS,
    )
    assert no_consent.status_code == 400

    # Create delivery task with consent
    deliv = client.post(
        "/api/v1/phase3/deliveries",
        json={
            "appointment_id": appt_id,
            "household_id": "hh-300",
            "recipient_consent": True,
            "household_address": "123 Pine St, Big Bear Lake, CA",
            "assigned_driver": "driver-bb-1",
            "stop_order": 1,
        },
        headers=COORD_HEADERS,
    )
    assert deliv.status_code == 201
    delivery_id = deliv.json()["delivery_id"]
    assert deliv.json()["household_address"] == "123 Pine St, Big Bear Lake, CA"

    # Volunteer cannot see household address (role-scoped redaction)
    vol_view = client.get(f"/api/v1/phase3/deliveries/{delivery_id}", headers=VOLUNTEER_HEADERS)
    assert vol_view.status_code == 200
    assert "123 Pine St" not in vol_view.json()["household_address"]
    assert "REDACTED" in vol_view.json()["household_address"]

    # Failed delivery attempt does not mark service complete
    failed = client.post(
        f"/api/v1/phase3/deliveries/{delivery_id}/outcome",
        json={"outcome": "failed_attempt", "proof_note": "No answer at door"},
        headers=DRIVER_HEADERS,
    )
    assert failed.status_code == 200
    assert failed.json()["status"] == "failed_attempt"
    assert failed.json()["attempts"] == 1

    # Food rescue posts accepted quantity exactly once
    rescue_payload = {
        "idempotency_key": "rescue-bb-001",
        "donor_name": "Big Bear Market",
        "pickup_window": "08:00-09:00",
        "sku": "APPLES-BAG",
        "item_name": "Fresh Apples",
        "unit": "bag",
        "picked_up_quantity": 20,
        "accepted_quantity": 18,
        "inspection_passed": True,
        "inspection_notes": "2 bruised bags rejected",
    }
    r1 = client.post("/api/v1/phase3/food-rescues", json=rescue_payload, headers=STAFF_HEADERS)
    assert r1.status_code == 201
    assert r1.json()["posted_quantity"] == 18
    assert r1.json()["replayed"] is False

    r2 = client.post("/api/v1/phase3/food-rescues", json=rescue_payload, headers=STAFF_HEADERS)
    assert r2.status_code == 201
    assert r2.json()["replayed"] is True

    recon = client.get("/api/v1/phase3/stock/reconciliation").json()
    apples = next(i for i in recon["items"] if i["sku"] == "APPLES-BAG")
    assert apples["on_hand"] == 18
    assert apples["reconciled"] is True


def test_phase3_overview_and_ui_view(client: TestClient) -> None:
    overview = client.get("/api/v1/phase3/overview")
    assert overview.status_code == 200
    data = overview.json()
    assert data["reconciled"] is True
    assert len(data["controls"]) == 4

    ui = client.get("/ui/phase3-distribution-fulfillment")
    assert ui.status_code == 200
    assert "Phase 3 — Distribution &amp; Fulfillment (PR 1.39)" in ui.text
    assert "PR-10" in ui.text
    assert "PR-13" in ui.text
