"""Unit, API, concurrency, and reconciliation tests for PR 1.6 (6.3 Inventory ledger)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.inventory_ledger import (
    InsufficientStockError,
    InventoryLedgerService,
    MovementType,
    ReasonCode,
)
from app.main import create_app


def _make_client() -> TestClient:
    return TestClient(create_app())


def test_canonical_quantities_and_item_filters() -> None:
    client = _make_client()

    r1 = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "DRY-BEANS-1LB",
            "name": "Pinto Beans (1 lb)",
            "category": "Dry Goods",
            "unit": "bag",
            "location": "Main Pantry",
            "min_threshold": 15,
            "initial_on_hand": 20,
            "actor_id": "staff-ana",
        },
    )
    assert r1.status_code == 201
    item = r1.json()
    assert item["on_hand"] == 20
    assert item["reserved"] == 0
    assert item["available"] == 20
    assert item["low_stock"] is False

    # Reserve 8 -> available becomes 12 (<= min_threshold 15 -> low_stock=True)
    res = client.post(
        "/api/v1/inventory/movements",
        headers={"Idempotency-Key": "res-001"},
        json={
            "item_id": item["item_id"],
            "movement_type": "reserve",
            "quantity": 8,
            "actor_id": "staff-ana",
            "note": "Reserved for Tuesday pickup",
        },
    )
    assert res.status_code == 200
    updated = res.json()["item"]
    assert updated["on_hand"] == 20
    assert updated["reserved"] == 8
    assert updated["available"] == 12
    assert updated["low_stock"] is True

    low_list = client.get("/api/v1/inventory/items", params={"low_stock_only": "true"})
    assert low_list.status_code == 200
    assert low_list.json()["count"] == 1
    assert low_list.json()["items"][0]["sku"] == "DRY-BEANS-1LB"


def test_full_movement_lifecycle_and_reconciliation() -> None:
    client = _make_client()
    item_id = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "CANNED-SOUP-12OZ",
            "name": "Vegetable Soup",
            "category": "Canned",
            "unit": "can",
            "location": "Shelf A",
            "min_threshold": 5,
            "initial_on_hand": 10,
            "actor_id": "staff-ben",
        },
    ).json()["item_id"]

    # Receive +15 -> on_hand=25, reserved=0, available=25
    assert (
        client.post(
            "/api/v1/inventory/movements",
            json={
                "item_id": item_id,
                "movement_type": "receive",
                "quantity": 15,
                "actor_id": "staff-ben",
                "reason_code": "donation_receipt",
            },
        ).status_code
        == 200
    )

    # Reserve 10 -> on_hand=25, reserved=10, available=15
    assert (
        client.post(
            "/api/v1/inventory/movements",
            json={
                "item_id": item_id,
                "movement_type": "reserve",
                "quantity": 10,
                "actor_id": "staff-ben",
            },
        ).status_code
        == 200
    )

    # Release 3 -> on_hand=25, reserved=7, available=18
    assert (
        client.post(
            "/api/v1/inventory/movements",
            json={
                "item_id": item_id,
                "movement_type": "release",
                "quantity": 3,
                "actor_id": "staff-ben",
            },
        ).status_code
        == 200
    )

    # Distribute 7 from reservation -> on_hand=18, reserved=0, available=18
    dist = client.post(
        "/api/v1/inventory/movements",
        json={
            "item_id": item_id,
            "movement_type": "distribute",
            "quantity": 7,
            "actor_id": "staff-ben",
            "from_reservation": True,
        },
    )
    assert dist.status_code == 200
    assert dist.json()["item"]["on_hand"] == 18
    assert dist.json()["item"]["reserved"] == 0

    # Write-off 2 damaged -> on_hand=16
    wo = client.post(
        "/api/v1/inventory/movements",
        json={
            "item_id": item_id,
            "movement_type": "write_off",
            "quantity": 2,
            "actor_id": "staff-ben",
            "reason_code": "damage",
            "note": "Dented cans",
        },
    )
    assert wo.status_code == 200
    assert wo.json()["item"]["on_hand"] == 16

    # Cycle count adjustment -1 -> on_hand=15
    adj = client.post(
        "/api/v1/inventory/movements",
        json={
            "item_id": item_id,
            "movement_type": "adjust",
            "quantity": -1,
            "actor_id": "staff-ben",
            "reason_code": "cycle_count",
        },
    )
    assert adj.status_code == 200
    assert adj.json()["item"]["on_hand"] == 15

    # Correction +2 -> on_hand=17
    corr = client.post(
        "/api/v1/inventory/movements",
        json={
            "item_id": item_id,
            "movement_type": "correction",
            "quantity": 2,
            "actor_id": "staff-ben",
            "reason_code": "data_correction",
        },
    )
    assert corr.status_code == 200
    assert corr.json()["item"]["on_hand"] == 17

    # Reconcile proves stored balance == sum of all ledger movements
    recon = client.get("/api/v1/inventory/reconcile")
    assert recon.status_code == 200
    body = recon.json()
    assert body["reconciled"] is True
    assert body["discrepancies"] == 0
    assert body["items"][0]["stored_on_hand"] == 17
    assert body["items"][0]["ledger_on_hand"] == 17


def test_prevents_negative_stock_missing_reason_and_double_decrement() -> None:
    client = _make_client()
    item_id = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "OATMEAL-BOX",
            "name": "Rolled Oats",
            "category": "Breakfast",
            "unit": "box",
            "location": "Main Pantry",
            "initial_on_hand": 5,
            "actor_id": "staff-claire",
        },
    ).json()["item_id"]

    # Manual adjustment without reason_code must fail
    no_reason = client.post(
        "/api/v1/inventory/movements",
        json={
            "item_id": item_id,
            "movement_type": "adjust",
            "quantity": -1,
            "actor_id": "staff-claire",
        },
    )
    assert no_reason.status_code == 400

    # Over-reservation must fail with 409
    over_res = client.post(
        "/api/v1/inventory/movements",
        json={
            "item_id": item_id,
            "movement_type": "reserve",
            "quantity": 6,
            "actor_id": "staff-claire",
        },
    )
    assert over_res.status_code == 409

    # Idempotent distribution prevents double decrement
    first = client.post(
        "/api/v1/inventory/movements",
        headers={"Idempotency-Key": "dist-idem-1"},
        json={
            "item_id": item_id,
            "movement_type": "distribute",
            "quantity": 3,
            "actor_id": "staff-claire",
        },
    )
    assert first.status_code == 200
    assert first.json()["item"]["on_hand"] == 2
    assert first.json()["idempotent_replay"] is False

    replay = client.post(
        "/api/v1/inventory/movements",
        headers={"Idempotency-Key": "dist-idem-1"},
        json={
            "item_id": item_id,
            "movement_type": "distribute",
            "quantity": 3,
            "actor_id": "staff-claire",
        },
    )
    assert replay.status_code == 200
    assert replay.json()["item"]["on_hand"] == 2
    assert replay.json()["idempotent_replay"] is True

    # Reusing same idempotency key with different payload -> 409 Conflict
    conflict = client.post(
        "/api/v1/inventory/movements",
        headers={"Idempotency-Key": "dist-idem-1"},
        json={
            "item_id": item_id,
            "movement_type": "distribute",
            "quantity": 1,
            "actor_id": "staff-claire",
        },
    )
    assert conflict.status_code == 409


def test_atomic_transfer_between_locations_and_reconciliation() -> None:
    client = _make_client()
    src_id = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "MILK-SHELF-1L",
            "name": "Shelf-Stable Milk",
            "category": "Dairy",
            "unit": "carton",
            "location": "Warehouse",
            "initial_on_hand": 30,
            "actor_id": "staff-dan",
        },
    ).json()["item_id"]

    xfer = client.post(
        "/api/v1/inventory/transfers",
        headers={"Idempotency-Key": "xfer-001"},
        json={
            "source_item_id": src_id,
            "destination_location": "Distribution Floor",
            "quantity": 12,
            "actor_id": "staff-dan",
            "note": "Morning restock",
        },
    )
    assert xfer.status_code == 200
    data = xfer.json()
    assert data["source_item"]["on_hand"] == 18
    assert data["destination_item"]["on_hand"] == 12
    assert data["destination_item"]["location"] == "Distribution Floor"
    assert len(data["movements"]) == 2

    # Replay transfer with same key -> no double transfer
    replay = client.post(
        "/api/v1/inventory/transfers",
        headers={"Idempotency-Key": "xfer-001"},
        json={
            "source_item_id": src_id,
            "destination_location": "Distribution Floor",
            "quantity": 12,
            "actor_id": "staff-dan",
            "note": "Morning restock",
        },
    )
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    assert client.get(f"/api/v1/inventory/items/{src_id}").json()["on_hand"] == 18

    # Reconciliation passes for both locations
    recon = client.get("/api/v1/inventory/reconcile").json()
    assert recon["reconciled"] is True
    assert recon["checked_items"] == 2
    assert recon["discrepancies"] == 0


def test_concurrent_reservations_prevent_over_allocation() -> None:
    ledger = InventoryLedgerService()
    item = ledger.create_item(
        sku="RICE-2LB",
        name="Long Grain Rice (2 lb)",
        category="Dry Goods",
        unit="bag",
        location="Main Pantry",
        initial_on_hand=10,
        actor_id="staff-lead",
    )

    def _try_reserve(idx: int) -> bool:
        try:
            ledger.record_movement(
                item_id=item.item_id,
                movement_type=MovementType.RESERVE,
                quantity=2,
                actor_id=f"worker-{idx}",
                reason_code=ReasonCode.HOUSEHOLD_RESERVATION,
                idempotency_key=f"concurrent-res-{idx}",
            )
            return True
        except InsufficientStockError:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(_try_reserve, range(20)))

    assert sum(1 for ok in results if ok) == 5
    assert sum(1 for ok in results if not ok) == 15

    final_item = ledger.get_item(item.item_id)
    assert final_item.on_hand == 10
    assert final_item.reserved == 10
    assert final_item.available == 0

    recon = ledger.reconcile(item.item_id)
    assert recon["reconciled"] is True
    assert recon["discrepancies"] == 0


def test_inventory_ui_view_mounts_and_renders() -> None:
    client = _make_client()
    client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "APPLES-BAG",
            "name": "Fresh Apples",
            "category": "Produce",
            "unit": "bag",
            "location": "Cold Storage",
            "min_threshold": 5,
            "initial_on_hand": 12,
            "actor_id": "staff-ui",
        },
    )
    resp = client.get("/ui/inventory")
    assert resp.status_code == 200
    assert "PR 1.6" in resp.text
    assert "Fresh Apples" in resp.text
    assert "Reconciled (0 discrepancies)" in resp.text
