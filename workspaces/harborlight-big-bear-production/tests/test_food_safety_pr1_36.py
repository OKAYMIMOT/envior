"""Tests for PR 1.36 — PR 07: Lots, expiration, quarantine, and recalls."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.food_safety import food_safety_service
from app.main import app


client = TestClient(app)


def setup_function() -> None:
    food_safety_service.reset()


def test_quarantine_release_allowed_for_unexpired_and_blocked_for_recalled_expired_disposed() -> None:
    today = date(2026, 12, 16)
    lot = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "MILK-1G",
            "item_name": "Whole Milk 1 Gallon",
            "quantity": 20,
            "unit": "gallon",
            "storage_location": "Walk-in Cooler A",
            "received_by": "staff-alice",
            "batch_code": "M-2026-12",
            "expiration_date": (today + timedelta(days=5)).isoformat(),
            "as_of": today.isoformat(),
        },
    ).json()
    lot_id = lot["lot_id"]

    # Place in quarantine (held)
    held = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/state",
        json={
            "new_state": "held",
            "actor": "qa-lead",
            "reason": "Pending cooler temperature check",
            "as_of": today.isoformat(),
        },
    )
    assert held.status_code == 200
    assert held.json()["state"] == "held"
    assert held.json()["allocatable"] is False

    # Blocked from reservation while held
    blocked_res = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/reserve",
        json={
            "quantity": 2,
            "reference_id": "DIST-100",
            "actor": "staff-bob",
            "as_of": today.isoformat(),
        },
    )
    assert blocked_res.status_code == 409

    # Release back to available while still unexpired
    released = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/state",
        json={
            "new_state": "available",
            "actor": "qa-lead",
            "reason": "Temperature verified within safe range",
            "as_of": today.isoformat(),
        },
    )
    assert released.status_code == 200
    assert released.json()["state"] == "available"
    assert released.json()["allocatable"] is True

    # Cannot return to available after expiration date
    after_expiry = today + timedelta(days=10)
    expired_reopen = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/state",
        json={
            "new_state": "available",
            "actor": "qa-lead",
            "reason": "Attempt reopen after expiry",
            "as_of": after_expiry.isoformat(),
        },
    )
    assert expired_reopen.status_code == 409

    # Dispose lot, then verify it cannot transition back
    disposed = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/state",
        json={
            "new_state": "disposed",
            "actor": "qa-lead",
            "reason": "Expired and composted",
            "as_of": after_expiry.isoformat(),
        },
    )
    assert disposed.status_code == 200
    assert disposed.json()["quantity_on_hand"] == 0

    reopen_disposed = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/state",
        json={
            "new_state": "held",
            "actor": "qa-lead",
            "reason": "Attempt reopen disposed",
            "as_of": after_expiry.isoformat(),
        },
    )
    assert reopen_disposed.status_code == 409


def test_reservation_release_restores_available_quantity_and_prevents_double_release() -> None:
    today = date(2026, 12, 16)
    lot = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "RICE-5LB",
            "item_name": "Brown Rice 5lb",
            "quantity": 10,
            "unit": "bag",
            "storage_location": "Dry Shelf B2",
            "received_by": "staff-alice",
            "expiration_date": (today + timedelta(days=90)).isoformat(),
            "as_of": today.isoformat(),
        },
    ).json()
    lot_id = lot["lot_id"]

    res = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/reserve",
        json={
            "quantity": 4,
            "reference_id": "APPT-201",
            "actor": "staff-bob",
            "household_ref": "HH-042",
            "as_of": today.isoformat(),
        },
    )
    assert res.status_code == 201
    res_id = res.json()["reservation_id"]

    lot_after_res = client.get(f"/api/v1/food-safety/lots/{lot_id}").json()
    assert lot_after_res["available_quantity"] == 6
    assert lot_after_res["quantity_reserved"] == 4

    # Release reservation
    rel = client.post(
        f"/api/v1/food-safety/reservations/{res_id}/release",
        json={"actor": "staff-bob", "reason": "Household rescheduled appointment"},
    )
    assert rel.status_code == 200
    assert rel.json()["status"] == "released"

    lot_after_rel = client.get(f"/api/v1/food-safety/lots/{lot_id}").json()
    assert lot_after_rel["available_quantity"] == 10
    assert lot_after_rel["quantity_reserved"] == 0

    # Double release is rejected
    rel_again = client.post(
        f"/api/v1/food-safety/reservations/{res_id}/release",
        json={"actor": "staff-bob", "reason": "Duplicate release"},
    )
    assert rel_again.status_code == 409


def test_expiring_soon_fefo_watch_and_unknown_expiry_not_fabricated() -> None:
    today = date(2026, 12, 16)

    # Lot expiring in 5 days
    lot_5d = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "YOGURT-32OZ",
            "item_name": "Plain Yogurt",
            "quantity": 12,
            "unit": "tub",
            "storage_location": "Cooler B",
            "received_by": "staff-a",
            "expiration_date": (today + timedelta(days=5)).isoformat(),
            "as_of": today.isoformat(),
        },
    ).json()

    # Lot expiring in 2 days (should appear first in FEFO order)
    lot_2d = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "YOGURT-32OZ",
            "item_name": "Plain Yogurt",
            "quantity": 6,
            "unit": "tub",
            "storage_location": "Cooler B",
            "received_by": "staff-a",
            "expiration_date": (today + timedelta(days=2)).isoformat(),
            "as_of": today.isoformat(),
        },
    ).json()

    # Lot expiring in 3 days but HELD (must be excluded)
    client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "YOGURT-32OZ",
            "item_name": "Plain Yogurt",
            "quantity": 8,
            "unit": "tub",
            "storage_location": "Cooler B",
            "received_by": "staff-a",
            "expiration_date": (today + timedelta(days=3)).isoformat(),
            "initial_state": "held",
            "as_of": today.isoformat(),
        },
    )

    # Lot with unknown expiry (must not fabricate date, counted separately)
    client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "PRODUCE-MIX",
            "item_name": "Fresh Apples",
            "quantity": 30,
            "unit": "lb",
            "storage_location": "Produce Bin 1",
            "received_by": "staff-a",
            "as_of": today.isoformat(),
        },
    )

    resp = client.get(
        "/api/v1/food-safety/expiring-soon",
        params={"within_days": 7, "as_of": today.isoformat()},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 2
    assert body["unknown_expiry_available_count"] == 1
    assert [l["lot_id"] for l in body["lots"]] == [lot_2d["lot_id"], lot_5d["lot_id"]]
    assert body["lots"][0]["days_until_expiry"] == 2
    assert body["lots"][1]["days_until_expiry"] == 5


def test_lot_traceability_and_recall_simulation_and_ui() -> None:
    today = date(2026, 12, 16)
    lot = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "PEANUT-BUTTER-16OZ",
            "item_name": "Peanut Butter 16oz",
            "quantity": 25,
            "unit": "jar",
            "storage_location": "Dry Shelf A1",
            "received_by": "staff-carol",
            "batch_code": "PB-9981",
            "best_by_date": (today + timedelta(days=3)).isoformat(),
            "as_of": today.isoformat(),
        },
    ).json()
    lot_id = lot["lot_id"]

    # Reserve and distribute some jars
    res = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/reserve",
        json={
            "quantity": 3,
            "reference_id": "APPT-501",
            "actor": "staff-carol",
            "household_ref": "HH-101",
            "as_of": today.isoformat(),
        },
    ).json()
    client.post(
        f"/api/v1/food-safety/lots/{lot_id}/distribute",
        json={
            "quantity": 2,
            "reference_id": "DIST-501",
            "actor": "staff-carol",
            "household_ref": "HH-101",
            "reservation_id": res["reservation_id"],
            "as_of": today.isoformat(),
        },
    )

    # Record inspection
    client.post(
        f"/api/v1/food-safety/lots/{lot_id}/inspections",
        json={
            "inspector": "qa-dan",
            "condition": "good",
            "passed": True,
            "notes": "Seals intact",
        },
    )

    # Simulate recall (dry-run must NOT mutate lot state)
    sim = client.post(
        "/api/v1/food-safety/recalls/simulate",
        json={"batch_code": "PB-9981"},
    )
    assert sim.status_code == 200
    assert sim.json()["dry_run"] is True
    assert lot_id in sim.json()["impacted_lot_ids"]
    assert client.get(f"/api/v1/food-safety/lots/{lot_id}").json()["state"] == "available"

    # Initiate recall
    rec = client.post(
        "/api/v1/food-safety/recalls",
        json={
            "reason": "FDA voluntary allergen recall",
            "initiated_by": "director-eva",
            "batch_code": "PB-9981",
            "notice_ref": "FDA-2026-884",
        },
    )
    assert rec.status_code == 201

    # Verify full traceability endpoint
    trace = client.get(f"/api/v1/food-safety/lots/{lot_id}/traceability")
    assert trace.status_code == 200
    tdata = trace.json()
    assert tdata["lot"]["state"] == "recalled"
    assert tdata["lot"]["allocatable"] is False
    assert len(tdata["reservations"]) == 1
    assert len(tdata["distributions"]) == 1
    assert len(tdata["inspections"]) == 1
    assert len(tdata["recalls"]) == 1
    assert len(tdata["audit_log"]) >= 3

    # Verify UI renders cleanly with PR 07 / Expiring Soon watch
    ui_resp = client.get("/ui/food-safety")
    assert ui_resp.status_code == 200
    assert "Expiring Soon (7-Day FEFO Watch)" in ui_resp.text
    assert "PR 07 (PR 1.36)" in ui_resp.text
    assert "PB-9981" in ui_resp.text
