"""Tests for PR 1.34 — Phase 2: Inventory, food safety, and donations."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.main import create_app
from app.phase2_inventory_safety_donations import phase2_service


STAFF_HEADERS = {"X-Actor-ID": "staff-bb-1", "X-Actor-Role": "staff"}


def _client() -> TestClient:
    phase2_service.reset()
    return TestClient(create_app())


def test_donation_partial_acceptance_idempotency_and_rejected_isolation() -> None:
    client = _client()
    payload = {
        "idempotency_key": "don-key-001",
        "donor_name": "Big Bear Market",
        "sku": "CANNED-SOUP-16OZ",
        "item_name": "Vegetable Soup 16oz",
        "received_quantity": 20,
        "accepted_quantity": 15,
        "rejected_quantity": 5,
        "condition_notes": "5 dented cans rejected",
        "lot_code": "LOT-A1",
        "best_by_date": (date.today() + timedelta(days=90)).isoformat(),
    }
    res1 = client.post("/api/v1/phase2/donations/receive", json=payload, headers=STAFF_HEADERS)
    assert res1.status_code == 201
    body1 = res1.json()
    assert body1["disposition"] == "partially_accepted"
    assert body1["accepted_quantity"] == 15
    assert body1["rejected_quantity"] == 5
    assert body1["posted_to_inventory"] is True
    assert body1["replayed"] is False

    # Replay with same idempotency_key must not double-post
    res2 = client.post("/api/v1/phase2/donations/receive", json=payload, headers=STAFF_HEADERS)
    assert res2.status_code == 201
    body2 = res2.json()
    assert body2["replayed"] is True
    assert body2["donation_id"] == body1["donation_id"]

    # Fully rejected donation never enters available stock
    rej_payload = {
        "idempotency_key": "don-key-002",
        "donor_name": "Walk-in Donor",
        "sku": "CANNED-SOUP-16OZ",
        "item_name": "Vegetable Soup 16oz",
        "received_quantity": 6,
        "accepted_quantity": 0,
        "rejected_quantity": 6,
        "condition_notes": "Expired / swollen cans",
    }
    res_rej = client.post("/api/v1/phase2/donations/receive", json=rej_payload, headers=STAFF_HEADERS)
    assert res_rej.status_code == 201
    assert res_rej.json()["disposition"] == "rejected"
    assert res_rej.json()["posted_to_inventory"] is False
    assert res_rej.json()["lot_id"] is None

    # Ledger reconciles with exactly 15 on-hand
    rec = client.get("/api/v1/phase2/reconciliation").json()
    assert rec["reconciled"] is True
    assert rec["balances"][0]["sku"] == "CANNED-SOUP-16OZ"
    assert rec["balances"][0]["on_hand"] == 15
    assert rec["balances"][0]["available"] == 15


def test_fefo_ordering_and_blocked_lot_reservation_prevention() -> None:
    client = _client()
    later_date = (date.today() + timedelta(days=120)).isoformat()
    sooner_date = (date.today() + timedelta(days=30)).isoformat()

    r_later = client.post(
        "/api/v1/phase2/donations/receive",
        json={
            "idempotency_key": "fefo-later",
            "donor_name": "Donor A",
            "sku": "MILK-1G",
            "item_name": "Whole Milk 1 Gal",
            "received_quantity": 10,
            "accepted_quantity": 10,
            "rejected_quantity": 0,
            "best_by_date": later_date,
            "temperature_f": 37.5,
        },
        headers=STAFF_HEADERS,
    )
    r_sooner = client.post(
        "/api/v1/phase2/donations/receive",
        json={
            "idempotency_key": "fefo-sooner",
            "donor_name": "Donor B",
            "sku": "MILK-1G",
            "item_name": "Whole Milk 1 Gal",
            "received_quantity": 8,
            "accepted_quantity": 8,
            "rejected_quantity": 0,
            "best_by_date": sooner_date,
            "temperature_f": 38.0,
        },
        headers=STAFF_HEADERS,
    )
    sooner_lot_id = r_sooner.json()["lot_id"]
    later_lot_id = r_later.json()["lot_id"]

    fefo = client.get("/api/v1/phase2/inventory/fefo/MILK-1G").json()
    assert fefo["count"] == 2
    assert fefo["fefo_lots"][0]["lot_id"] == sooner_lot_id
    assert fefo["fefo_lots"][1]["lot_id"] == later_lot_id

    # Quarantine the sooner lot; direct reservation must be blocked (409)
    hold_res = client.post(
        f"/api/v1/phase2/lots/{sooner_lot_id}/state",
        json={"new_state": "held", "reason": "Temperature excursion pending review"},
        headers=STAFF_HEADERS,
    )
    assert hold_res.status_code == 200
    assert hold_res.json()["available"] == 0

    blocked_res = client.post(
        "/api/v1/phase2/inventory/reserve",
        json={
            "idempotency_key": "res-blocked-1",
            "sku": "MILK-1G",
            "quantity": 2,
            "lot_id": sooner_lot_id,
            "household_case_id": "case-100",
        },
        headers=STAFF_HEADERS,
    )
    assert blocked_res.status_code == 409

    # Auto-FEFO reservation skips held lot and picks later available lot
    ok_res = client.post(
        "/api/v1/phase2/inventory/reserve",
        json={
            "idempotency_key": "res-ok-1",
            "sku": "MILK-1G",
            "quantity": 4,
            "household_case_id": "case-101",
        },
        headers=STAFF_HEADERS,
    )
    assert ok_res.status_code == 201
    assert ok_res.json()["lot_id"] == later_lot_id


def test_recall_traceability_monetary_separation_and_ui() -> None:
    client = _client()
    don = client.post(
        "/api/v1/phase2/donations/receive",
        json={
            "idempotency_key": "recall-don-1",
            "donor_name": "Regional Food Bank",
            "sku": "PEANUT-BUTTER-16OZ",
            "item_name": "Peanut Butter 16oz",
            "received_quantity": 12,
            "accepted_quantity": 12,
            "rejected_quantity": 0,
            "lot_code": "PB-2026-X",
        },
        headers=STAFF_HEADERS,
    ).json()
    lot_id = don["lot_id"]

    res = client.post(
        "/api/v1/phase2/inventory/reserve",
        json={
            "idempotency_key": "recall-res-1",
            "sku": "PEANUT-BUTTER-16OZ",
            "quantity": 3,
            "lot_id": lot_id,
            "household_case_id": "case-202",
        },
        headers=STAFF_HEADERS,
    )
    assert res.status_code == 201

    recall = client.post(
        "/api/v1/phase2/recalls/simulate",
        json={
            "lot_id": lot_id,
            "reason": "Manufacturer allergen recall notice",
            "execute_recall": True,
        },
        headers=STAFF_HEADERS,
    )
    assert recall.status_code == 200
    rbody = recall.json()
    assert rbody["lot_state"] == "recalled"
    assert rbody["on_hand_impacted"] == 12
    assert rbody["reserved_impacted"] == 3
    assert len(rbody["impacted_reservations"]) == 1
    assert rbody["impacted_reservations"][0]["household_case_id"] == "case-202"

    # Monetary donation is explicitly non-accounting
    mon = client.post(
        "/api/v1/phase2/donations/monetary",
        json={"donor_name": "Local Rotary Club", "amount_usd": 250.0, "reference_note": "Check #4412"},
        headers=STAFF_HEADERS,
    )
    assert mon.status_code == 201
    assert mon.json()["accounting_grade"] is False

    # Unauthorized role rejected
    unauth = client.post(
        "/api/v1/phase2/donations/monetary",
        json={"donor_name": "Anon", "amount_usd": 10.0},
        headers={"X-Actor-ID": "public-1", "X-Actor-Role": "public"},
    )
    assert unauth.status_code == 403

    # Overview and UI view render cleanly
    overview = client.get("/api/v1/phase2/overview")
    assert overview.status_code == 200
    assert overview.json()["pr"] == "PR 1.34"
    assert overview.json()["reconciled"] is True

    ui = client.get("/ui/phase2-inventory-safety-donations")
    assert ui.status_code == 200
    assert "Phase 2 — Inventory, Food Safety &amp; Donations (PR 1.34)" in ui.text
    assert "PEANUT-BUTTER-16OZ" in ui.text
