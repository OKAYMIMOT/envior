"""Unit and API tests for PR QA-28 — Distribution Package Builder."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.distribution_service import distribution_service
from app.inventory_models import InventoryLotCreate, ItemCategory, QuarantineOrRecallRequest, SourceType, UnitOfMeasure
from app.inventory_service import inventory_service
from app.main import app


@pytest.fixture(autouse=True)
def _reset_services():
    inventory_service.reset()
    distribution_service.reset()
    yield
    inventory_service.reset()
    distribution_service.reset()


client = TestClient(app)


def _seed_lot(
    sku: str,
    item_name: str,
    quantity: float,
    category: ItemCategory = ItemCategory.DRY_GOODS,
    days_until_expiry: int = 30,
) -> str:
    lot = inventory_service.receive_lot(
        InventoryLotCreate(
            sku=sku,
            item_name=item_name,
            category=category,
            source_type=SourceType.DONATION,
            unit_of_measure=UnitOfMeasure.EA,
            quantity=quantity,
            expiration_date=date.today() + timedelta(days=days_until_expiry),
            storage_location="DRY-A1",
            actor="receiver",
        )
    )
    return lot.id


def _create_event_setup() -> tuple[str, str, str]:
    loc_res = client.post(
        "/api/v1/distributions/locations",
        json={
            "name": "Big Bear Main Pantry",
            "address": "123 Pine St, Big Bear Lake, CA",
            "capacity_households": 120,
        },
    )
    assert loc_res.status_code == 201
    loc_id = loc_res.json()["id"]

    sched_res = client.post(
        "/api/v1/distributions/schedules",
        json={
            "location_id": loc_id,
            "name": "Saturday Morning Distribution",
            "day_of_week": "Saturday",
            "start_time": "08:00",
            "end_time": "12:00",
        },
    )
    assert sched_res.status_code == 201
    sched_id = sched_res.json()["id"]

    evt_res = client.post(
        "/api/v1/distributions/events",
        json={
            "name": "Saturday Food Distribution",
            "location_id": loc_id,
            "schedule_id": sched_id,
            "event_date": date.today().isoformat(),
            "target_households": 60,
        },
    )
    assert evt_res.status_code == 201
    return loc_id, sched_id, evt_res.json()["id"]


def test_locations_schedules_events_and_rules_with_household_quantities():
    loc_id, sched_id, evt_id = _create_event_setup()
    assert len(client.get("/api/v1/distributions/locations").json()) == 1
    assert len(client.get(f"/api/v1/distributions/schedules?location_id={loc_id}").json()) == 1
    assert client.get(f"/api/v1/distributions/events/{evt_id}").json()["schedule_id"] == sched_id

    # Approved rule: 1 base + 0.5 per member, capped at 3 per household
    rule_res = client.post(
        "/api/v1/distributions/rules",
        json={
            "name": "Rice Household Cap",
            "sku": "RICE-5LB",
            "base_quantity": 1.0,
            "per_member_quantity": 0.5,
            "max_quantity_per_household": 3.0,
            "approved_by": "director",
        },
    )
    assert rule_res.status_code == 201
    rule_id = rule_res.json()["id"]

    _seed_lot("RICE-5LB", "White Rice 5lb", quantity=10)

    # Household of 6 -> raw 1 + 0.5*6 = 4, capped by rule to 3
    avail = client.post(
        "/api/v1/distributions/availability",
        json={"household_size": 6, "items": [{"sku": "RICE-5LB", "category": "dry_goods"}]},
    )
    assert avail.status_code == 200
    body = avail.json()
    assert body["all_available"] is True
    assert body["lines"][0]["requested_quantity"] == 3.0
    assert body["lines"][0]["rule_applied_id"] == rule_id


def test_template_prepare_complete_and_deduct_inventory():
    _, _, evt_id = _create_event_setup()
    rice_lot_id = _seed_lot("RICE-5LB", "White Rice 5lb", quantity=10)
    beans_lot_id = _seed_lot("BEANS-1LB", "Pinto Beans 1lb", quantity=10)

    tpl_res = client.post(
        "/api/v1/distributions/templates",
        json={
            "name": "Standard Family Box",
            "items": [
                {"sku": "RICE-5LB", "item_name": "White Rice 5lb", "category": "dry_goods", "base_quantity": 1, "per_member_quantity": 0.5},
                {"sku": "BEANS-1LB", "item_name": "Pinto Beans 1lb", "category": "canned", "base_quantity": 2, "per_member_quantity": 0},
            ],
        },
    )
    assert tpl_res.status_code == 201
    tpl_id = tpl_res.json()["id"]

    # Household of 4 -> Rice = 3, Beans = 2
    prep_res = client.post(
        "/api/v1/distributions/packages",
        json={
            "event_id": evt_id,
            "household_id": "HH-101",
            "household_size": 4,
            "template_id": tpl_id,
            "actor": "staff-alice",
        },
    )
    assert prep_res.status_code == 201
    pkg = prep_res.json()
    assert pkg["status"] == "prepared"
    assert pkg["has_shortages"] is False
    assert inventory_service.get_lot(rice_lot_id).quantity_reserved == 3.0
    assert inventory_service.get_lot(beans_lot_id).quantity_reserved == 2.0

    # Complete package -> inventory deducted
    comp_res = client.post(
        f"/api/v1/distributions/packages/{pkg['id']}/complete",
        json={"actor": "staff-alice"},
    )
    assert comp_res.status_code == 200
    assert comp_res.json()["status"] == "completed"
    assert inventory_service.get_lot(rice_lot_id).quantity_on_hand == 7.0
    assert inventory_service.get_lot(rice_lot_id).quantity_reserved == 0.0
    assert inventory_service.get_lot(beans_lot_id).quantity_on_hand == 8.0


def test_prevents_over_allocation_and_supports_partial_fulfillment():
    _, _, evt_id = _create_event_setup()
    _seed_lot("PASTA-1LB", "Pasta 1lb", quantity=5)

    # First household takes 4
    p1 = client.post(
        "/api/v1/distributions/packages",
        json={
            "event_id": evt_id,
            "household_id": "HH-201",
            "household_size": 4,
            "items": [{"sku": "PASTA-1LB", "quantity": 4}],
            "allow_partial": False,
        },
    )
    assert p1.status_code == 201

    # Second household requesting 3 with allow_partial=False must fail (no over-allocation)
    p2_fail = client.post(
        "/api/v1/distributions/packages",
        json={
            "event_id": evt_id,
            "household_id": "HH-202",
            "household_size": 3,
            "items": [{"sku": "PASTA-1LB", "quantity": 3}],
            "allow_partial": False,
        },
    )
    assert p2_fail.status_code == 409

    # Second household with allow_partial=True gets remaining 1 and records shortage of 2
    p2_partial = client.post(
        "/api/v1/distributions/packages",
        json={
            "event_id": evt_id,
            "household_id": "HH-202",
            "household_size": 3,
            "items": [{"sku": "PASTA-1LB", "quantity": 3}],
            "allow_partial": True,
        },
    )
    assert p2_partial.status_code == 201
    body = p2_partial.json()
    assert body["has_shortages"] is True
    assert body["lines"][0]["allocated_quantity"] == 1.0
    assert body["lines"][0]["shortage_quantity"] == 2.0
    assert body["lines"][0]["status"] == "partial"

    comp = client.post(f"/api/v1/distributions/packages/{body['id']}/complete", json={"actor": "staff"})
    assert comp.status_code == 200
    assert comp.json()["status"] == "partially_completed"


def test_prevents_use_of_quarantined_inventory_at_prepare_and_complete():
    _, _, evt_id = _create_event_setup()
    lot_id = _seed_lot("MILK-1GAL", "Whole Milk 1gal", quantity=6, category=ItemCategory.DAIRY)

    # Quarantine the lot before prepare
    inventory_service.quarantine_lot(
        lot_id,
        QuarantineOrRecallRequest(reason="Cooler temp excursion", actor="safety-lead"),
    )

    # Availability must be 0
    avail = client.post(
        "/api/v1/distributions/availability",
        json={"household_size": 2, "items": [{"sku": "MILK-1GAL", "quantity": 2}]},
    )
    assert avail.json()["lines"][0]["available_quantity"] == 0.0

    # Prepare with allow_partial=False must fail
    fail_prep = client.post(
        "/api/v1/distributions/packages",
        json={
            "event_id": evt_id,
            "household_id": "HH-301",
            "household_size": 2,
            "items": [{"sku": "MILK-1GAL", "quantity": 2}],
            "allow_partial": False,
        },
    )
    assert fail_prep.status_code == 409

    # Also test quarantining AFTER reservation but BEFORE completion
    good_lot_id = _seed_lot("EGGS-DOZ", "Eggs Dozen", quantity=5, category=ItemCategory.DAIRY)
    prep = client.post(
        "/api/v1/distributions/packages",
        json={
            "event_id": evt_id,
            "household_id": "HH-302",
            "household_size": 2,
            "items": [{"sku": "EGGS-DOZ", "quantity": 2}],
        },
    )
    assert prep.status_code == 201
    pkg_id = prep.json()["id"]

    inventory_service.quarantine_lot(
        good_lot_id,
        QuarantineOrRecallRequest(reason="Recall notice", actor="safety-lead"),
    )
    comp_fail = client.post(f"/api/v1/distributions/packages/{pkg_id}/complete", json={"actor": "staff"})
    assert comp_fail.status_code == 409


def test_auto_and_manual_substitutions_cancellation_and_reconciliation():
    _, _, evt_id = _create_event_setup()
    _seed_lot("OATS-2LB", "Rolled Oats 2lb", quantity=10)
    _seed_lot("CORN-CAN", "Canned Corn", quantity=10)
    _seed_lot("PEAS-CAN", "Canned Peas", quantity=10)

    # Auto-substitution: CEREAL-BOX is out of stock -> auto-substitutes OATS-2LB
    p1 = client.post(
        "/api/v1/distributions/packages",
        json={
            "event_id": evt_id,
            "household_id": "HH-401",
            "household_size": 2,
            "items": [
                {
                    "sku": "CEREAL-BOX",
                    "quantity": 2,
                    "allow_substitution": True,
                    "substitute_skus": ["OATS-2LB"],
                },
                {"sku": "CORN-CAN", "quantity": 2},
            ],
            "auto_substitute": True,
        },
    )
    assert p1.status_code == 201
    pkg1 = p1.json()
    assert pkg1["lines"][0]["selected_sku"] == "OATS-2LB"
    assert pkg1["lines"][0]["substituted"] is True
    assert pkg1["lines"][0]["status"] == "substituted"

    # Manual substitution on line 2: swap CORN-CAN -> PEAS-CAN
    corn_line_id = pkg1["lines"][1]["line_id"]
    sub_res = client.post(
        f"/api/v1/distributions/packages/{pkg1['id']}/lines/{corn_line_id}/substitute",
        json={"substitute_sku": "PEAS-CAN", "reason": "Household preference", "actor": "staff"},
    )
    assert sub_res.status_code == 200
    assert sub_res.json()["lines"][1]["selected_sku"] == "PEAS-CAN"
    assert sub_res.json()["lines"][1]["substituted"] is True

    # Complete pkg1
    assert client.post(f"/api/v1/distributions/packages/{pkg1['id']}/complete", json={"actor": "staff"}).status_code == 200

    # Prepare pkg2 and cancel it -> releases reservation
    p2 = client.post(
        "/api/v1/distributions/packages",
        json={
            "event_id": evt_id,
            "household_id": "HH-402",
            "household_size": 2,
            "items": [{"sku": "OATS-2LB", "quantity": 3}],
        },
    )
    assert p2.status_code == 201
    pkg2_id = p2.json()["id"]
    cancel_res = client.post(
        f"/api/v1/distributions/packages/{pkg2_id}/cancel",
        json={"actor": "staff", "reason": "Household did not arrive"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"

    # Reconcile event
    recon_res = client.post(
        f"/api/v1/distributions/events/{evt_id}/reconcile",
        json={"actor": "shift-lead", "notes": "All distributions reconciled"},
    )
    assert recon_res.status_code == 200
    report = recon_res.json()
    assert report["total_packages"] == 2
    assert report["completed_packages"] == 1
    assert report["cancelled_packages"] == 1
    assert report["total_households_served"] == 1
    assert report["total_substitutions"] == 2

    # GET reconciliation endpoint works
    get_recon = client.get(f"/api/v1/distributions/events/{evt_id}/reconciliation")
    assert get_recon.status_code == 200
    assert get_recon.json()["id"] == report["id"]


def test_distribution_ui_renders():
    res = client.get("/distributions")
    assert res.status_code == 200
    assert "Distribution Package Builder" in res.text
    assert "PR QA-28" in res.text
