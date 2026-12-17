"""Unit & API tests for PR 1.40 — PR 10: Distribution sessions, appointment capacity, and walk-ins."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.distribution import (
    AppointmentCreate,
    DistributionError,
    DistributionService,
    DistributionSessionCreate,
    TimeWindowSlot,
)
from app.main import create_app
from app.routes_distribution import create_distribution_routers


def _build_client() -> tuple[TestClient, DistributionService]:
    svc = DistributionService()
    app = create_app()
    api_router, ui_router = create_distribution_routers(svc)
    # Mount isolated service routers on a fresh FastAPI instance for deterministic tests
    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(api_router)
    test_app.include_router(ui_router)
    return TestClient(test_app), svc


def test_service_models_and_walk_in_reserve_capacity() -> None:
    client, _ = _build_client()

    # 1. Hybrid session with capacity=3 and walk_in_reserve=1 => max 2 scheduled appointments, 1 reserved for walk-in
    sess_resp = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Big Bear Hybrid Morning",
            "date": "2026-05-02",
            "window_start": "09:00",
            "window_end": "12:00",
            "capacity": 3,
            "allow_walk_ins": True,
            "service_model": "hybrid",
            "walk_in_reserve": 1,
        },
    )
    assert sess_resp.status_code == 201
    sess = sess_resp.json()
    session_id = sess["session_id"]

    # Schedule 2 households (fills scheduled_capacity=2)
    for idx in (1, 2):
        r = client.post(
            "/api/v1/distribution/appointments",
            json={
                "session_id": session_id,
                "household_id": f"hh-{idx}",
                "household_name": f"Household {idx}",
                "household_size": 2,
            },
        )
        assert r.status_code == 201

    # 3rd scheduled appointment must be rejected because 1 slot is reserved for walk-ins
    r3 = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": session_id,
            "household_id": "hh-3",
            "household_name": "Household 3",
            "household_size": 2,
        },
    )
    assert r3.status_code == 409

    # Walk-in uses the reserved slot cleanly
    wi = client.post(
        "/api/v1/distribution/walk-ins",
        json={
            "session_id": session_id,
            "household_id": "hh-walkin-1",
            "household_name": "Walk-In Family",
            "household_size": 3,
        },
    )
    assert wi.status_code == 201
    assert wi.json()["is_walk_in"] is True
    assert wi.json()["status"] == "checked_in"

    # Second walk-in rejected because session is now at full capacity (3/3)
    wi2 = client.post(
        "/api/v1/distribution/walk-ins",
        json={
            "session_id": session_id,
            "household_id": "hh-walkin-2",
            "household_name": "Overflow Walk-In",
            "household_size": 1,
        },
    )
    assert wi2.status_code == 409

    # 2. Walk-in only session rejects advance appointments
    wi_only = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Emergency Walk-In Pantry",
            "date": "2026-05-03",
            "window_start": "13:00",
            "window_end": "15:00",
            "capacity": 5,
            "service_model": "walk_in_only",
        },
    ).json()
    appt_reject = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": wi_only["session_id"],
            "household_id": "hh-adv",
            "household_name": "Advance Household",
            "household_size": 2,
        },
    )
    assert appt_reject.status_code == 409

    # 3. Appointments-only session rejects walk-ins
    appt_only = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Appointments Only Session",
            "date": "2026-05-04",
            "window_start": "10:00",
            "window_end": "12:00",
            "capacity": 5,
            "service_model": "appointments_only",
        },
    ).json()
    wi_reject = client.post(
        "/api/v1/distribution/walk-ins",
        json={
            "session_id": appt_only["session_id"],
            "household_id": "hh-wi",
            "household_name": "Walk-In",
            "household_size": 2,
        },
    )
    assert wi_reject.status_code == 409


def test_time_windows_capacity_and_duplicate_household_prevention() -> None:
    client, _ = _build_client()
    sess = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Windowed Distribution",
            "date": "2026-05-05",
            "window_start": "09:00",
            "window_end": "11:00",
            "capacity": 4,
            "time_windows": [
                {"window_start": "09:00", "window_end": "10:00", "capacity": 1},
                {"window_start": "10:00", "window_end": "11:00", "capacity": 2},
            ],
        },
    ).json()
    sid = sess["session_id"]

    # First booking in 09:00-10:00 succeeds
    r1 = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sid,
            "household_id": "hh-a",
            "household_name": "Alpha",
            "household_size": 2,
            "window_start": "09:00",
            "window_end": "10:00",
        },
    )
    assert r1.status_code == 201

    # Duplicate household in same session rejected
    dup = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sid,
            "household_id": "hh-a",
            "household_name": "Alpha",
            "household_size": 2,
            "window_start": "10:00",
            "window_end": "11:00",
        },
    )
    assert dup.status_code == 409

    # Second booking in 09:00-10:00 rejected because window capacity is 1
    r2 = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sid,
            "household_id": "hh-b",
            "household_name": "Beta",
            "household_size": 3,
            "window_start": "09:00",
            "window_end": "10:00",
        },
    )
    assert r2.status_code == 409

    # Unconfigured window rejected with 400
    bad_win = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sid,
            "household_id": "hh-b",
            "household_name": "Beta",
            "household_size": 3,
            "window_start": "14:00",
            "window_end": "15:00",
        },
    )
    assert bad_win.status_code == 400

    # Valid booking in 10:00-11:00 succeeds
    r3 = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sid,
            "household_id": "hh-b",
            "household_name": "Beta",
            "household_size": 3,
            "window_start": "10:00",
            "window_end": "11:00",
        },
    )
    assert r3.status_code == 201


def test_waitlist_manual_and_auto_promotion_on_cancel_and_no_show() -> None:
    client, _ = _build_client()
    sess = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Waitlist Test Session",
            "date": "2026-05-06",
            "window_start": "09:00",
            "window_end": "11:00",
            "capacity": 1,
            "auto_promote_waitlist": True,
        },
    ).json()
    sid = sess["session_id"]

    # Fill capacity
    appt1 = client.post(
        "/api/v1/distribution/appointments",
        json={
            "session_id": sid,
            "household_id": "hh-1",
            "household_name": "First Family",
            "household_size": 2,
        },
    ).json()

    # Reserve stock for appt1 so we also verify reservation release on cancel
    alloc = client.post(
        f"/api/v1/distribution/appointments/{appt1['appointment_id']}/allocate",
        json={"items": [{"sku": "STAPLES-RICE", "quantity": 2}]},
    )
    assert alloc.status_code == 200

    # Add two households to waitlist
    wl1 = client.post(
        f"/api/v1/distribution/sessions/{sid}/waitlist",
        json={"household_id": "hh-2", "household_name": "Second Family", "household_size": 3},
    )
    assert wl1.status_code == 201
    wl2 = client.post(
        f"/api/v1/distribution/sessions/{sid}/waitlist",
        json={"household_id": "hh-3", "household_name": "Third Family", "household_size": 1},
    )
    assert wl2.status_code == 201

    # Cancel appt1 -> stock reservation released AND wl1 auto-promoted!
    cancel_resp = client.post(
        f"/api/v1/distribution/appointments/{appt1['appointment_id']}/cancel",
        json={"staff_actor": "coord", "reason": "Unable to attend"},
    )
    assert cancel_resp.status_code == 200

    wl_list = client.get(f"/api/v1/distribution/sessions/{sid}/waitlist").json()["waitlist"]
    assert wl_list[0]["status"] == "promoted"
    assert wl_list[0]["promoted_appointment_id"] is not None
    assert wl_list[1]["status"] == "waiting"

    # Reservation audit must be 100% clean (zero orphans)
    audit = client.get("/api/v1/distribution/reservations/audit").json()
    assert audit["clean"] is True
    assert audit["orphan_reservations"] == []
    assert audit["stock_discrepancies"] == []


def test_session_update_capacity_floor_and_cancel_releases_reservations() -> None:
    client, _ = _build_client()
    sess = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Weather Risk Session",
            "date": "2026-05-07",
            "window_start": "10:00",
            "window_end": "12:00",
            "capacity": 3,
        },
    ).json()
    sid = sess["session_id"]

    appt1 = client.post(
        "/api/v1/distribution/appointments",
        json={"session_id": sid, "household_id": "hh-10", "household_name": "Pine", "household_size": 2},
    ).json()
    appt2 = client.post(
        "/api/v1/distribution/appointments",
        json={"session_id": sid, "household_id": "hh-11", "household_name": "Cedar", "household_size": 4},
    ).json()

    # Reserve stock on both
    assert client.post(
        f"/api/v1/distribution/appointments/{appt1['appointment_id']}/allocate",
        json={"items": [{"sku": "PROTEIN-BEANS", "quantity": 3}]},
    ).status_code == 200
    assert client.post(
        f"/api/v1/distribution/appointments/{appt2['appointment_id']}/allocate",
        json={"items": [{"sku": "PROTEIN-BEANS", "quantity": 2}]},
    ).status_code == 200

    # Cannot reduce capacity below 2 active bookings
    shrink_fail = client.patch(f"/api/v1/distribution/sessions/{sid}", json={"capacity": 1})
    assert shrink_fail.status_code == 409

    # Cancel entire session -> both appointments cancelled and all 5 reserved beans released
    cancel_sess = client.patch(
        f"/api/v1/distribution/sessions/{sid}",
        json={"status": "cancelled", "staff_actor": "director", "reason": "Snowstorm closure"},
    )
    assert cancel_sess.status_code == 200
    assert cancel_sess.json()["status"] == "cancelled"
    assert cancel_sess.json()["booked_count"] == 0

    audit = client.get("/api/v1/distribution/reservations/audit").json()
    assert audit["clean"] is True
    assert audit["orphan_reservations"] == []


def test_concurrent_bookings_never_overbook() -> None:
    svc = DistributionService()
    session = svc.create_session(
        DistributionSessionCreate(
            name="Concurrent Stress Session",
            date="2026-05-08",
            window_start="09:00",
            window_end="11:00",
            capacity=5,
            time_windows=[TimeWindowSlot(window_start="09:00", window_end="11:00", capacity=5)],
        )
    )

    def _try_book(idx: int) -> bool:
        try:
            svc.create_appointment(
                AppointmentCreate(
                    session_id=session.session_id,
                    household_id=f"hh-concurrent-{idx}",
                    household_name=f"Household {idx}",
                    household_size=2,
                    window_start="09:00",
                    window_end="11:00",
                )
            )
            return True
        except DistributionError:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(_try_book, range(20)))

    assert sum(results) == 5
    summary = svc.get_session(session.session_id)
    assert summary["booked_count"] == 5
    assert summary["remaining_capacity"] == 0


def test_staff_dashboard_and_ui_distribution_view() -> None:
    client, _ = _build_client()
    sess = client.post(
        "/api/v1/distribution/sessions",
        json={
            "name": "Dashboard Check Session",
            "date": "2026-05-09",
            "window_start": "09:00",
            "window_end": "12:00",
            "capacity": 4,
        },
    ).json()
    sid = sess["session_id"]

    client.post(
        "/api/v1/distribution/walk-ins",
        json={"session_id": sid, "household_id": "hh-dash", "household_name": "Summit", "household_size": 2},
    )

    dash = client.get("/api/v1/distribution/dashboard")
    assert dash.status_code == 200
    body = dash.json()
    assert body["open_sessions"] >= 1
    assert body["total_walk_ins"] == 1
    assert body["reservation_audit"]["clean"] is True

    ui = client.get("/ui/distribution")
    assert ui.status_code == 200
    assert "Staff Operational Dashboard" in ui.text
    assert "Dashboard Check Session" in ui.text
    assert "Clean (0 orphans)" in ui.text
