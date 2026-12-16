"""PR 1.18 (8.3 Multi-location) unit and API tests."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import create_app
from app.multi_location import MultiLocationService
from app.routes_multi_location import create_multi_location_router
from app.ui_multi_location import create_multi_location_ui_router


def _make_isolated_client() -> TestClient:
    svc = MultiLocationService(seed_defaults=True)
    app = FastAPI()
    app.include_router(create_multi_location_router(svc))
    app.include_router(create_multi_location_ui_router(svc))
    return TestClient(app)


DIRECTOR_HEADERS = {"X-Actor-Id": "director-1", "X-Actor-Role": "director"}
FRONT_STAFF_HEADERS = {"X-Actor-Id": "staff-front-1", "X-Actor-Role": "staff"}
STORAGE_STAFF_HEADERS = {"X-Actor-Id": "staff-storage-1", "X-Actor-Role": "staff"}
UNASSIGNED_STAFF_HEADERS = {"X-Actor-Id": "staff-new-99", "X-Actor-Role": "staff"}


def test_single_org_pilot_policy_and_branch_guardrail() -> None:
    client = _make_isolated_client()

    policy = client.get("/api/v1/locations/policy")
    assert policy.status_code == 200
    data = policy.json()
    assert data["multi_organization_enabled"] is False
    assert data["deployment_scope"] == "single_site_multi_room"
    assert data["active_locations"] == 3

    # Creating a branch is blocked while in single_site_multi_room pilot mode
    blocked = client.post(
        "/api/v1/locations",
        headers=DIRECTOR_HEADERS,
        json={
            "code": "BB-EAST-01",
            "name": "East Valley Branch",
            "location_type": "branch",
            "storage_zones": ["dry"],
            "address_or_area": "Big Bear City",
        },
    )
    assert blocked.status_code == 400
    assert "multi_site" in blocked.json()["detail"]

    # Non-director cannot change deployment scope
    denied = client.put(
        "/api/v1/locations/policy",
        headers=FRONT_STAFF_HEADERS,
        json={"deployment_scope": "multi_site"},
    )
    assert denied.status_code == 403

    # Director enables multi_site and creates a branch
    enabled = client.put(
        "/api/v1/locations/policy",
        headers=DIRECTOR_HEADERS,
        json={"deployment_scope": "multi_site"},
    )
    assert enabled.status_code == 200
    assert enabled.json()["deployment_scope"] == "multi_site"

    created = client.post(
        "/api/v1/locations",
        headers=DIRECTOR_HEADERS,
        json={
            "code": "BB-EAST-01",
            "name": "East Valley Branch",
            "location_type": "branch",
            "storage_zones": ["dry", "chilled"],
            "address_or_area": "Big Bear City",
        },
    )
    assert created.status_code == 201
    assert created.json()["code"] == "BB-EAST-01"
    assert created.json()["location_type"] == "branch"


def test_location_scoped_permissions_enforced() -> None:
    client = _make_isolated_client()

    # Front staff only sees loc-front-dist
    front_locs = client.get("/api/v1/locations", headers=FRONT_STAFF_HEADERS)
    assert front_locs.status_code == 200
    ids = [loc["location_id"] for loc in front_locs.json()["locations"]]
    assert ids == ["loc-front-dist"]

    # Front staff can read own location inventory
    ok_inv = client.get("/api/v1/locations/loc-front-dist/inventory", headers=FRONT_STAFF_HEADERS)
    assert ok_inv.status_code == 200
    assert ok_inv.json()["count"] >= 1

    # Front staff is denied reading or mutating loc-main-dry
    denied_read = client.get("/api/v1/locations/loc-main-dry/inventory", headers=FRONT_STAFF_HEADERS)
    assert denied_read.status_code == 403

    denied_write = client.post(
        "/api/v1/locations/loc-main-dry/inventory",
        headers=FRONT_STAFF_HEADERS,
        json={
            "sku": "SKU-OATS-2LB",
            "name": "Rolled Oats",
            "category": "grains",
            "unit": "bag",
            "delta_on_hand": 10,
            "min_threshold": 5,
        },
    )
    assert denied_write.status_code == 403

    # Unassigned staff is denied everywhere
    denied_unassigned = client.get("/api/v1/locations/loc-front-dist/inventory", headers=UNASSIGNED_STAFF_HEADERS)
    assert denied_unassigned.status_code == 403

    # Director can grant permission and then staff can access
    grant = client.post(
        "/api/v1/locations/permissions",
        headers=DIRECTOR_HEADERS,
        json={
            "target_actor_id": "staff-new-99",
            "target_role": "staff",
            "allowed_location_ids": ["loc-cold-room"],
        },
    )
    assert grant.status_code == 201
    now_ok = client.get("/api/v1/locations/loc-cold-room/inventory", headers=UNASSIGNED_STAFF_HEADERS)
    assert now_ok.status_code == 200

    # Audit log records denied attempts for director review
    audit = client.get("/api/v1/locations/audit", headers=DIRECTOR_HEADERS)
    assert audit.status_code == 200
    assert any(not e["allowed"] for e in audit.json()["events"])


def test_inter_location_transfer_lifecycle_and_conservation() -> None:
    client = _make_isolated_client()

    before = client.get("/api/v1/locations/reports", headers=DIRECTOR_HEADERS).json()
    initial_total_on_hand = before["totals"]["on_hand"]

    # Storage staff initiates in-transit transfer from loc-main-dry -> loc-front-dist
    xfer_resp = client.post(
        "/api/v1/locations/transfers",
        headers={**STORAGE_STAFF_HEADERS, "X-Idempotency-Key": "xfer-key-001"},
        json={
            "from_location_id": "loc-main-dry",
            "to_location_id": "loc-front-dist",
            "sku": "SKU-RICE-5LB",
            "quantity": 10,
            "reason": "Restock front floor for morning shift",
            "immediate": False,
        },
    )
    assert xfer_resp.status_code == 201
    xfer = xfer_resp.json()
    assert xfer["status"] == "in_transit"
    transfer_id = xfer["transfer_id"]

    # Idempotent retry returns the same transfer without double-reserving
    retry_resp = client.post(
        "/api/v1/locations/transfers",
        headers={**STORAGE_STAFF_HEADERS, "X-Idempotency-Key": "xfer-key-001"},
        json={
            "from_location_id": "loc-main-dry",
            "to_location_id": "loc-front-dist",
            "sku": "SKU-RICE-5LB",
            "quantity": 10,
            "reason": "Restock front floor for morning shift",
            "immediate": False,
        },
    )
    assert retry_resp.status_code == 201
    assert retry_resp.json()["transfer_id"] == transfer_id

    # Idempotency conflict with different payload returns 409
    conflict_resp = client.post(
        "/api/v1/locations/transfers",
        headers={**STORAGE_STAFF_HEADERS, "X-Idempotency-Key": "xfer-key-001"},
        json={
            "from_location_id": "loc-main-dry",
            "to_location_id": "loc-front-dist",
            "sku": "SKU-RICE-5LB",
            "quantity": 15,
            "reason": "Different quantity",
            "immediate": False,
        },
    )
    assert conflict_resp.status_code == 409

    # Storage staff cannot complete transfer at destination (no access to loc-front-dist)
    denied_complete = client.post(
        f"/api/v1/locations/transfers/{transfer_id}/complete",
        headers=STORAGE_STAFF_HEADERS,
    )
    assert denied_complete.status_code == 403

    # Front staff completes transfer at loc-front-dist
    completed = client.post(
        f"/api/v1/locations/transfers/{transfer_id}/complete",
        headers=FRONT_STAFF_HEADERS,
    )
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"

    # Total organization on-hand is conserved and reconciled
    after = client.get("/api/v1/locations/reports", headers=DIRECTOR_HEADERS).json()
    assert after["totals"]["on_hand"] == initial_total_on_hand
    assert after["reconciliation"]["reconciled"] is True
    assert after["reconciliation"]["discrepancies"] == 0

    # Verify exact balances: loc-main-dry went 48 -> 38, loc-front-dist went 12 -> 22
    dry_items = {
        i["sku"]: i
        for i in client.get("/api/v1/locations/loc-main-dry/inventory", headers=DIRECTOR_HEADERS).json()["items"]
    }
    front_items = {
        i["sku"]: i
        for i in client.get("/api/v1/locations/loc-front-dist/inventory", headers=DIRECTOR_HEADERS).json()["items"]
    }
    assert dry_items["SKU-RICE-5LB"]["on_hand"] == 38
    assert dry_items["SKU-RICE-5LB"]["reserved"] == 0
    assert front_items["SKU-RICE-5LB"]["on_hand"] == 22


def test_transfer_cancellation_and_validation_guards() -> None:
    client = _make_isolated_client()

    # Same-location transfer rejected
    same_loc = client.post(
        "/api/v1/locations/transfers",
        headers=DIRECTOR_HEADERS,
        json={
            "from_location_id": "loc-main-dry",
            "to_location_id": "loc-main-dry",
            "sku": "SKU-RICE-5LB",
            "quantity": 5,
        },
    )
    assert same_loc.status_code == 400

    # Insufficient stock rejected
    too_much = client.post(
        "/api/v1/locations/transfers",
        headers=DIRECTOR_HEADERS,
        json={
            "from_location_id": "loc-main-dry",
            "to_location_id": "loc-front-dist",
            "sku": "SKU-RICE-5LB",
            "quantity": 999,
        },
    )
    assert too_much.status_code == 409

    # Create and cancel releases reserved stock
    xfer = client.post(
        "/api/v1/locations/transfers",
        headers=STORAGE_STAFF_HEADERS,
        json={
            "from_location_id": "loc-main-dry",
            "to_location_id": "loc-front-dist",
            "sku": "SKU-BEANS-CAN",
            "quantity": 20,
            "immediate": False,
        },
    ).json()
    cancelled = client.post(
        f"/api/v1/locations/transfers/{xfer['transfer_id']}/cancel",
        headers=STORAGE_STAFF_HEADERS,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    dry_items = {
        i["sku"]: i
        for i in client.get("/api/v1/locations/loc-main-dry/inventory", headers=STORAGE_STAFF_HEADERS).json()["items"]
    }
    assert dry_items["SKU-BEANS-CAN"]["on_hand"] == 90
    assert dry_items["SKU-BEANS-CAN"]["reserved"] == 0


def test_main_app_mounts_multi_location_api_and_ui() -> None:
    app = create_app()
    client = TestClient(app)

    api_resp = client.get("/api/v1/locations/policy")
    assert api_resp.status_code == 200
    assert api_resp.json()["multi_organization_enabled"] is False

    ui_resp = client.get("/ui/locations")
    assert ui_resp.status_code == 200
    assert "text/html" in ui_resp.headers["content-type"]
    assert "PR 1.18" in ui_resp.text
    assert "Multi-Location Inventory, Transfers" in ui_resp.text
    assert "Main Pantry Dry Storage" in ui_resp.text
    assert ui_resp.headers["X-Frame-Options"] == "DENY"
