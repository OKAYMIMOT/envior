"""Unit and API tests for PR 1.7 — 6.4 Lot, expiration, food safety, and recall."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.food_safety import food_safety_service
from app.main import create_app


@pytest.fixture(autouse=True)
def reset_food_safety_state() -> None:
    food_safety_service.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_create_lot_preserves_unknown_batch_and_expiry_without_fabrication(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "CANNED-BEANS-15OZ",
            "item_name": "Black Beans 15oz",
            "quantity": 40,
            "unit": "cans",
            "storage_location": "Dry Shelf A2",
            "received_by": "staff-maria",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["batch_code"] is None
    assert data["batch_unknown"] is True
    assert data["expiration_date"] is None
    assert data["best_by_date"] is None
    assert data["expiry_unknown"] is True
    assert data["state"] == "available"
    assert data["allocatable"] is True


def test_fefo_recommendations_order_by_earliest_expiry_and_exclude_blocked(client: TestClient) -> None:
    # Lot 1: expires later
    l_late = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "MILK-1GAL",
            "item_name": "Whole Milk 1 Gal",
            "quantity": 10,
            "unit": "jugs",
            "storage_location": "Cooler 1",
            "received_by": "staff-1",
            "batch_code": "M-LATE",
            "expiration_date": "2026-12-28",
            "as_of": "2026-12-16",
        },
    ).json()

    # Lot 2: expires sooner (should be picked first)
    l_soon = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "MILK-1GAL",
            "item_name": "Whole Milk 1 Gal",
            "quantity": 6,
            "unit": "jugs",
            "storage_location": "Cooler 1",
            "received_by": "staff-1",
            "batch_code": "M-SOON",
            "expiration_date": "2026-12-20",
            "as_of": "2026-12-16",
        },
    ).json()

    # Lot 3: undated (should be picked after dated lots)
    l_undated = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "MILK-1GAL",
            "item_name": "Whole Milk 1 Gal",
            "quantity": 5,
            "unit": "jugs",
            "storage_location": "Cooler 2",
            "received_by": "staff-1",
            "as_of": "2026-12-16",
        },
    ).json()

    # Lot 4: expired (must be excluded)
    client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "MILK-1GAL",
            "item_name": "Whole Milk 1 Gal",
            "quantity": 8,
            "unit": "jugs",
            "storage_location": "Cooler 1",
            "received_by": "staff-1",
            "batch_code": "M-EXP",
            "expiration_date": "2026-12-10",
            "as_of": "2026-12-16",
        },
    )

    # Lot 5: held/quarantined (must be excluded)
    l_held = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "MILK-1GAL",
            "item_name": "Whole Milk 1 Gal",
            "quantity": 12,
            "unit": "jugs",
            "storage_location": "Cooler 1",
            "received_by": "staff-1",
            "batch_code": "M-HELD",
            "expiration_date": "2026-12-18",
            "as_of": "2026-12-16",
        },
    ).json()
    client.post(
        f"/api/v1/food-safety/lots/{l_held['lot_id']}/state",
        json={"new_state": "held", "actor": "staff-1", "reason": "Seal check"},
    )

    fefo = client.get(
        "/api/v1/food-safety/fefo",
        params={"sku": "MILK-1GAL", "quantity_needed": 25, "as_of": "2026-12-16"},
    )
    assert fefo.status_code == 200
    body = fefo.json()
    assert [p["lot_id"] for p in body["picks"]] == [l_soon["lot_id"], l_late["lot_id"], l_undated["lot_id"]]
    assert [p["recommended_quantity"] for p in body["picks"]] == [6, 10, 5]
    assert body["quantity_recommended"] == 21
    assert body["shortfall"] == 4


def test_blocked_stock_cannot_be_reserved_or_distributed(client: TestClient) -> None:
    lot = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "YOGURT-32OZ",
            "item_name": "Plain Yogurt",
            "quantity": 20,
            "unit": "tubs",
            "storage_location": "Cooler 2",
            "received_by": "staff-1",
            "batch_code": "Y-100",
            "expiration_date": "2026-12-20",
            "as_of": "2026-12-16",
        },
    ).json()
    lot_id = lot["lot_id"]

    # 1) Expired as_of check blocks even before manual state flip
    r_exp_res = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/reserve",
        json={"quantity": 2, "reference_id": "CASE-1", "actor": "staff-1", "as_of": "2026-12-25"},
    )
    assert r_exp_res.status_code == 409
    r_exp_dist = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/distribute",
        json={"quantity": 2, "reference_id": "CASE-1", "actor": "staff-1", "as_of": "2026-12-25"},
    )
    assert r_exp_dist.status_code == 409

    # 2) Held/quarantined blocks reserve and distribute
    client.post(
        f"/api/v1/food-safety/lots/{lot_id}/state",
        json={"new_state": "held", "actor": "staff-1", "reason": "Suspected spoilage"},
    )
    assert (
        client.post(
            f"/api/v1/food-safety/lots/{lot_id}/reserve",
            json={"quantity": 1, "reference_id": "CASE-2", "actor": "staff-1", "as_of": "2026-12-16"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/v1/food-safety/lots/{lot_id}/distribute",
            json={"quantity": 1, "reference_id": "CASE-2", "actor": "staff-1", "as_of": "2026-12-16"},
        ).status_code
        == 409
    )

    # 3) Recalled blocks reserve/distribute AND cannot return to available
    client.post(
        f"/api/v1/food-safety/lots/{lot_id}/state",
        json={"new_state": "recalled", "actor": "director", "reason": "FDA notice"},
    )
    assert (
        client.post(
            f"/api/v1/food-safety/lots/{lot_id}/state",
            json={"new_state": "available", "actor": "director", "reason": "Attempt reopen"},
        ).status_code
        == 409
    )


def test_recall_simulation_and_execution_traceability(client: TestClient) -> None:
    lot = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "PEANUT-BUTTER-16OZ",
            "item_name": "Peanut Butter 16oz",
            "quantity": 30,
            "unit": "jars",
            "storage_location": "Dry Shelf B1",
            "received_by": "staff-1",
            "batch_code": "PB-9988",
            "expiration_date": "2027-06-01",
            "as_of": "2026-12-16",
        },
    ).json()
    lot_id = lot["lot_id"]

    # Create a second lot with unknown batch_code of the same SKU
    unknown_lot = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "PEANUT-BUTTER-16OZ",
            "item_name": "Peanut Butter 16oz",
            "quantity": 5,
            "unit": "jars",
            "storage_location": "Dry Shelf B1",
            "received_by": "staff-1",
            "as_of": "2026-12-16",
        },
    ).json()

    # Reserve 4 jars for HH-101, distribute 3 jars to HH-102
    res = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/reserve",
        json={
            "quantity": 4,
            "reference_id": "DIST-SLOT-1",
            "household_ref": "HH-101",
            "actor": "staff-1",
            "as_of": "2026-12-16",
        },
    )
    assert res.status_code == 201

    dist = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/distribute",
        json={
            "quantity": 3,
            "reference_id": "DIST-SLOT-2",
            "household_ref": "HH-102",
            "actor": "staff-1",
            "as_of": "2026-12-16",
        },
    )
    assert dist.status_code == 201

    # Dry-run simulation must identify impacted stock without mutating state
    sim = client.post(
        "/api/v1/food-safety/recalls/simulate",
        json={"batch_code": "PB-9988", "sku": "PEANUT-BUTTER-16OZ"},
    )
    assert sim.status_code == 200
    sim_data = sim.json()
    assert sim_data["dry_run"] is True
    assert sim_data["impacted_lot_ids"] == [lot_id]
    assert len(sim_data["impacted_reservations"]) == 1
    assert sim_data["impacted_reservations"][0]["household_ref"] == "HH-101"
    assert len(sim_data["impacted_distributions"]) == 1
    assert sim_data["impacted_distributions"][0]["household_ref"] == "HH-102"
    assert any(unknown_lot["lot_id"] in note for note in sim_data["unknown_traceability_notes"])
    # Still available after dry-run
    assert client.get(f"/api/v1/food-safety/lots/{lot_id}").json()["state"] == "available"

    # Execute actual recall
    recall = client.post(
        "/api/v1/food-safety/recalls",
        json={
            "reason": "Manufacturer salmonella advisory",
            "initiated_by": "director-lee",
            "batch_code": "PB-9988",
            "sku": "PEANUT-BUTTER-16OZ",
            "notice_ref": "FDA-2026-441",
        },
    )
    assert recall.status_code == 201
    recall_data = recall.json()
    assert recall_data["impacted_lot_ids"] == [lot_id]
    assert recall_data["total_units_distributed"] == 3
    assert recall_data["total_units_reserved"] == 4

    # Lot is now recalled and blocked from further distribution (even fulfilling prior reservation)
    assert client.get(f"/api/v1/food-safety/lots/{lot_id}").json()["state"] == "recalled"
    blocked = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/distribute",
        json={
            "quantity": 4,
            "reference_id": "DIST-SLOT-1",
            "reservation_id": res.json()["reservation_id"],
            "actor": "staff-1",
            "as_of": "2026-12-16",
        },
    )
    assert blocked.status_code == 409


def test_inspection_auto_hold_and_temperature_excursion_and_ui(client: TestClient) -> None:
    lot = client.post(
        "/api/v1/food-safety/lots",
        json={
            "sku": "CHICKEN-FROZEN",
            "item_name": "Frozen Chicken Breast",
            "quantity": 15,
            "unit": "packs",
            "storage_location": "Freezer A",
            "received_by": "staff-2",
            "batch_code": "CHK-77",
            "expiration_date": "2027-03-01",
            "as_of": "2026-12-16",
        },
    ).json()
    lot_id = lot["lot_id"]

    # Failed inspection auto-quarantines lot
    insp = client.post(
        f"/api/v1/food-safety/lots/{lot_id}/inspections",
        json={
            "inspector": "qa-sam",
            "condition": "temperature_excursion",
            "passed": False,
            "notes": "Thawed edges observed",
            "temperature_c": 6.5,
        },
    )
    assert insp.status_code == 201
    assert insp.json()["auto_held"] is True
    assert client.get(f"/api/v1/food-safety/lots/{lot_id}").json()["state"] == "held"

    # Temperature log flags excursion outside [-22, -15] C
    t_ok = client.post(
        "/api/v1/food-safety/temperature-logs",
        json={
            "storage_location": "Freezer A",
            "temperature_c": -18.0,
            "recorded_by": "qa-sam",
            "min_c": -22.0,
            "max_c": -15.0,
        },
    )
    assert t_ok.status_code == 201
    assert t_ok.json()["excursion"] is False

    t_bad = client.post(
        "/api/v1/food-safety/temperature-logs",
        json={
            "storage_location": "Freezer A",
            "temperature_c": -5.0,
            "recorded_by": "qa-sam",
            "min_c": -22.0,
            "max_c": -15.0,
            "notes": "Door left ajar",
        },
    )
    assert t_bad.status_code == 201
    assert t_bad.json()["excursion"] is True

    # UI renders cleanly
    ui_resp = client.get("/ui/food-safety")
    assert ui_resp.status_code == 200
    assert "PR 1.7" in ui_resp.text
    assert lot_id in ui_resp.text
