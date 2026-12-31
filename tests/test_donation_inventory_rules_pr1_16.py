"""PR 1.16 — Donation and inventory rules unit & live API tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.donation_inventory_rules_engine import DonationInventoryRulesEngine  # noqa: E402

from app.main import app  # noqa: E402


def test_submitted_planned_collected_never_enter_available_inventory() -> None:
    engine = DonationInventoryRulesEngine(seed=False)

    # DI-001: Submitted donation is not accepted stock
    item = engine.create_donation_item(
        organization_id="org-test",
        source_system="movingon",
        item_name="Winter Jackets",
        category="clothing",
        submitted_qty=10,
    )
    assert item["stage"] == "submitted"
    assert item["available_inventory_qty"] == 0
    assert item["collected_qty"] == 0

    # Cannot inspect/accept a submitted donation directly
    with pytest.raises(ValueError, match="DI-004"):
        engine.inspect_and_accept(item["item_id"], accepted_qty=10)

    # DI-002: Planned pickup is not completed collection
    planned = engine.plan_pickup(item["item_id"])
    assert planned["stage"] == "pickup_planned"
    assert planned["collected_qty"] == 0
    assert planned["available_inventory_qty"] == 0

    # DI-003: Collected item is not necessarily accepted
    collected = engine.record_collection(item["item_id"], collected_qty=9)
    assert collected["stage"] == "collected"
    assert collected["collected_qty"] == 9
    assert collected["received_qty"] == 0
    assert collected["available_inventory_qty"] == 0

    # Cannot accept before physical receipt
    with pytest.raises(ValueError, match="DI-004"):
        engine.inspect_and_accept(item["item_id"], accepted_qty=9)

    # Physical receipt still requires inspection/acceptance
    received = engine.record_receipt(item["item_id"], received_qty=9)
    assert received["stage"] == "received_pending_inspection"
    assert received["received_qty"] == 9
    assert received["available_inventory_qty"] == 0


def test_partial_acceptance_rejection_damage_transfer_distribution_history() -> None:
    engine = DonationInventoryRulesEngine(seed=False)
    item = engine.create_donation_item(
        organization_id="org-test",
        source_system="direct_portal",
        item_name="Hygiene Kits",
        category="hygiene",
        submitted_qty=20,
    )
    iid = item["item_id"]
    engine.plan_pickup(iid)
    engine.record_collection(iid, collected_qty=20)
    engine.record_receipt(iid, received_qty=20)

    # DI-004: Only physically received and accepted quantities enter available inventory
    inspected = engine.inspect_and_accept(
        iid,
        accepted_qty=12,
        rejected_qty=5,
        damaged_qty=3,
        actor="qa-1",
    )
    assert inspected["stage"] == "inspected"
    assert inspected["accepted_qty"] == 12
    assert inspected["rejected_qty"] == 5
    assert inspected["damaged_qty"] == 3
    assert inspected["available_inventory_qty"] == 12

    # Cannot inspect more than received
    with pytest.raises(ValueError, match="DI-004"):
        engine.inspect_and_accept(iid, accepted_qty=1)

    # DI-005: Record damage, transfer, and distribution against available inventory
    after_damage = engine.record_inventory_event(
        iid, event_type="damage", quantity=2, notes="Water leak"
    )
    assert after_damage["available_inventory_qty"] == 10
    assert after_damage["damaged_qty"] == 5

    after_transfer = engine.record_inventory_event(
        iid, event_type="transfer", quantity=4, notes="Transfer to West branch"
    )
    assert after_transfer["available_inventory_qty"] == 6
    assert after_transfer["transferred_qty"] == 4

    after_dist = engine.record_inventory_event(
        iid, event_type="distribution", quantity=6, notes="Distributed to clients"
    )
    assert after_dist["available_inventory_qty"] == 0
    assert after_dist["distributed_qty"] == 6

    # Cannot over-distribute beyond available inventory
    with pytest.raises(ValueError, match="DI-004"):
        engine.record_inventory_event(iid, event_type="distribution", quantity=1)

    # Verify immutable item-level history preserved every lifecycle & inventory event
    event_types = [ev["event_type"] for ev in after_dist["history"]]
    assert event_types == [
        "submitted",
        "pickup_planned",
        "collected",
        "received",
        "partial_acceptance",
        "rejection",
        "damage",
        "damage",
        "transfer",
        "distribution",
    ]


def test_evaluate_transition_dry_run_rules() -> None:
    engine = DonationInventoryRulesEngine(seed=False)

    res_sub = engine.evaluate_transition(
        current_stage="submitted",
        proposed_action="add_to_available_inventory",
        quantity=5,
        received_qty=0,
    )
    assert res_sub["allowed"] is False
    assert any(v["rule_id"] == "DI-001" for v in res_sub["violations"])

    res_ok = engine.evaluate_transition(
        current_stage="received_pending_inspection",
        proposed_action="add_to_available_inventory",
        quantity=5,
        received_qty=8,
    )
    assert res_ok["allowed"] is True
    assert res_ok["violations"] == []


def test_live_api_routes_mounted_in_control_plane() -> None:
    client = TestClient(app)

    sum_res = client.get("/api/v1/donation-inventory-rules/summary")
    assert sum_res.status_code == 200
    assert sum_res.json()["pr"] == "PR 1.16"

    rules_res = client.get("/api/v1/donation-inventory-rules/rules")
    assert rules_res.status_code == 200
    assert rules_res.json()["count"] == 5

    create_res = client.post(
        "/api/v1/donation-inventory-rules/items",
        json={
            "organization_id": "org-api-test",
            "source_system": "movingon",
            "item_name": "Baby Formula Cases",
            "category": "food",
            "submitted_qty": 8,
        },
    )
    assert create_res.status_code == 200
    created = create_res.json()
    assert created["available_inventory_qty"] == 0
    iid = created["item_id"]

    # Attempt to inspect before receipt -> 400
    bad_inspect = client.post(
        f"/api/v1/donation-inventory-rules/items/{iid}/inspect",
        json={"accepted_qty": 8},
    )
    assert bad_inspect.status_code == 400

    # Walk full valid lifecycle
    assert (
        client.post(
            f"/api/v1/donation-inventory-rules/items/{iid}/plan-pickup", json={}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/donation-inventory-rules/items/{iid}/collect", json={"collected_qty": 8}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/donation-inventory-rules/items/{iid}/receive", json={"received_qty": 8}
        ).status_code
        == 200
    )
    inspect_res = client.post(
        f"/api/v1/donation-inventory-rules/items/{iid}/inspect",
        json={"accepted_qty": 6, "rejected_qty": 2},
    )
    assert inspect_res.status_code == 200
    assert inspect_res.json()["available_inventory_qty"] == 6

    hist_res = client.get(f"/api/v1/donation-inventory-rules/items/{iid}/history")
    assert hist_res.status_code == 200
    assert len(hist_res.json()["history"]) >= 6
