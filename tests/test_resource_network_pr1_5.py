"""Unit and live API tests for PR 1.5 — Phase 5 Resource Distribution & Nonprofit Network."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) in sys.path:
    sys.path.remove(str(CONTROL_PLANE_DIR))
sys.path.insert(0, str(CONTROL_PLANE_DIR))
for _mod_name in list(sys.modules):
    if _mod_name == "app" or _mod_name.startswith("app."):
        del sys.modules[_mod_name]

from app.resource_network_engine import ResourceNetworkEngine  # noqa: E402

from app.main import app  # noqa: E402


def test_pr26_universal_resource_lots_assets_and_reconciliation() -> None:
    engine = ResourceNetworkEngine(seed_demo=False)
    lot = engine.create_resource(
        tenant_id="org-a",
        name="Canned Soup",
        kind="lot",
        category="food",
        unit="cans",
        storage_location="Pantry 1",
        condition="new",
        quantity_total=50,
        estimated_market_value=100.0,
        recorded_contribution_value=80.0,
    )
    assert lot.quantity_available == 50

    asset = engine.create_resource(
        tenant_id="org-a",
        name="Wheelchair #12",
        kind="asset",
        category="medical",
        unit="unit",
        storage_location="Bay C",
        condition="good",
        quantity_total=1,
        serial_number="WC-0012",
    )
    assert asset.serial_number == "WC-0012"

    # Individually tracked asset cannot have quantity != 1
    with pytest.raises(ValueError):
        engine.create_resource(
            tenant_id="org-a",
            name="Bad Asset",
            kind="asset",
            category="electronics",
            unit="unit",
            storage_location="Bay C",
            condition="good",
            quantity_total=2,
        )

    # Tenant isolation on reserve & reconcile
    with pytest.raises(KeyError):
        engine.reserve_resource("org-b", lot.id, 5)

    engine.reserve_resource("org-a", lot.id, 10, actor="alice")
    assert lot.quantity_available == 40
    engine.reconcile_resource("org-a", lot.id, 45, reason="cycle count", actor="alice")
    assert lot.quantity_available == 35


def test_pr27_explainable_matching_and_mandatory_human_approval() -> None:
    engine = ResourceNetworkEngine(seed_demo=False)
    res = engine.create_resource(
        tenant_id="org-a",
        name="Blankets",
        kind="lot",
        category="household_goods",
        unit="blankets",
        storage_location="Shelf 2",
        condition="good",
        quantity_total=30,
        geography="north",
    )
    need = engine.create_need(
        tenant_id="org-a",
        title="Winter Shelter Blankets",
        category="household_goods",
        quantity_needed=15,
        min_condition="fair",
        geography="north",
        households_count=8,
    )
    recs = engine.recommend_matches("org-a", need.id)
    assert len(recs) == 1
    assert recs[0].score == 1.0
    assert recs[0].status == "pending_approval"
    assert len(recs[0].explanation) >= 3
    # Stock must NOT be reserved before human approval
    assert res.quantity_reserved == 0

    with pytest.raises(ValueError):
        engine.approve_match("org-a", recs[0].id, approver="   ")

    approved = engine.approve_match("org-a", recs[0].id, approver="ops-director")
    assert approved.status == "approved"
    assert approved.approved_by == "ops-director"
    assert res.quantity_reserved == 15


def test_pr28_partner_network_permissions_and_transfers() -> None:
    engine = ResourceNetworkEngine(seed_demo=False)
    res = engine.create_resource(
        tenant_id="org-a",
        name="Diapers",
        kind="lot",
        category="hygiene_supplies",
        unit="packs",
        storage_location="Bay 1",
        condition="new",
        quantity_total=20,
    )

    # Without partner agreement -> PermissionError
    with pytest.raises(PermissionError):
        engine.propose_transfer(from_org="org-a", to_org="org-b", resource_id=res.id, quantity=5)

    engine.register_partner(
        org_a="org-a",
        org_b="org-b",
        org_b_name="Partner B",
        shared_categories=["hygiene_supplies"],
    )
    xfr = engine.propose_transfer(from_org="org-a", to_org="org-b", resource_id=res.id, quantity=5)
    assert xfr.status == "proposed"

    engine.approve_transfer("org-a", xfr.id, approver="lead-a")
    assert res.quantity_reserved == 5

    engine.confirm_transfer_receipt("org-b", xfr.id, receiver="lead-b", notes="Received intact")
    assert xfr.status == "received"
    assert res.quantity_reserved == 0
    assert res.quantity_distributed == 5


def test_pr29_logistics_delivery_and_pr30_impact_report() -> None:
    engine = ResourceNetworkEngine(seed_demo=False)
    engine.create_resource(
        tenant_id="org-a",
        name="Coats",
        kind="lot",
        category="clothing",
        unit="coats",
        storage_location="Bay 1",
        condition="good",
        quantity_total=10,
        estimated_market_value=500.0,
        recorded_contribution_value=350.0,
    )
    dlv = engine.create_delivery_assignment(
        tenant_id="org-a",
        assignment_type="delivery",
        reference_id="xfr-1",
        driver_name="Sam",
        scheduled_window="10:00-12:00",
        destination="Shelter 1",
        manifest_items=[{"name": "Coats", "qty": 10}],
    )
    engine.update_delivery_status(
        tenant_id="org-a",
        delivery_id=dlv.id,
        status="failed",
        actor="Sam",
        failure_reason="Dock closed",
    )
    engine.update_delivery_status(
        tenant_id="org-a",
        delivery_id=dlv.id,
        status="rescheduled",
        actor="dispatcher",
        new_window="14:00-16:00",
    )
    engine.update_delivery_status(
        tenant_id="org-a",
        delivery_id=dlv.id,
        status="delivered",
        actor="Sam",
        evidence="POD-1234",
    )
    assert dlv.status == "delivered"
    assert dlv.proof_of_delivery == "POD-1234"
    assert len(dlv.movement_history) == 4

    report = engine.get_impact_report("org-a")
    assert report["valuation"]["estimated_market_value_usd"] == 500.0
    assert report["valuation"]["recorded_contribution_value_usd"] == 350.0
    assert report["valuation"]["actual_financial_transactions_usd"] == 0.0
    assert report["impact"]["completed_deliveries"] == 1
    # Tenant B must see zero records from Tenant A
    report_b = engine.get_impact_report("org-b")
    assert report_b["inventory"]["total_lots"] == 0


def test_live_control_plane_resource_network_routes() -> None:
    client = TestClient(app)

    snap = client.get("/api/v1/resource-network/snapshot?tenant_id=org-harborlight-demo")
    assert snap.status_code == 200
    body = snap.json()
    assert body["tenant_id"] == "org-harborlight-demo"
    assert len(body["resources"]) >= 3
    assert len(body["partners"]) >= 1
    assert "impact_report" in body

    created = client.post(
        "/api/v1/resource-network/resources",
        json={
            "tenant_id": "org-api-test",
            "name": "API Test Blankets",
            "kind": "lot",
            "category": "clothing",
            "unit": "blankets",
            "storage_location": "Zone 1",
            "condition": "new",
            "quantity_total": 12,
            "estimated_market_value": 240.0,
            "recorded_contribution_value": 200.0,
        },
    )
    assert created.status_code == 201
    res_id = created.json()["id"]

    need_resp = client.post(
        "/api/v1/resource-network/needs",
        json={
            "tenant_id": "org-api-test",
            "title": "Urgent Blankets",
            "category": "clothing",
            "quantity_needed": 6,
            "min_condition": "fair",
            "households_count": 3,
        },
    )
    assert need_resp.status_code == 201
    recs = need_resp.json()["recommendations"]
    assert len(recs) == 1
    match_id = recs[0]["id"]

    approve_resp = client.post(
        f"/api/v1/resource-network/matches/{match_id}/approve",
        json={"tenant_id": "org-api-test", "approver": "api-reviewer"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "approved"

    impact = client.get("/api/v1/resource-network/impact?tenant_id=org-api-test")
    assert impact.status_code == 200
    assert impact.json()["inventory"]["quantity_reserved"] == 6
    assert impact.json()["impact"]["households_served"] == 3
    assert res_id
