"""Unit, API, and UI tests for PR 1.38 — PR 09 Purchasing, suppliers, and restocking (conditional)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.purchasing_restocking import purchasing_restocking_service


@pytest.fixture(autouse=True)
def reset_purchasing_state() -> None:
    purchasing_restocking_service.reset(purchasing_enabled=True, seed=True)


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_discovery_gate_and_finance_boundary(client: TestClient) -> None:
    # Finance boundary is explicitly documented
    boundary_res = client.get("/api/v1/purchasing/finance-boundary")
    assert boundary_res.status_code == 200
    boundary = boundary_res.json()
    assert "accounting-grade" in boundary["summary"]
    assert any("Automatic purchasing" in item for item in boundary["out_of_scope"])

    # Non-director cannot change discovery gate
    denied = client.put(
        "/api/v1/purchasing/discovery-gate",
        json={"enabled": False, "notes": "staff attempt"},
        headers={"X-Actor": "staff-1", "X-Role": "staff"},
    )
    assert denied.status_code == 403

    # Director disables purchasing when discovery has not confirmed need
    disabled = client.put(
        "/api/v1/purchasing/discovery-gate",
        json={"enabled": False, "notes": "Pending discovery sign-off"},
        headers={"X-Actor": "director-1", "X-Role": "director"},
    )
    assert disabled.status_code == 200
    assert disabled.json()["purchasing_enabled"] is False

    # Mutating operations are blocked while disabled
    blocked = client.post(
        "/api/v1/purchasing/suppliers",
        json={"name": "Mountain Valley Produce"},
        headers={"X-Actor": "staff-1", "X-Role": "staff"},
    )
    assert blocked.status_code == 403

    # Director re-enables after discovery confirms need
    enabled = client.put(
        "/api/v1/purchasing/discovery-gate",
        json={"enabled": True, "notes": "Discovery confirmed wholesale restocking need"},
        headers={"X-Actor": "director-1", "X-Role": "director"},
    )
    assert enabled.status_code == 200
    assert enabled.json()["purchasing_enabled"] is True


def test_supplier_directory_and_inactive_supplier_guard(client: TestClient) -> None:
    create_res = client.post(
        "/api/v1/purchasing/suppliers",
        json={
            "name": "Sierra Fresh Farms",
            "contact_name": "Elena Cruz",
            "contact_email": "elena@sierrafresh.example",
            "categories": ["produce", "dairy"],
            "lead_time_days": 1,
        },
        headers={"X-Actor": "coordinator-1", "X-Role": "coordinator"},
    )
    assert create_res.status_code == 201
    supplier = create_res.json()
    supplier_id = supplier["supplier_id"]
    assert supplier["active"] is True

    # Deactivate supplier
    patch_res = client.patch(
        f"/api/v1/purchasing/suppliers/{supplier_id}",
        json={"active": False},
        headers={"X-Role": "director"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["active"] is False

    # Cannot create PO for inactive supplier
    po_res = client.post(
        "/api/v1/purchasing/orders",
        json={
            "supplier_id": supplier_id,
            "lines": [
                {
                    "item_code": "APPLES-CASE",
                    "item_name": "Fuji Apples (case)",
                    "unit": "case",
                    "quantity_ordered": 5,
                    "unit_cost_usd": 24.5,
                }
            ],
        },
        headers={"X-Actor": "staff-1", "X-Role": "staff"},
    )
    assert po_res.status_code == 409


def test_configurable_min_levels_and_advisory_reorder_suggestions(client: TestClient) -> None:
    # Configure a new minimum level threshold
    res = client.put(
        "/api/v1/purchasing/reorder/thresholds/PASTA-1LB",
        json={
            "item_name": "Whole Wheat Pasta (1 lb)",
            "unit": "box",
            "min_level": 30,
            "target_level": 80,
            "preferred_supplier_id": "sup-bigbear-wholesale",
        },
        headers={"X-Actor": "staff-1", "X-Role": "staff"},
    )
    assert res.status_code == 200
    assert res.json()["item_code"] == "PASTA-1LB"

    # Suggestions are advisory only and never auto-create purchase orders
    orders_before = client.get("/api/v1/purchasing/orders").json()["count"]
    sug_res = client.get("/api/v1/purchasing/reorder/suggestions")
    assert sug_res.status_code == 200
    payload = sug_res.json()
    assert payload["advisory_only"] is True
    assert payload["auto_purchase_permitted"] is False
    assert payload["requires_explicit_authorization"] is True

    by_code = {s["item_code"]: s for s in payload["suggestions"]}
    assert "RICE-5LB" in by_code
    assert by_code["RICE-5LB"]["suggested_order_qty"] == 48.0
    assert "PASTA-1LB" in by_code
    assert by_code["PASTA-1LB"]["suggested_order_qty"] == 80.0
    assert "BEANS-15OZ" not in by_code  # 55 >= min_level 40

    orders_after = client.get("/api/v1/purchasing/orders").json()["count"]
    assert orders_after == orders_before


def test_po_explicit_authorization_receiving_and_one_time_posting(client: TestClient) -> None:
    # 1. Create draft PO and submit
    create_res = client.post(
        "/api/v1/purchasing/orders",
        json={
            "supplier_id": "sup-bigbear-wholesale",
            "submit_for_approval": False,
            "lines": [
                {
                    "item_code": "RICE-5LB",
                    "item_name": "Long Grain Rice (5 lb)",
                    "unit": "bag",
                    "quantity_ordered": 50,
                    "unit_cost_usd": 4.25,
                }
            ],
            "notes": "Weekly staple restock",
        },
        headers={"X-Actor": "staff-1", "X-Role": "staff"},
    )
    assert create_res.status_code == 201
    po_id = create_res.json()["po_id"]
    assert create_res.json()["status"] == "draft"

    submit_res = client.post(
        f"/api/v1/purchasing/orders/{po_id}/submit",
        headers={"X-Actor": "staff-1", "X-Role": "staff"},
    )
    assert submit_res.status_code == 200
    assert submit_res.json()["status"] == "pending_approval"

    # 2. Explicit authorization enforcement: staff role rejected, explicit_authorization=False rejected
    bad_role = client.post(
        f"/api/v1/purchasing/orders/{po_id}/approve",
        json={"explicit_authorization": True, "authorization_note": "staff try"},
        headers={"X-Actor": "staff-1", "X-Role": "staff"},
    )
    assert bad_role.status_code == 403

    missing_explicit = client.post(
        f"/api/v1/purchasing/orders/{po_id}/approve",
        json={"explicit_authorization": False},
        headers={"X-Actor": "director-1", "X-Role": "director"},
    )
    assert missing_explicit.status_code == 400

    approved = client.post(
        f"/api/v1/purchasing/orders/{po_id}/approve",
        json={"explicit_authorization": True, "authorization_note": "Approved for week 12"},
        headers={"X-Actor": "director-1", "X-Role": "director"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["approved_by"] == "director-1"

    # 3. Receiving requires invoice_reference
    no_invoice = client.post(
        f"/api/v1/purchasing/orders/{po_id}/receive",
        json={"invoice_reference": "   "},
        headers={"X-Actor": "recv-1", "X-Role": "receiving"},
    )
    assert no_invoice.status_code == 400

    received = client.post(
        f"/api/v1/purchasing/orders/{po_id}/receive",
        json={
            "invoice_reference": "INV-2026-0891",
            "received_quantities": {"RICE-5LB": 48},
            "lot_codes": {"RICE-5LB": "LOT-RICE-04"},
            "expiry_dates": {"RICE-5LB": "2027-06-30"},
            "notes": "2 bags short on pallet",
        },
        headers={"X-Actor": "recv-1", "X-Role": "receiving"},
    )
    assert received.status_code == 200
    assert received.json()["status"] == "received"
    assert received.json()["invoice_reference"] == "INV-2026-0891"

    # 4. One-time stock posting with idempotency
    before_balance = purchasing_restocking_service.get_stock_balance("RICE-5LB")
    post_res = client.post(
        f"/api/v1/purchasing/orders/{po_id}/post-inventory",
        headers={
            "X-Actor": "recv-1",
            "X-Role": "receiving",
            "Idempotency-Key": "post-key-001",
        },
    )
    assert post_res.status_code == 200
    assert post_res.json()["already_posted"] is False
    assert len(post_res.json()["postings"]) == 1
    assert purchasing_restocking_service.get_stock_balance("RICE-5LB") == before_balance + 48.0

    # Idempotent replay with same key does not double-post
    replay_res = client.post(
        f"/api/v1/purchasing/orders/{po_id}/post-inventory",
        headers={
            "X-Actor": "recv-1",
            "X-Role": "receiving",
            "Idempotency-Key": "post-key-001",
        },
    )
    assert replay_res.status_code == 200
    assert replay_res.json()["already_posted"] is True
    assert purchasing_restocking_service.get_stock_balance("RICE-5LB") == before_balance + 48.0

    # Duplicate posting attempt without matching key is rejected (409)
    dup_res = client.post(
        f"/api/v1/purchasing/orders/{po_id}/post-inventory",
        headers={"X-Actor": "recv-1", "X-Role": "receiving"},
    )
    assert dup_res.status_code == 409

    # 5. Full traceability audit trail
    trace_res = client.get(f"/api/v1/purchasing/orders/{po_id}/traceability")
    assert trace_res.status_code == 200
    trace = trace_res.json()
    assert trace["invoice_reference"] == "INV-2026-0891"
    assert trace["approved_by"] == "director-1"
    assert len(trace["stock_postings"]) == 1
    actions = [e["action"] for e in trace["audit_trail"]]
    assert actions == [
        "po_created",
        "po_submitted",
        "po_approved",
        "po_received",
        "po_posted_to_inventory",
    ]


def test_purchasing_ui_renders(client: TestClient) -> None:
    res = client.get("/ui/purchasing")
    assert res.status_code == 200
    body = res.text
    assert "PR 1.38" in body
    assert "Finance Boundary" in body
    assert "Advisory Only" in body
    assert "Big Bear Valley Wholesale Foods" in body
