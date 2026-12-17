"""Regression tests for PR QA-31 — Donor and Donation Management Improvements."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.donation_service import donation_service
from app.inventory_service import inventory_service
from app.main import app


@pytest.fixture(autouse=True)
def reset_services():
    donation_service.reset()
    inventory_service.reset()
    yield
    donation_service.reset()
    inventory_service.reset()


client = TestClient(app)


def _create_donor(
    name: str = "Big Bear Mountain Market",
    donor_type: str = "grocery_partner",
    authorized_for_reporting: bool = True,
    authorized_for_acknowledgment: bool = True,
) -> dict:
    res = client.post(
        "/api/v1/donors",
        json={
            "name": name,
            "donor_type": donor_type,
            "contact_email": "giving@bigbearmarket.org",
            "authorized_for_reporting": authorized_for_reporting,
            "authorized_for_acknowledgment": authorized_for_acknowledgment,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_donor_crud_and_separation_from_household_records():
    donor = _create_donor()
    assert donor["id"].startswith("dnr-")
    assert donor["record_domain"] == "donor_registry"

    fetched = client.get(f"/api/v1/donors/{donor['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Big Bear Mountain Market"

    updated = client.patch(
        f"/api/v1/donors/{donor['id']}",
        json={"notes": "Weekly grocery rescue partner"},
    )
    assert updated.status_code == 200
    assert updated.json()["notes"] == "Weekly grocery rescue partner"

    # Donor records must never appear in household intake listings
    households_res = client.get("/api/v1/households")
    if households_res.status_code == 200:
        body = households_res.json()
        records = body if isinstance(body, list) else body.get("households", [])
        assert all(r.get("id") != donor["id"] for r in records)


def test_food_donation_pledge_receive_and_inventory_conversion_reconciles():
    donor = _create_donor()

    # 1. Create pledged food donation
    res = client.post(
        "/api/v1/donations",
        json={
            "donor_id": donor["id"],
            "donation_type": "food",
            "donation_source": "grocery_rescue",
            "source_detail": "Tuesday Cold-Chain Pickup",
            "receive_immediately": False,
            "items": [
                {
                    "sku": "FOOD-APPLES-01",
                    "item_name": "Fresh Gala Apples",
                    "category": "produce",
                    "quantity": 45.0,
                    "unit_of_measure": "lb",
                    "expiration_date": "2027-01-15",
                    "storage_location": "WALKIN-COOLER-A",
                    "condition": "good",
                }
            ],
        },
    )
    assert res.status_code == 201, res.text
    donation = res.json()
    assert donation["status"] == "pledged"

    # Cannot convert before receiving
    conv_early = client.post(
        f"/api/v1/donations/{donation['id']}/convert-to-inventory",
        json={"actor": "warehouse_lead"},
    )
    assert conv_early.status_code == 409

    # 2. Receive donation
    rec = client.post(
        f"/api/v1/donations/{donation['id']}/receive",
        json={"received_by": "intake_staff_1", "receiving_notes": "Temp verified 38F"},
    )
    assert rec.status_code == 200
    assert rec.json()["status"] == "received"
    assert rec.json()["received_by"] == "intake_staff_1"

    # 3. Convert to inventory
    conv = client.post(
        f"/api/v1/donations/{donation['id']}/convert-to-inventory",
        json={"actor": "warehouse_lead"},
    )
    assert conv.status_code == 200, conv.text
    converted = conv.json()
    assert converted["status"] == "converted"
    item = converted["items"][0]
    assert item["converted_to_inventory"] is True
    assert item["inventory_lot_id"] is not None
    assert item["inventory_movement_id"] is not None

    # Verify inventory lot exists and matches quantity
    lot_res = client.get(f"/api/v1/inventory/lots/{item['inventory_lot_id']}")
    assert lot_res.status_code == 200
    lot = lot_res.json()
    assert lot["sku"] == "FOOD-APPLES-01"
    assert lot["quantity_on_hand"] == 45.0
    assert lot["source_type"] == "donation"

    # Verify report reconciles donation with inventory movements
    report = client.get("/api/v1/donations/report").json()
    assert report["inventory_reconciled"] is True
    assert report["reconciliation_discrepancies"] == []
    assert report["converted_line_items"] == 1
    assert report["total_food_units"] == 45.0


def test_non_food_and_monetary_donations_and_validation():
    donor = _create_donor(name="Alpine Community Foundation", donor_type="foundation")

    # Non-food donation
    nf_res = client.post(
        "/api/v1/donations",
        json={
            "donor_id": donor["id"],
            "donation_type": "non_food",
            "donation_source": "community_drive",
            "receive_immediately": True,
            "received_by": "volunteer_coord",
            "items": [
                {
                    "sku": "HYG-SOAP-01",
                    "item_name": "Hand Soap Pack",
                    "category": "hygiene",
                    "quantity": 30,
                    "unit_of_measure": "pack",
                    "storage_location": "DRY-SHELF-C",
                }
            ],
        },
    )
    assert nf_res.status_code == 201
    nf_don = nf_res.json()
    conv = client.post(
        f"/api/v1/donations/{nf_don['id']}/convert-to-inventory",
        json={"actor": "warehouse_lead"},
    )
    assert conv.status_code == 200
    assert conv.json()["status"] == "converted"

    # Monetary donation
    mon_res = client.post(
        "/api/v1/donations",
        json={
            "donor_id": donor["id"],
            "donation_type": "monetary",
            "donation_source": "foundation_grant",
            "monetary_amount_usd": 1500.50,
            "payment_method": "ach",
            "payment_reference": "ACH-2026-991",
            "fund_designation": "Winter Emergency Food Fund",
            "receive_immediately": True,
            "received_by": "finance_lead",
        },
    )
    assert mon_res.status_code == 201
    mon_don = mon_res.json()
    assert mon_don["monetary_amount_usd"] == 1500.50

    # Monetary donation cannot be converted to physical inventory
    bad_conv = client.post(
        f"/api/v1/donations/{mon_don['id']}/convert-to-inventory",
        json={"actor": "warehouse_lead"},
    )
    assert bad_conv.status_code == 400

    # Monetary donation without amount is rejected
    bad_mon = client.post(
        "/api/v1/donations",
        json={
            "donor_id": donor["id"],
            "donation_type": "monetary",
            "donation_source": "online_campaign",
        },
    )
    assert bad_mon.status_code == 400


def test_acknowledgments_and_tax_receipt_guardrails():
    donor = _create_donor(name="Jane Doe", donor_type="individual")
    unauth_donor = _create_donor(
        name="Anonymous Donor",
        donor_type="individual",
        authorized_for_reporting=False,
        authorized_for_acknowledgment=False,
    )

    don = client.post(
        "/api/v1/donations",
        json={
            "donor_id": donor["id"],
            "donation_type": "monetary",
            "donation_source": "online_campaign",
            "monetary_amount_usd": 100.0,
            "receive_immediately": True,
            "received_by": "staff_1",
        },
    ).json()

    # Standard thank-you acknowledgment succeeds without making tax determination
    ack_res = client.post(
        f"/api/v1/donations/{don['id']}/acknowledgments",
        json={
            "acknowledgment_type": "thank_you",
            "authorized_by": "director_smith",
            "channel": "email",
        },
    )
    assert ack_res.status_code == 201, ack_res.text
    ack = ack_res.json()
    assert ack["tax_deductibility_determined"] is False
    assert ack["tax_receipt_issued"] is False
    assert "no tax-deductibility determination" in ack["disclaimer"].lower()

    # Tax receipt without approved organizational process is strictly blocked (403)
    blocked_tax = client.post(
        f"/api/v1/donations/{don['id']}/acknowledgments",
        json={
            "acknowledgment_type": "tax_receipt",
            "authorized_by": "director_smith",
            "approved_tax_process_enabled": False,
        },
    )
    assert blocked_tax.status_code == 403

    # Tax receipt WITH approved organizational process & reference succeeds
    approved_tax = client.post(
        f"/api/v1/donations/{don['id']}/acknowledgments",
        json={
            "acknowledgment_type": "tax_receipt",
            "authorized_by": "director_smith",
            "approved_tax_process_enabled": True,
            "approved_process_reference": "ORG-POLICY-2026-TAX-01",
        },
    )
    assert approved_tax.status_code == 201
    assert approved_tax.json()["tax_receipt_issued"] is True
    assert approved_tax.json()["tax_deductibility_determined"] is False
    assert approved_tax.json()["approved_process_reference"] == "ORG-POLICY-2026-TAX-01"

    # Unauthorized donor cannot receive acknowledgments and is excluded from donor reporting
    unauth_don = client.post(
        "/api/v1/donations",
        json={
            "donor_id": unauth_donor["id"],
            "donation_type": "monetary",
            "donation_source": "individual_drop_off",
            "monetary_amount_usd": 50.0,
            "receive_immediately": True,
            "received_by": "staff_1",
        },
    ).json()

    blocked_unauth = client.post(
        f"/api/v1/donations/{unauth_don['id']}/acknowledgments",
        json={
            "acknowledgment_type": "thank_you",
            "authorized_by": "director_smith",
        },
    )
    assert blocked_unauth.status_code == 403

    report = client.get("/api/v1/donations/report").json()
    assert report["total_donors"] == 2
    assert report["authorized_reporting_donors"] == 1
    assert len(report["authorized_donor_summaries"]) == 1
    assert report["authorized_donor_summaries"][0]["donor_id"] == donor["id"]
    assert report["total_monetary_usd"] == 150.0


def test_donor_history_and_donations_ui():
    donor = _create_donor(name="Big Bear Rotary", donor_type="community_group")
    client.post(
        "/api/v1/donations",
        json={
            "donor_id": donor["id"],
            "donation_type": "monetary",
            "donation_source": "community_drive",
            "monetary_amount_usd": 500.0,
            "receive_immediately": True,
            "received_by": "staff_1",
        },
    )

    hist = client.get(f"/api/v1/donors/{donor['id']}/history")
    assert hist.status_code == 200
    data = hist.json()
    assert data["total_donations"] == 1
    assert data["total_monetary_usd"] == 500.0

    ui_res = client.get("/donations")
    assert ui_res.status_code == 200
    assert "PR QA-31" in ui_res.text
    assert "Donor &amp; Donation Management" in ui_res.text
