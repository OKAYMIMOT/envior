"""Pytest suite for PR 1.35 (PR 06 — Inventory ledger and transaction integrity)."""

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


def test_atomic_batch_commit_and_reconciliation() -> None:
    client = _make_client()

    r1 = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "BB-PASTA-01",
            "name": "Whole Wheat Pasta",
            "category": "Dry Goods",
            "unit": "box",
            "location": "Big Bear Main Pantry",
            "min_threshold": 10,
            "initial_on_hand": 25,
            "actor_id": "staff-elena",
        },
    )
    assert r1.status_code == 201
    item1_id = r1.json()["item_id"]

    r2 = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "BB-MILK-01",
            "name": "Shelf-Stable Milk",
            "category": "Dairy",
            "unit": "carton",
            "location": "Big Bear Main Pantry",
            "min_threshold": 12,
            "initial_on_hand": 20,
            "actor_id": "staff-elena",
        },
    )
    assert r2.status_code == 201
    item2_id = r2.json()["item_id"]

    batch_resp = client.post(
        "/api/v1/inventory/integrity/batch",
        headers={"Idempotency-Key": "batch-key-001"},
        json={
            "actor_id": "staff-marco",
            "movements": [
                {
                    "item_id": item1_id,
                    "movement_type": "reserve",
                    "quantity": 5,
                    "note": "Household #104 box",
                },
                {
                    "item_id": item2_id,
                    "movement_type": "distribute",
                    "quantity": 4,
                    "note": "Walk-in distribution",
                },
            ],
        },
    )
    assert batch_resp.status_code == 200
    body = batch_resp.json()
    assert body["movement_count"] == 2
    assert body["idempotent_replay"] is False

    # Verify canonical balances
    i1 = client.get(f"/api/v1/inventory/items/{item1_id}").json()
    assert i1["on_hand"] == 25
    assert i1["reserved"] == 5
    assert i1["available"] == 20

    i2 = client.get(f"/api/v1/inventory/items/{item2_id}").json()
    assert i2["on_hand"] == 16
    assert i2["reserved"] == 0
    assert i2["available"] == 16

    # Idempotent replay returns cached response without mutating stock again
    replay = client.post(
        "/api/v1/inventory/integrity/batch",
        headers={"Idempotency-Key": "batch-key-001"},
        json={
            "actor_id": "staff-marco",
            "movements": [
                {
                    "item_id": item1_id,
                    "movement_type": "reserve",
                    "quantity": 5,
                    "note": "Household #104 box",
                },
                {
                    "item_id": item2_id,
                    "movement_type": "distribute",
                    "quantity": 4,
                    "note": "Walk-in distribution",
                },
            ],
        },
    )
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    assert client.get(f"/api/v1/inventory/items/{item2_id}").json()["on_hand"] == 16

    # Same idempotency key with different payload -> 409 conflict
    conflict = client.post(
        "/api/v1/inventory/integrity/batch",
        headers={"Idempotency-Key": "batch-key-001"},
        json={
            "actor_id": "staff-marco",
            "movements": [
                {
                    "item_id": item1_id,
                    "movement_type": "reserve",
                    "quantity": 1,
                }
            ],
        },
    )
    assert conflict.status_code == 409


def test_atomic_batch_rollback_on_partial_failure() -> None:
    client = _make_client()

    item1_id = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "BB-RICE-02",
            "name": "Brown Rice 2lb",
            "category": "Grains",
            "unit": "bag",
            "location": "Big Bear Main Pantry",
            "min_threshold": 5,
            "initial_on_hand": 10,
            "actor_id": "staff-elena",
        },
    ).json()["item_id"]

    item2_id = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "BB-SOUP-02",
            "name": "Lentil Soup",
            "category": "Canned",
            "unit": "can",
            "location": "Big Bear Main Pantry",
            "min_threshold": 5,
            "initial_on_hand": 3,
            "actor_id": "staff-elena",
        },
    ).json()["item_id"]

    # Movement #1 would succeed (reserve 4 of 10), Movement #2 fails (reserve 5 of 3)
    resp = client.post(
        "/api/v1/inventory/integrity/batch",
        json={
            "actor_id": "staff-marco",
            "movements": [
                {"item_id": item1_id, "movement_type": "reserve", "quantity": 4},
                {"item_id": item2_id, "movement_type": "reserve", "quantity": 5},
            ],
        },
    )
    assert resp.status_code == 409

    # Item 1 MUST be completely rolled back (reserved remains 0, available remains 10)
    i1 = client.get(f"/api/v1/inventory/items/{item1_id}").json()
    assert i1["on_hand"] == 10
    assert i1["reserved"] == 0
    assert i1["available"] == 10

    # Ledger still reconciles with 0 discrepancies
    audit = client.get("/api/v1/inventory/integrity/audit").json()
    assert audit["integrity_passed"] is True
    assert audit["summary"]["reconciliation_discrepancies"] == 0


