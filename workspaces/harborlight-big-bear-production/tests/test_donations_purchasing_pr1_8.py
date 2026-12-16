"""Tests for PR 1.8 — 6.5 Donation Receiving and Purchasing."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.donations_purchasing import FINANCE_BOUNDARY_NOTICE, donation_purchasing_service
from app.main import app


@pytest.fixture(autouse=True)
def _reset_service() -> None:
    donation_purchasing_service.reset()


client = TestClient(app)

STAFF_HEADERS = {"X-Actor-Id": "staff-maria", "X-Actor-Role": "staff"}
DIRECTOR_HEADERS = {"X-Actor-Id": "director-elena", "X-Actor-Role": "director"}
VOLUNTEER_HEADERS = {"X-Actor-Id": "vol-1", "X-Actor-Role": "volunteer"}


def test_full_donation_lifecycle_partial_acceptance_idempotency_and_reconciliation() -> None:
    # 1. Announce donation
    create_resp = client.post(
        "/api/v1/donations",
        headers=STAFF_HEADERS,
        json={
            "donor_name": "Big Bear Alpine Market",
            "donor_type": "grocery_partner",
            "donation_date": "2026-12-16",
            "restrictions": "Distribute within 5 days",
            "items": [
                {
                    "item_code": "RICE-5LB",
                    "item_name": "Brown Rice 5lb",
                    "unit": "bag",
                    "quantity_pledged": 20,
                    "condition": "good",
                    "lot_code": "LOT-RICE-01",
                    "expiry_date": "2027-06-01",
                },
                {
                    "item_code": "APPLES-CASE",
                    "item_name": "Fresh Apples",
                    "unit": "case",
                    "quantity_pledged": 10,
                    "condition": "perishable",
                },
            ],
        },
    )
    assert create_resp.status_code == 201
    don = create_resp.json()
    assert don["status"] == "announced"
    don_id = don["donation_id"]
    rice_line_id = don["items"][0]["line_id"]
    apple_line_id = don["items"][1]["line_id"]

    # 2. Schedule donation
    sched_resp = client.post(
        f"/api/v1/donations/{don_id}/schedule",
        headers=STAFF_HEADERS,
        json={"scheduled_for": "2026-12-16T10:00:00Z"},
    )
    assert sched_resp.status_code == 200
    assert sched_resp.json()["status"] == "scheduled"

    # 3. Receive donation
    rec_resp = client.post(
        f"/api/v1/donations/{don_id}/receive",
        headers=STAFF_HEADERS,
        json={
            "received_quantities": {rice_line_id: 20, apple_line_id: 10},
            "notes": "Delivered at north dock",
        },
    )
    assert rec_resp.status_code == 200
    assert rec_resp.json()["status"] == "received"
    assert rec_resp.json()["receiver"] == "staff-maria"

    # 4. Inspect with partial acceptance (18 rice accepted, 2 damaged rejected; 6 apples accepted, 4 bruised rejected)
    insp_resp = client.post(
        f"/api/v1/donations/{don_id}/inspect",
        headers=STAFF_HEADERS,
        json={
            "inspections": [
                {
                    "line_id": rice_line_id,
                    "quantity_accepted": 18,
                    "quantity_rejected": 2,
                    "condition": "good",
                },
                {
                    "line_id": apple_line_id,
                    "quantity_accepted": 6,
                    "quantity_rejected": 4,
                    "condition": "perishable",
                    "lot_code": "LOT-APP-99",
                },
            ],
            "notes": "2 torn rice bags and 4 spoiled apple cases rejected",
        },
    )
    assert insp_resp.status_code == 200
    insp = insp_resp.json()
    assert insp["status"] == "partially_accepted"

    # 5. Post accepted quantities to inventory (exact quantities only)
    post_resp = client.post(
        f"/api/v1/donations/{don_id}/post-inventory",
        headers=STAFF_HEADERS,
        json={"idempotency_key": "idem-don-001"},
    )
    assert post_resp.status_code == 200
    post_data = post_resp.json()
    assert post_data["idempotent_replay"] is False
    assert post_data["donation"]["status"] == "posted"
    assert len(post_data["movements"]) == 2
    posted_qty_by_code = {m["item_code"]: m["quantity"] for m in post_data["movements"]}
    assert posted_qty_by_code == {"RICE-5LB": 18.0, "APPLES-CASE": 6.0}

    # 6. Duplicate post attempt must NOT double-post
    dup_resp = client.post(
        f"/api/v1/donations/{don_id}/post-inventory",
        headers=STAFF_HEADERS,
        json={"idempotency_key": "idem-don-001"},
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["idempotent_replay"] is True

    # 7. Acknowledge donation
    ack_resp = client.post(
        f"/api/v1/donations/{don_id}/acknowledge",
        headers=STAFF_HEADERS,
    )
    assert ack_resp.status_code == 200
    ack = ack_resp.json()
    assert ack["acknowledgement_id"].startswith("ACK-DON-")
    assert len(ack["accepted_items"]) == 2
    assert ack["notice"] == FINANCE_BOUNDARY_NOTICE

    # 8. Reconcile inventory: balances match movements and rejected stock is excluded
    rec_inv = client.get(
        "/api/v1/donations-purchasing/inventory/reconcile", headers=STAFF_HEADERS
    )
    assert rec_inv.status_code == 200
    summary = rec_inv.json()
    assert summary["reconciled"] is True
    assert summary["movement_count"] == 2
    assert summary["rejected_quantity_excluded_from_stock"] == 6.0
    by_code = {i["item_code"]: i["available_quantity"] for i in summary["items"]}
    assert by_code == {"RICE-5LB": 18.0, "APPLES-CASE": 6.0}


def test_rejected_donation_never_enters_available_stock() -> None:
    create_resp = client.post(
        "/api/v1/donations",
        headers=STAFF_HEADERS,
        json={
            "donor_name": "Anonymous Dropoff",
            "donor_type": "individual",
            "donation_date": "2026-12-16",
            "items": [
                {
                    "item_code": "MILK-GAL",
                    "item_name": "Whole Milk 1gal",
                    "unit": "gallon",
                    "quantity_pledged": 5,
                    "condition": "expired",
                }
            ],
        },
    )
    don_id = create_resp.json()["donation_id"]
    line_id = create_resp.json()["items"][0]["line_id"]

    client.post(f"/api/v1/donations/{don_id}/receive", headers=STAFF_HEADERS, json={})
    insp = client.post(
        f"/api/v1/donations/{don_id}/inspect",
        headers=STAFF_HEADERS,
        json={
            "inspections": [
                {
                    "line_id": line_id,
                    "quantity_accepted": 0,
                    "quantity_rejected": 5,
                    "condition": "expired",
                }
            ]
        },
    )
    assert insp.status_code == 200
    assert insp.json()["status"] == "rejected"

    # Attempting to post a rejected donation must fail with 409
    post_resp = client.post(
        f"/api/v1/donations/{don_id}/post-inventory", headers=STAFF_HEADERS, json={}
    )
    assert post_resp.status_code == 409

    rec_inv = client.get(
        "/api/v1/donations-purchasing/inventory/reconcile", headers=STAFF_HEADERS
    ).json()
    assert rec_inv["reconciled"] is True
    assert rec_inv["movement_count"] == 0
    assert rec_inv["items"] == []
    assert rec_inv["rejected_quantity_excluded_from_stock"] == 5.0


def test_monetary_donation_distinct_from_accounting_and_inventory() -> None:
    resp = client.post(
        "/api/v1/monetary-donations",
        headers=STAFF_HEADERS,
        json={
            "donor_name": "Bear Valley Civic Club",
            "donor_type": "organization",
            "amount_usd": 500.0,
            "received_date": "2026-12-16",
            "payment_method": "check",
            "purpose_restriction": "Fresh produce purchases",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["affects_physical_inventory"] is False
    assert data["accounting_boundary_notice"] == FINANCE_BOUNDARY_NOTICE

    # Physical inventory remains untouched
    rec_inv = client.get(
        "/api/v1/donations-purchasing/inventory/reconcile", headers=STAFF_HEADERS
    ).json()
    assert rec_inv["movement_count"] == 0


def test_purchasing_requires_explicit_director_approval_and_posts_once() -> None:
    # 1. Create supplier
    sup_resp = client.post(
        "/api/v1/suppliers",
        headers=STAFF_HEADERS,
        json={
            "name": "Mountain Wholesale Foods",
            "contact_name": "Sam Patel",
            "contact_email": "orders@mountainwholesale.example",
            "categories": ["dry_goods", "produce"],
        },
    )
    assert sup_resp.status_code == 201
    supplier_id = sup_resp.json()["supplier_id"]

    # 2. Configure threshold & verify advisory reorder suggestion
    client.post(
        "/api/v1/donations-purchasing/inventory/thresholds",
        headers=STAFF_HEADERS,
        json={
            "item_code": "BEANS-CAN",
            "item_name": "Black Beans 15oz",
            "unit": "can",
            "min_quantity": 50,
        },
    )
    sug_resp = client.get(
        "/api/v1/donations-purchasing/inventory/reorder-suggestions", headers=STAFF_HEADERS
    )
    assert sug_resp.status_code == 200
    assert sug_resp.json()["advisory_only"] is True
    assert sug_resp.json()["suggestions"][0]["suggested_order_quantity"] == 50.0
    assert sug_resp.json()["suggestions"][0]["requires_human_approval"] is True

    # 3. Create PO
    po_resp = client.post(
        "/api/v1/purchase-orders",
        headers=STAFF_HEADERS,
        json={
            "supplier_id": supplier_id,
            "lines": [
                {
                    "item_code": "BEANS-CAN",
                    "item_name": "Black Beans 15oz",
                    "unit": "can",
                    "quantity_ordered": 60,
                    "unit_cost_usd": 1.15,
                }
            ],
        },
    )
    assert po_resp.status_code == 201
    po_id = po_resp.json()["po_id"]
    assert po_resp.json()["status"] == "pending_approval"

    # 4. Cannot receive unapproved PO
    blocked_rec = client.post(
        f"/api/v1/purchase-orders/{po_id}/receive",
        headers=STAFF_HEADERS,
        json={"invoice_reference": "INV-9001"},
    )
    assert blocked_rec.status_code == 409

    # 5. Staff role cannot approve PO (requires director/admin)
    staff_approve = client.post(
        f"/api/v1/purchase-orders/{po_id}/approve",
        headers=STAFF_HEADERS,
        json={"reason": "Trying to self-approve"},
    )
    assert staff_approve.status_code == 403

    # 6. Director explicitly approves PO
    dir_approve = client.post(
        f"/api/v1/purchase-orders/{po_id}/approve",
        headers=DIRECTOR_HEADERS,
        json={"reason": "Approved for winter restock"},
    )
    assert dir_approve.status_code == 200
    assert dir_approve.json()["status"] == "approved"
    assert dir_approve.json()["approved_by"] == "director-elena"

    # 7. Receive with invoice reference
    rec_po = client.post(
        f"/api/v1/purchase-orders/{po_id}/receive",
        headers=STAFF_HEADERS,
        json={"invoice_reference": "INV-9001"},
    )
    assert rec_po.status_code == 200
    assert rec_po.json()["status"] == "received"
    assert rec_po.json()["invoice_reference"] == "INV-9001"

    # 8. Post to inventory once; replay is idempotent
    post_1 = client.post(
        f"/api/v1/purchase-orders/{po_id}/post-inventory",
        headers=STAFF_HEADERS,
        json={"idempotency_key": "idem-po-9001"},
    )
    assert post_1.status_code == 200
    assert post_1.json()["idempotent_replay"] is False
    assert post_1.json()["movements"][0]["receipt_reference"] == "INV-9001"

    post_2 = client.post(
        f"/api/v1/purchase-orders/{po_id}/post-inventory",
        headers=STAFF_HEADERS,
        json={"idempotency_key": "idem-po-9001"},
    )
    assert post_2.status_code == 200
    assert post_2.json()["idempotent_replay"] is True

    # 9. Reconcile proves 60 cans posted once, and reorder suggestion is now cleared
    rec_inv = client.get(
        "/api/v1/donations-purchasing/inventory/reconcile", headers=STAFF_HEADERS
    ).json()
    assert rec_inv["reconciled"] is True
    assert rec_inv["items"][0]["available_quantity"] == 60.0

    sug_after = client.get(
        "/api/v1/donations-purchasing/inventory/reorder-suggestions", headers=STAFF_HEADERS
    ).json()
    assert sug_after["count"] == 0


def test_role_enforcement_and_ui_route_mounts_cleanly() -> None:
    forbidden = client.get("/api/v1/donations", headers=VOLUNTEER_HEADERS)
    assert forbidden.status_code == 403

    ui_resp = client.get("/ui/donations")
    assert ui_resp.status_code == 200
    assert "Donation Receiving &amp; Purchasing" in ui_resp.text
    assert FINANCE_BOUNDARY_NOTICE in ui_resp.text
