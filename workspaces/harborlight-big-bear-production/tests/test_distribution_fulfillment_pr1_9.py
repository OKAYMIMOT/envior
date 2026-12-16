"""Unit and API tests for PR 1.9 — 6.6 Distribution and fulfillment."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.distribution import (
    AllocateRequest,
    AllocationLine,
    AppointmentCreate,
    DistributionError,
    DistributionService,
    DistributionSessionCreate,
    StockUpsertRequest,
)
from app.main import create_app
from app.routes_distribution import create_distribution_routers


def _make_client() -> tuple[TestClient, DistributionService]:
    svc = DistributionService()
    api_router, ui_router = create_distribution_routers(svc)
    test_app = FastAPI()
    test_app.include_router(api_router)
    test_app.include_router(ui_router)
    return TestClient(test_app), svc


def test_session_capacity_walk_in_reschedule_and_roster() -> None:
    client, _ = _make_client()

    # Create two sessions
    s1 = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Tuesday Morning Pantry",
            "date": "2026-12-22",
            "window_start": "09:00",
            "window_end": "11:00",
            "capacity": 2,
            "allow_walk_ins": True,
        },
    )
    assert s1.status_code == 201
    s1_id = s1.json()["session_id"]

    s2 = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Thursday Afternoon Pantry",
            "date": "2026-12-24",
            "window_start": "13:00",
            "window_end": "15:00",
            "capacity": 2,
            "allow_walk_ins": False,
        },
    )
    assert s2.status_code == 201
    s2_id = s2.json()["session_id"]

    # Book 1 scheduled appointment + 1 walk-in -> hits capacity 2
    a1 = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": s1_id,
            "household_id": "hh-101",
            "household_name": "Pinecrest Family",
            "household_size": 4,
        },
    )
    assert a1.status_code == 201
    a1_id = a1.json()["appointment_id"]

    w1 = client.post(
        "/api/v1/distribution/walk-ins",
        json={
            "session_id": s1_id,
            "household_id": "hh-102",
            "household_name": "Lakeview Household",
            "household_size": 2,
            "staff_actor": "coord-1",
        },
    )
    assert w1.status_code == 201
    assert w1.json()["is_walk_in"] is True
    assert w1.json()["status"] == "checked_in"

    # Third booking must fail with 409 capacity enforcement
    overbook = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": s1_id,
            "household_id": "hh-103",
            "household_name": "Summit Household",
            "household_size": 3,
        },
    )
    assert overbook.status_code == 409

    # Walk-in disabled on s2 must fail with 409
    walkin_denied = client.post(
        "/api/v1/distribution/walk-ins",
        json={
            "session_id": s2_id,
            "household_id": "hh-103",
            "household_name": "Summit Household",
            "household_size": 3,
        },
    )
    assert walkin_denied.status_code == 409

    # Reschedule a1 from s1 to s2 -> frees slot on s1
    resched = client.post(
        f"/api/v1/distribution/appointments/{a1_id}/reschedule",
        json={"new_session_id": s2_id, "staff_actor": "coord-1", "reason": "Requested afternoon"},
    )
    assert resched.status_code == 200
    assert resched.json()["session_id"] == s2_id

    roster_s1 = client.get(f"/api/v1/distribution/sessions/{s1_id}/roster")
    assert roster_s1.status_code == 200
    assert roster_s1.json()["session"]["booked_count"] == 1
    assert roster_s1.json()["session"]["remaining_capacity"] == 1


def test_templates_suggestions_substitutions_and_cancel_releases_stock() -> None:
    client, svc = _make_client()

    # Unapproved template should not appear in suggestions
    unapproved = client.post(
        "/api/v1/distribution/templates",
        json={
            "name": "Draft Unapproved Box",
            "min_household_size": 1,
            "max_household_size": 5,
            "approved": False,
            "items": [{"sku": "STAPLES-RICE", "name": "Rice", "quantity": 1, "unit": "bag"}],
        },
    )
    assert unapproved.status_code == 201

    suggestions = client.get("/api/v1/distribution/templates/suggest?household_size=4")
    assert suggestions.status_code == 200
    names = [s["template"]["name"] for s in suggestions.json()["suggestions"]]
    assert "Family Household Box (4+)" in names
    assert "Draft Unapproved Box" not in names

    # Create session and appointment
    sess = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Wednesday Pantry",
            "date": "2026-12-23",
            "window_start": "10:00",
            "window_end": "12:00",
            "capacity": 5,
        },
    ).json()
    appt = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sess["session_id"],
            "household_id": "hh-201",
            "household_name": "Cedar Household",
            "household_size": 2,
        },
    ).json()
    appt_id = appt["appointment_id"]

    # Allocate items atomically
    alloc = client.post(
        f"/api/v1/distribution/appointments/{appt_id}/allocate",
        json={
            "staff_actor": "staff-1",
            "items": [
                {"sku": "STAPLES-RICE", "quantity": 2},
                {"sku": "PROTEIN-BEANS", "quantity": 3},
            ],
        },
    )
    assert alloc.status_code == 200
    assert svc.get_stock("STAPLES-RICE")["reserved"] == 2
    assert svc.get_stock("PROTEIN-BEANS")["reserved"] == 3

    # Substitute PROTEIN-BEANS -> DAIRY-MILK
    sub = client.post(
        f"/api/v1/distribution/appointments/{appt_id}/substitute",
        json={
            "original_sku": "PROTEIN-BEANS",
            "replacement_sku": "DAIRY-MILK",
            "quantity": 2,
            "reason": "Dietary preference",
            "staff_actor": "staff-1",
        },
    )
    assert sub.status_code == 200
    assert svc.get_stock("PROTEIN-BEANS")["reserved"] == 0
    assert svc.get_stock("DAIRY-MILK")["reserved"] == 2

    # Cancel appointment -> releases all reserved stock
    cancel = client.post(
        f"/api/v1/distribution/appointments/{appt_id}/cancel",
        json={"staff_actor": "staff-1", "reason": "Household called to cancel"},
    )
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"
    assert svc.get_stock("STAPLES-RICE")["reserved"] == 0
    assert svc.get_stock("DAIRY-MILK")["reserved"] == 0


def test_full_fulfillment_idempotency_and_stock_reconciliation() -> None:
    client, svc = _make_client()

    initial_rice = svc.get_stock("STAPLES-RICE")["on_hand"]
    sess = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Friday Pantry",
            "date": "2026-12-25",
            "window_start": "09:00",
            "window_end": "11:00",
            "capacity": 5,
        },
    ).json()
    appt = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sess["session_id"],
            "household_id": "hh-301",
            "household_name": "Boulder Bay Household",
            "household_size": 3,
        },
    ).json()
    appt_id = appt["appointment_id"]

    client.post(f"/api/v1/distribution/appointments/{appt_id}/check-in", json={"staff_actor": "staff-2"})
    client.post(
        f"/api/v1/distribution/appointments/{appt_id}/allocate",
        json={"staff_actor": "staff-2", "items": [{"sku": "STAPLES-RICE", "quantity": 3}]},
    )

    # First fulfillment completion
    payload = {
        "idempotency_key": "fulfill-hh-301-key-1",
        "staff_actor": "staff-2",
        "actual_items": [{"sku": "STAPLES-RICE", "quantity_distributed": 3, "unit": "bag"}],
    }
    r1 = client.post(f"/api/v1/distribution/appointments/{appt_id}/fulfill", json=payload)
    assert r1.status_code == 200
    assert r1.json()["status"] == "completed"

    # Exact stock reconciliation
    rice_after = svc.get_stock("STAPLES-RICE")
    assert rice_after["on_hand"] == initial_rice - 3
    assert rice_after["reserved"] == 0
    assert rice_after["available"] == initial_rice - 3

    # Repeat submission with same idempotency key -> returns same record, no double decrement
    r2 = client.post(f"/api/v1/distribution/appointments/{appt_id}/fulfill", json=payload)
    assert r2.status_code == 200
    assert r2.json()["fulfillment_id"] == r1.json()["fulfillment_id"]
    assert svc.get_stock("STAPLES-RICE")["on_hand"] == initial_rice - 3

    # Repeat submission with a different key on already-fulfilled appointment -> still no double decrement
    r3 = client.post(
        f"/api/v1/distribution/appointments/{appt_id}/fulfill",
        json={**payload, "idempotency_key": "fulfill-hh-301-key-2"},
    )
    assert r3.status_code == 200
    assert r3.json()["fulfillment_id"] == r1.json()["fulfillment_id"]
    assert svc.get_stock("STAPLES-RICE")["on_hand"] == initial_rice - 3


def test_partial_fulfillment_unmet_need_follow_up_and_no_show() -> None:
    client, svc = _make_client()
    initial_produce = svc.get_stock("PRODUCE-BOX")["on_hand"]

    sess = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Saturday Pantry",
            "date": "2026-12-26",
            "window_start": "09:00",
            "window_end": "12:00",
            "capacity": 5,
        },
    ).json()

    # Appointment 1: partial fulfillment
    a1 = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sess["session_id"],
            "household_id": "hh-401",
            "household_name": "Moonridge Household",
            "household_size": 5,
        },
    ).json()
    client.post(
        f"/api/v1/distribution/appointments/{a1['appointment_id']}/allocate",
        json={"staff_actor": "staff-3", "items": [{"sku": "PRODUCE-BOX", "quantity": 2}]},
    )

    partial = client.post(
        f"/api/v1/distribution/appointments/{a1['appointment_id']}/fulfill",
        json={
            "idempotency_key": "partial-401",
            "staff_actor": "staff-3",
            "actual_items": [{"sku": "PRODUCE-BOX", "quantity_distributed": 1, "unit": "box"}],
            "unmet_needs": [
                {
                    "sku": "PRODUCE-BOX",
                    "item_name": "Fresh Produce Box",
                    "quantity_unmet": 1,
                    "reason": "Low produce delivery today",
                }
            ],
            "follow_up_required": True,
            "follow_up_notes": "Call household when Tuesday produce arrives",
        },
    )
    assert partial.status_code == 200
    body = partial.json()
    assert body["status"] == "partial"
    assert body["follow_up_required"] is True
    assert len(body["unmet_needs"]) == 1
    assert svc.get_stock("PRODUCE-BOX")["on_hand"] == initial_produce - 1
    assert svc.get_stock("PRODUCE-BOX")["reserved"] == 0

    # Appointment 2: no-show releases reserved stock
    a2 = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sess["session_id"],
            "household_id": "hh-402",
            "household_name": "Fawnskin Household",
            "household_size": 2,
        },
    ).json()
    client.post(
        f"/api/v1/distribution/appointments/{a2['appointment_id']}/allocate",
        json={"staff_actor": "staff-3", "items": [{"sku": "PRODUCE-BOX", "quantity": 2}]},
    )
    assert svc.get_stock("PRODUCE-BOX")["reserved"] == 2

    noshow = client.post(
        f"/api/v1/distribution/appointments/{a2['appointment_id']}/no-show",
        json={"staff_actor": "staff-3", "reason": "Did not arrive within window"},
    )
    assert noshow.status_code == 200
    assert noshow.json()["status"] == "no_show"
    assert svc.get_stock("PRODUCE-BOX")["reserved"] == 0


def test_concurrent_reservations_never_over_allocate() -> None:
    svc = DistributionService()
    svc.upsert_stock(StockUpsertRequest(sku="LIMITED-BOX", name="Limited Box", unit="box", on_hand=1))
    sess = svc.create_session(
        DistributionSessionCreate(
            name="Concurrent Test Session",
            date="2026-12-27",
            window_start="09:00",
            window_end="11:00",
            capacity=10,
        )
    )
    appts = [
        svc.create_appointment(
            AppointmentCreate(
                session_id=sess.session_id,
                household_id=f"hh-c-{i}",
                household_name=f"Household {i}",
                household_size=2,
            )
        )
        for i in range(6)
    ]

    def _try_allocate(appt_id: str) -> bool:
        try:
            svc.allocate_items(
                appt_id,
                AllocateRequest(items=[AllocationLine(sku="LIMITED-BOX", quantity=1)]),
            )
            return True
        except DistributionError:
            return False

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_try_allocate, [a.appointment_id for a in appts]))

    assert sum(1 for ok in results if ok) == 1
    stock = svc.get_stock("LIMITED-BOX")
    assert stock["reserved"] == 1
    assert stock["available"] == 0


def test_main_app_mounts_distribution_ui_and_printable_manifest() -> None:
    main_app = create_app()
    client = TestClient(main_app)

    ui_resp = client.get("/ui/distribution")
    assert ui_resp.status_code == 200
    assert "Distribution &amp; Fulfillment" in ui_resp.text

    sess = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Manifest Test Session",
            "date": "2026-12-28",
            "window_start": "09:00",
            "window_end": "11:00",
            "capacity": 5,
        },
    ).json()
    client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sess["session_id"],
            "household_id": "hh-501",
            "household_name": "Sugarloaf Household",
            "household_size": 3,
        },
    )

    manifest_json = client.get(f"/api/v1/distribution/sessions/{sess['session_id']}/manifest")
    assert manifest_json.status_code == 200
    assert manifest_json.json()["paper_fallback_ready"] is True
    assert len(manifest_json.json()["rows"]) == 1

    manifest_html = client.get(f"/ui/distribution/sessions/{sess['session_id']}/manifest")
    assert manifest_html.status_code == 200
    assert "Distribution Manifest: Manifest Test Session" in manifest_html.text
    assert "Sugarloaf Household" in manifest_html.text