def test_concurrent_reservations_never_over_reserve_or_go_negative() -> None:
    ledger = InventoryLedgerService()
    item = ledger.create_item(
        sku="BB-OAT-CONC",
        name="Rolled Oats",
        category="Breakfast",
        unit="canister",
        location="Big Bear Main Pantry",
        min_threshold=2,
        initial_on_hand=5,
        actor_id="staff-seed",
    )

    def _try_reserve(worker_idx: int) -> bool:
        try:
            ledger.record_movement(
                item_id=item.item_id,
                movement_type=MovementType.RESERVE,
                quantity=1,
                actor_id=f"staff-worker-{worker_idx}",
                reason_code=ReasonCode.HOUSEHOLD_RESERVATION,
                note="Concurrent reservation test",
            )
            return True
        except InsufficientStockError:
            return False

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(_try_reserve, range(20)))

    assert sum(1 for ok in results if ok) == 5
    assert sum(1 for ok in results if not ok) == 15

    final_item = ledger.get_item(item.item_id)
    assert final_item.on_hand == 5
    assert final_item.reserved == 5
    assert final_item.available == 0

    recon = ledger.reconcile(item_id=item.item_id)
    assert recon["reconciled"] is True
    assert recon["discrepancies"] == 0


def test_integrity_audit_metadata_reconcile_report_and_ui() -> None:
    client = _make_client()

    item_id = client.post(
        "/api/v1/inventory/items",
        json={
            "sku": "BB-BEANS-09",
            "name": "Black Beans",
            "category": "Canned",
            "unit": "can",
            "location": "Big Bear Main Pantry",
            "min_threshold": 15,
            "initial_on_hand": 10,
            "actor_id": "staff-elena",
        },
    ).json()["item_id"]

    # Transfer 4 units to Annex
    transfer = client.post(
        "/api/v1/inventory/transfers",
        headers={"Idempotency-Key": "xfer-pr135-1"},
        json={
            "source_item_id": item_id,
            "destination_location": "Big Bear Annex",
            "quantity": 4,
            "actor_id": "staff-elena",
            "note": "Rebalance annex shelf",
        },
    )
    assert transfer.status_code == 200

    # Metadata endpoint
    meta = client.get("/api/v1/inventory/integrity/metadata")
    assert meta.status_code == 200
    meta_data = meta.json()
    assert "receive" in meta_data["movement_types"]
    assert "write_off" in meta_data["manual_reason_required"]
    assert meta_data["low_stock_count"] >= 1
    assert "Big Bear Annex" in meta_data["active_locations"]

    # Audit endpoint
    audit = client.get("/api/v1/inventory/integrity/audit")
    assert audit.status_code == 200
    audit_data = audit.json()
    assert audit_data["integrity_passed"] is True
    assert audit_data["checks"]["non_negative_and_no_over_reservation"] is True
    assert audit_data["checks"]["all_movements_attributed"] is True
    assert audit_data["checks"]["manual_movements_documented"] is True
    assert audit_data["checks"]["transfer_symmetry_intact"] is True
    assert audit_data["checks"]["ledger_reconciled"] is True

    # Attributed reconcile report
    report = client.post(
        "/api/v1/inventory/integrity/reconcile-report",
        json={"actor_id": "director-sam"},
    )
    assert report.status_code == 200
    rep_data = report.json()
    assert rep_data["generated_by"] == "director-sam"
    assert rep_data["reconciled"] is True
    assert rep_data["integrity_passed"] is True

    # UI view renders cleanly
    ui_resp = client.get("/ui/inventory/integrity")
    assert ui_resp.status_code == 200
    assert "Inventory Transaction Integrity (PR 1.35)" in ui_resp.text
    assert "INTEGRITY PASS" in ui_resp.text
