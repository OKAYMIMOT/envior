"""Comprehensive unit & API tests for PR QA-26 — Advanced Food Inventory and Traceability."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.inventory_service import inventory_service
from app.main import app


@pytest.fixture(autouse=True)
def reset_inventory():
    inventory_service.reset()
    yield
    inventory_service.reset()


client = TestClient(app)


def _receive(
    sku: str = "BEANS-15OZ",
    item_name: str = "Black Beans 15oz",
    category: str = "canned",
    quantity: float = 20.0,
    storage_location: str = "DRY-A1",
    expiration_date: str | None = None,
    lot_number: str = "LOT-001",
    batch_id: str = "BATCH-01",
    supplier_name: str = "Valley Foods",
    donation_source: str = "Big Bear Drive",
    source_type: str = "donation",
    unit_of_measure: str = "ea",
    condition: str = "good",
):
    payload = {
        "sku": sku,
        "item_name": item_name,
        "category": category,
        "quantity": quantity,
        "storage_location": storage_location,
        "lot_number": lot_number,
        "batch_id": batch_id,
        "supplier_name": supplier_name,
        "donation_source": donation_source,
        "source_type": source_type,
        "unit_of_measure": unit_of_measure,
        "condition": condition,
        "actor": "receiver-1",
    }
    if expiration_date is not None:
        payload["expiration_date"] = expiration_date
    res = client.post("/api/v1/inventory/lots", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_health_and_ui_routes():
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    for path in ("/", "/ui"):
        ui = client.get(path)
        assert ui.status_code == 200
        assert "Harborlight" in ui.text


def test_receive_metadata_and_filtering():
    exp = (date.today() + timedelta(days=30)).isoformat()
    lot = _receive(
        sku="MILK-1GAL",
        item_name="Whole Milk 1 Gal",
        category="dairy",
        unit_of_measure="gallon",
        storage_location="COOLER-1",
        expiration_date=exp,
        supplier_name="Mountain Dairy",
        donation_source="Local Co-op",
        source_type="tefap",
    )
    assert lot["sku"] == "MILK-1GAL"
    assert lot["category"] == "dairy"
    assert lot["unit_of_measure"] == "gallon"
    assert lot["supplier_name"] == "Mountain Dairy"
    assert lot["donation_source"] == "Local Co-op"
    assert lot["source_type"] == "tefap"
    assert lot["storage_location"] == "COOLER-1"
    assert lot["lot_number"] == "LOT-001"
    assert lot["batch_id"] == "BATCH-01"
    assert lot["expiration_date"] == exp
    assert lot["quantity_on_hand"] == 20.0
    assert lot["quantity_available"] == 20.0
    assert lot["version"] == 1

    listed = client.get("/api/v1/inventory/lots", params={"category": "dairy", "storage_location": "COOLER-1"})
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_fefo_prioritizes_earliest_expiration_and_blocks_expired_recalled_quarantined():
    today = date.today()
    expired = _receive(lot_number="LOT-EXP", quantity=10, expiration_date=(today - timedelta(days=1)).isoformat())
    soon = _receive(lot_number="LOT-SOON", quantity=5, expiration_date=(today + timedelta(days=5)).isoformat())
    later = _receive(lot_number="LOT-LATER", quantity=10, expiration_date=(today + timedelta(days=20)).isoformat())
    no_exp = _receive(lot_number="LOT-NOEXP", quantity=10, expiration_date=None)
    quarantined = _receive(lot_number="LOT-Q", quantity=10, expiration_date=(today + timedelta(days=2)).isoformat())
    recalled = _receive(lot_number="LOT-R", quantity=10, expiration_date=(today + timedelta(days=1)).isoformat())

    assert client.post(
        f"/api/v1/inventory/lots/{quarantined['id']}/quarantine",
        json={"reason": "Temp excursion", "actor": "qa-lead"},
    ).status_code == 200
    assert client.post(
        f"/api/v1/inventory/lots/{recalled['id']}/recall",
        json={"reason": "FDA recall #123", "actor": "qa-lead", "reference_id": "FDA-123"},
    ).status_code == 200

    # Check FEFO eligible list excludes expired, quarantined, recalled and orders soon -> later -> no_exp
    fefo = client.get("/api/v1/inventory/fefo/BEANS-15OZ").json()
    assert [l["lot_number"] for l in fefo] == ["LOT-SOON", "LOT-LATER", "LOT-NOEXP"]

    # Allocate 18 units -> should take 5 from LOT-SOON, 10 from LOT-LATER, 3 from LOT-NOEXP
    alloc_res = client.post(
        "/api/v1/inventory/allocations",
        json={"sku": "BEANS-15OZ", "quantity": 18, "reference_id": "DIST-100", "actor": "staff-1"},
    )
    assert alloc_res.status_code == 201, alloc_res.text
    alloc = alloc_res.json()
    assert alloc["total_allocated"] == 18.0
    assert [(line["lot_number"], line["quantity"]) for line in alloc["lines"]] == [
        ("LOT-SOON", 5.0),
        ("LOT-LATER", 10.0),
        ("LOT-NOEXP", 3.0),
    ]

    # Verify expired, quarantined, and recalled lots were untouched
    assert client.get(f"/api/v1/inventory/lots/{expired['id']}").json()["quantity_on_hand"] == 10.0
    assert client.get(f"/api/v1/inventory/lots/{quarantined['id']}").json()["quantity_on_hand"] == 10.0
    assert client.get(f"/api/v1/inventory/lots/{recalled['id']}").json()["quantity_on_hand"] == 10.0


def test_manual_exception_override_requires_authorization_and_audits():
    today = date.today()
    _receive(sku="PASTA-1LB", lot_number="LOT-PAST", quantity=10, expiration_date=(today - timedelta(days=2)).isoformat())

    # Without override -> insufficient stock (409)
    res_block = client.post(
        "/api/v1/inventory/allocations",
        json={"sku": "PASTA-1LB", "quantity": 5, "reference_id": "DIST-200", "actor": "staff-1"},
    )
    assert res_block.status_code == 409

    # With override flag but missing authorization -> 403
    res_unauth = client.post(
        "/api/v1/inventory/allocations",
        json={
            "sku": "PASTA-1LB",
            "quantity": 5,
            "reference_id": "DIST-200",
            "actor": "staff-1",
            "allow_expired_override": True,
        },
    )
    assert res_unauth.status_code == 403

    # With full authorization -> 201 and recorded in audit history
    res_ok = client.post(
        "/api/v1/inventory/allocations",
        json={
            "sku": "PASTA-1LB",
            "quantity": 5,
            "reference_id": "DIST-200",
            "actor": "staff-1",
            "allow_expired_override": True,
            "override_authorized_by": "director-jane",
            "override_reason": "Dry pasta past best-by date, approved per pantry policy",
        },
    )
    assert res_ok.status_code == 201
    hist = client.get("/api/v1/inventory/history", params={"sku": "PASTA-1LB", "movement_type": "allocate"}).json()
    assert len(hist) == 1
    assert hist[0]["override_authorized_by"] == "director-jane"
    assert "best-by" in hist[0]["override_reason"]


def test_adjustments_damage_and_transfers():
    lot = _receive(quantity=30, storage_location="DRY-A1", lot_number="LOT-T1")

    # Positive adjustment
    adj = client.post(
        f"/api/v1/inventory/lots/{lot['id']}/adjust",
        json={"quantity_delta": 5, "reason": "Found extra case", "actor": "mgr-1", "expected_version": 1},
    )
    assert adj.status_code == 200
    assert adj.json()["quantity_on_hand"] == 35.0
    assert adj.json()["version"] == 2

    # Optimistic concurrency conflict with stale version=1 -> 409
    stale = client.post(
        f"/api/v1/inventory/lots/{lot['id']}/adjust",
        json={"quantity_delta": -1, "reason": "Stale update", "actor": "mgr-2", "expected_version": 1},
    )
    assert stale.status_code == 409

    # Record damage
    dmg = client.post(
        f"/api/v1/inventory/lots/{lot['id']}/damage",
        json={"quantity": 4, "reason": "Dented cans", "actor": "staff-2"},
    )
    assert dmg.status_code == 200
    assert dmg.json()["quantity_on_hand"] == 31.0
    assert dmg.json()["quantity_damaged"] == 4.0

    # Transfer 11 units to DRY-B2
    trf = client.post(
        f"/api/v1/inventory/lots/{lot['id']}/transfer",
        json={"quantity": 11, "target_location": "DRY-B2", "actor": "staff-2", "reason": "Restock front shelf"},
    )
    assert trf.status_code == 200
    data = trf.json()
    assert data["source_lot"]["quantity_on_hand"] == 20.0
    assert data["destination_lot"]["quantity_on_hand"] == 11.0
    assert data["destination_lot"]["storage_location"] == "DRY-B2"
    assert data["destination_lot"]["lot_number"] == "LOT-T1"


def test_reservations_release_and_allocate():
    lot = _receive(sku="RICE-5LB", quantity=15, expiration_date=(date.today() + timedelta(days=90)).isoformat())

    # Reserve 10
    res = client.post(
        "/api/v1/inventory/reservations",
        json={"sku": "RICE-5LB", "quantity": 10, "reference_id": "PKG-1", "actor": "staff-1"},
    )
    assert res.status_code == 201
    res_id = res.json()["id"]

    lot_state = client.get(f"/api/v1/inventory/lots/{lot['id']}").json()
    assert lot_state["quantity_on_hand"] == 15.0
    assert lot_state["quantity_reserved"] == 10.0
    assert lot_state["quantity_available"] == 5.0

    # Release reservation
    rel = client.post(f"/api/v1/inventory/reservations/{res_id}/release", params={"actor": "staff-1"})
    assert rel.status_code == 200
    assert rel.json()["status"] == "released"
    assert client.get(f"/api/v1/inventory/lots/{lot['id']}").json()["quantity_available"] == 15.0

    # Reserve 8 and convert to allocation
    res2 = client.post(
        "/api/v1/inventory/reservations",
        json={"sku": "RICE-5LB", "quantity": 8, "reference_id": "PKG-2", "actor": "staff-1"},
    ).json()
    alloc = client.post(f"/api/v1/inventory/reservations/{res2['id']}/allocate", params={"actor": "staff-1"})
    assert alloc.status_code == 200
    assert alloc.json()["total_allocated"] == 8.0

    final_lot = client.get(f"/api/v1/inventory/lots/{lot['id']}").json()
    assert final_lot["quantity_on_hand"] == 7.0
    assert final_lot["quantity_reserved"] == 0.0
    assert final_lot["quantity_available"] == 7.0


def test_stock_count_and_reconciliation():
    lot = _receive(sku="SOUP-12OZ", quantity=25)

    cnt = client.post(
        "/api/v1/inventory/stock-counts",
        json={
            "items": [{"lot_id": lot["id"], "counted_quantity": 22}],
            "actor": "auditor-1",
            "notes": "Weekly cycle count",
        },
    )
    assert cnt.status_code == 201
    cnt_data = cnt.json()
    assert cnt_data["variances"][0]["variance"] == -3.0
    assert cnt_data["reconciled"] is False

    rec = client.post(
        f"/api/v1/inventory/stock-counts/{cnt_data['id']}/reconcile",
        json={"actor": "mgr-1", "reason": "Cycle count reconciliation"},
    )
    assert rec.status_code == 200
    assert rec.json()["reconciled"] is True

    updated_lot = client.get(f"/api/v1/inventory/lots/{lot['id']}").json()
    assert updated_lot["quantity_on_hand"] == 22.0

    hist = client.get("/api/v1/inventory/history", params={"lot_id": lot["id"], "movement_type": "reconcile"}).json()
    assert len(hist) == 1
    assert hist[0]["quantity_delta"] == -3.0


def test_concurrent_allocations_prevent_over_allocation():
    _receive(sku="OATS-18OZ", quantity=10, expiration_date=(date.today() + timedelta(days=60)).isoformat())

    def attempt(i: int) -> int:
        res = client.post(
            "/api/v1/inventory/allocations",
            json={"sku": "OATS-18OZ", "quantity": 4, "reference_id": f"CONC-{i}", "actor": f"worker-{i}"},
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(attempt, range(6)))

    # With 10 units and 4 units per allocation, exactly 2 succeed (8 allocated) and 4 fail with 409
    assert codes.count(201) == 2
    assert codes.count(409) == 4

    lots = client.get("/api/v1/inventory/lots", params={"sku": "OATS-18OZ"}).json()
    assert lots[0]["quantity_on_hand"] == 2.0
