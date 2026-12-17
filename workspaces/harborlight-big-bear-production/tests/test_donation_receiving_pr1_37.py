"""PR 1.37 (PR 08) — Tests for donation receiving and inventory posting."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_full_acceptance_lifecycle_and_traceability() -> None:
    client = _client()

    # 1. Create receiving record
    create_resp = client.post(
        "/api/v1/donation-receiving/receipts",
        json={
            "donor_name": "Big Bear Mountain Grocers",
            "donor_source": "grocery_partner",
            "received_date": "2026-12-16",
            "receiver": "Maria Lopez",
            "restrictions": "Distribute within Big Bear Valley",
            "items": [
                {
                    "item_name": "Rolled Oats",
                    "sku": "OATS-500G",
                    "category": "grains",
                    "unit": "bag",
                    "location": "Dry Storage A",
                    "quantity": 25,
                    "condition": "good",
                    "lot_number": "LOT-OATS-2026-12",
                }
            ],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    receipt = create_resp.json()
    receipt_id = receipt["receipt_id"]
    line = receipt["lines"][0]
    assert receipt["status"] == "received"
    assert line["lot_number"] == "LOT-OATS-2026-12"

    # Before posting, available stock in InventoryLedger must be 0
    inv_before = client.get(f"/api/v1/inventory/items/{line['item_id']}")
    assert inv_before.status_code == 200
    assert inv_before.json()["available"] == 0

    # 2. Inspect and accept all
    inspect_resp = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/inspect",
        json={
            "inspector": "Samira Patel",
            "decisions": [
                {
                    "line_id": line["line_id"],
                    "accepted_qty": 25,
                    "rejected_qty": 0,
                    "reason": "Sealed and within best-by date",
                }
            ],
        },
    )
    assert inspect_resp.status_code == 200, inspect_resp.text
    assert inspect_resp.json()["status"] == "accepted"

    # 3. Post once to InventoryLedger
    post_resp = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/post",
        json={"actor": "Samira Patel", "idempotency_key": "post-oats-001"},
    )
    assert post_resp.status_code == 200, post_resp.text
    post_data = post_resp.json()
    assert post_data["idempotent_replay"] is False
    assert len(post_data["posted_movements"]) == 1
    movement_id = post_data["posted_movements"][0]["movement_id"]
    assert movement_id

    # Verify InventoryLedger reflects exact accepted quantity
    inv_after = client.get(f"/api/v1/inventory/items/{line['item_id']}")
    assert inv_after.status_code == 200
    assert inv_after.json()["on_hand"] == 25
    assert inv_after.json()["available"] == 25

    # 4. Link distribution to posted receipt/lot/movement
    link_resp = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/link-distribution",
        json={
            "line_id": line["line_id"],
            "distribution_id": "dist_2026_12_16_01",
            "actor": "Maria Lopez",
        },
    )
    assert link_resp.status_code == 200
    linked_line = link_resp.json()["lines"][0]
    assert linked_line["movement_id"] == movement_id
    assert "dist_2026_12_16_01" in linked_line["distribution_ids"]

    # 5. Acknowledgement requires explicit approval
    unapproved = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/acknowledge",
        json={"approved": False, "approver": "Director Kim"},
    )
    assert unapproved.status_code == 400

    approved = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/acknowledge",
        json={"approved": True, "approver": "Director Kim"},
    )
    assert approved.status_code == 200
    ack_data = approved.json()
    assert ack_data["status"] == "acknowledged"
    assert ack_data["acknowledgement_approved"] is True
    assert "LOT-OATS-2026-12" in ack_data["acknowledgement_text"]

    # 6. Reconciliation passes
    recon = client.get("/api/v1/donation-receiving/reconcile")
    assert recon.status_code == 200
    recon_data = recon.json()
    assert recon_data["reconciled"] is True
    assert recon_data["total_posted_qty"] == 25
    assert recon_data["total_rejected_qty"] == 0
    assert recon_data["ledger_reconciliation"]["reconciled"] is True


def test_partial_acceptance_posts_only_accepted_quantity() -> None:
    client = _client()
    create_resp = client.post(
        "/api/v1/donation-receiving/receipts",
        json={
            "donor_name": "Summit Community Drive",
            "donor_source": "community_drive",
            "received_date": "2026-12-16",
            "receiver": "Alex Rivera",
            "items": [
                {
                    "item_name": "Canned Black Beans",
                    "sku": "BEANS-15OZ",
                    "unit": "can",
                    "quantity": 40,
                    "condition": "fair",
                }
            ],
        },
    )
    assert create_resp.status_code == 201
    receipt_id = create_resp.json()["receipt_id"]
    line = create_resp.json()["lines"][0]

    inspect_resp = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/inspect",
        json={
            "inspector": "Alex Rivera",
            "decisions": [
                {
                    "line_id": line["line_id"],
                    "accepted_qty": 28,
                    "rejected_qty": 12,
                    "reason": "12 cans severely dented",
                }
            ],
        },
    )
    assert inspect_resp.status_code == 200
    assert inspect_resp.json()["status"] == "partially_accepted"

    post_resp = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/post",
        json={"actor": "Alex Rivera", "idempotency_key": "post-beans-001"},
    )
    assert post_resp.status_code == 200

    inv = client.get(f"/api/v1/inventory/items/{line['item_id']}").json()
    assert inv["on_hand"] == 28
    assert inv["available"] == 28

    recon = client.get("/api/v1/donation-receiving/reconcile").json()
    assert recon["reconciled"] is True
    assert recon["total_posted_qty"] == 28
    assert recon["total_rejected_qty"] == 12


def test_rejected_stock_never_becomes_available() -> None:
    client = _client()
    create_resp = client.post(
        "/api/v1/donation-receiving/receipts",
        json={
            "donor_name": "Walk-in Donor",
            "donor_source": "individual",
            "received_date": "2026-12-16",
            "receiver": "Jordan Lee",
            "items": [
                {
                    "item_name": "Whole Milk",
                    "sku": "MILK-1GAL",
                    "unit": "gallon",
                    "quantity": 6,
                    "condition": "expired",
                }
            ],
        },
    )
    assert create_resp.status_code == 201
    receipt_id = create_resp.json()["receipt_id"]
    line = create_resp.json()["lines"][0]

    inspect_resp = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/inspect",
        json={
            "inspector": "Jordan Lee",
            "decisions": [
                {
                    "line_id": line["line_id"],
                    "accepted_qty": 0,
                    "rejected_qty": 6,
                    "reason": "Expired prior to receipt",
                }
            ],
        },
    )
    assert inspect_resp.status_code == 200
    assert inspect_resp.json()["status"] == "rejected"

    # Attempting to post rejected stock must fail
    post_resp = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/post",
        json={"actor": "Jordan Lee", "idempotency_key": "post-milk-001"},
    )
    assert post_resp.status_code == 409

    # Available stock must remain 0
    inv = client.get(f"/api/v1/inventory/items/{line['item_id']}").json()
    assert inv["on_hand"] == 0
    assert inv["available"] == 0


def test_duplicate_posting_is_prevented() -> None:
    client = _client()
    create_resp = client.post(
        "/api/v1/donation-receiving/receipts",
        json={
            "donor_name": "Valley Food Bank",
            "donor_source": "food_bank",
            "received_date": "2026-12-16",
            "receiver": "Taylor Brooks",
            "items": [
                {
                    "item_name": "Peanut Butter",
                    "sku": "PB-16OZ",
                    "unit": "jar",
                    "quantity": 15,
                    "condition": "good",
                }
            ],
        },
    )
    receipt_id = create_resp.json()["receipt_id"]
    line = create_resp.json()["lines"][0]

    client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/inspect",
        json={
            "inspector": "Taylor Brooks",
            "decisions": [{"line_id": line["line_id"], "accepted_qty": 15}],
        },
    )

    first = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/post",
        json={"actor": "Taylor Brooks", "idempotency_key": "dup-key-1"},
    )
    assert first.status_code == 200
    assert first.json()["idempotent_replay"] is False

    # Replay with same idempotency key does NOT post twice
    replay = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/post",
        json={"actor": "Taylor Brooks", "idempotency_key": "dup-key-1"},
    )
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True

    # Attempt with a different key on already-posted receipt is blocked
    second_key = client.post(
        f"/api/v1/donation-receiving/receipts/{receipt_id}/post",
        json={"actor": "Taylor Brooks", "idempotency_key": "dup-key-2"},
    )
    assert second_key.status_code == 409

    # Stock must still be 15, never 30
    inv = client.get(f"/api/v1/inventory/items/{line['item_id']}").json()
    assert inv["on_hand"] == 15
    assert inv["available"] == 15


def test_monetary_donations_distinct_from_accounting_and_ui_renders() -> None:
    client = _client()

    mon_resp = client.post(
        "/api/v1/donation-receiving/monetary",
        json={
            "donor_name": "Bear Valley Civic Club",
            "donor_source": "organization",
            "received_date": "2026-12-16",
            "amount_cents": 25000,
            "payment_method": "check",
            "purpose_restriction": "Fresh produce purchases",
            "recorded_by": "Director Kim",
        },
    )
    assert mon_resp.status_code == 201
    mon = mon_resp.json()
    assert mon["accounting_grade"] is False
    assert mon["amount_display"] == "$250.00"
    assert "NOT accounting-grade finance" in mon["finance_boundary_notice"]

    list_resp = client.get("/api/v1/donation-receiving/monetary")
    assert list_resp.status_code == 200
    assert list_resp.json()["accounting_grade"] is False
    assert list_resp.json()["count"] == 1

    # UI view renders cleanly
    ui_resp = client.get("/ui/donation-receiving")
    assert ui_resp.status_code == 200
    assert "Donation Receiving &amp; Inventory Posting (PR 08)" in ui_resp.text
    assert "NOT accounting-grade finance" in ui_resp.text
    assert "RECONCILED" in ui_resp.text
