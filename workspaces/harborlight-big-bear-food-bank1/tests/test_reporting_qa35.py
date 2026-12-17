"""Regression tests for PR QA-35 — Reporting and Management Dashboard."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.distribution_models import (
    DistributionEvent,
    DistributionLocation,
    DistributionPackage,
    PackageItemLine,
    PackageStatus,
)
from app.distribution_service import distribution_service
from app.donation_models import (
    Donation,
    DonationSource,
    DonationStatus,
    DonationType,
    Donor,
    DonorType,
)
from app.donation_service import donation_service
from app.inventory_models import (
    InventoryLot,
    LotStatus,
    MovementType,
    StockMovement,
)
from app.inventory_service import inventory_service
from app.main import app
from app.models import (
    ConsentPreferences,
    HouseholdRecord,
    IntakeMethod,
    IntakeRequestRecord,
    IntakeStatus,
)
from app.referral_models import (
    PartnerRecord,
    ReferralCategory,
    ReferralRecord,
    ReferralStatus,
    ReferralUrgency,
)
from app.referral_service import referral_service
from app.store import intake_store
from app.training_models import (
    AttendanceRecord,
    AttendanceStatus,
    PersonnelRecord,
    PersonType,
    ShiftRecord,
)
from app.training_service import training_service

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_all_stores() -> None:
    intake_store.reset()
    inventory_service.reset()
    distribution_service.reset()
    donation_service.reset()
    training_service.reset()
    referral_service.reset()


def _seed_operational_data() -> None:
    """Seed realistic records across all domains, including PII to verify redaction."""
    now = datetime.now(timezone.utc)
    today = now.date()

    # 1. Households & Assistance Requests
    hh1 = HouseholdRecord(
        id="hh-1",
        primary_contact_name="Elena Vasquez-SecretPII",
        household_size=4,
        adults_count=2,
        children_count=2,
        seniors_count=0,
        phone="555-019-8877",
        email="elena.secret@example.com",
        zip_code="92315",
        preferred_language="es",
        consent=ConsentPreferences(),
        created_at=now,
        updated_at=now,
    )
    hh2 = HouseholdRecord(
        id="hh-2",
        primary_contact_name="Marcus Sterling-SecretPII",
        household_size=2,
        adults_count=1,
        children_count=0,
        seniors_count=1,
        phone="555-019-9944",
        email="marcus.secret@example.com",
        zip_code="92314",
        preferred_language="en",
        consent=ConsentPreferences(),
        created_at=now,
        updated_at=now,
    )
    intake_store._households[hh1.id] = hh1
    intake_store._households[hh2.id] = hh2

    req1 = IntakeRequestRecord(
        id="req-1",
        household_id=hh1.id,
        intake_method=IntakeMethod.WALK_IN,
        status=IntakeStatus.PENDING_REVIEW,
        household_size_at_intake=4,
        notes="Weekly grocery support",
        created_at=now,
        updated_at=now,
    )
    req2 = IntakeRequestRecord(
        id="req-2",
        household_id=hh2.id,
        intake_method=IntakeMethod.PHONE,
        status=IntakeStatus.APPROVED,
        household_size_at_intake=2,
        notes="Senior box request",
        created_at=now,
        updated_at=now,
    )
    intake_store._requests[req1.id] = req1
    intake_store._requests[req2.id] = req2

    # 2. Inventory & Food Waste
    lot1 = InventoryLot(
        id="lot-1",
        sku="RICE-5LB",
        item_name="White Rice 5lb",
        category="dry_goods",
        source_type="purchase",
        unit_of_measure="lb",
        quantity_on_hand=100.0,
        quantity_reserved=0.0,
        quantity_damaged=0.0,
        received_at=now,
        lot_number="LOT-RICE-01",
        storage_location="Aisle-1",
        condition="good",
        status=LotStatus.AVAILABLE,
    )
    lot2 = InventoryLot(
        id="lot-2",
        sku="APPLES-CASE",
        item_name="Fresh Apples",
        category="produce",
        source_type="donation",
        unit_of_measure="case",
        quantity_on_hand=16.0,
        quantity_reserved=0.0,
        quantity_damaged=4.0,
        received_at=now,
        lot_number="LOT-APP-02",
        storage_location="Cooler-1",
        condition="damaged",
        status=LotStatus.QUARANTINED,
    )
    inventory_service._lots[lot1.id] = lot1
    inventory_service._lots[lot2.id] = lot2
    inventory_service._movements.append(
        StockMovement(
            id="mov-1",
            lot_id=lot2.id,
            sku=lot2.sku,
            movement_type=MovementType.DAMAGE,
            quantity_delta=-4.0,
            quantity_before=20.0,
            quantity_after=16.0,
            storage_location="Cooler-1",
            actor="staff-1",
            reason="Bruised in transit",
            created_at=now,
        )
    )

    # 3. Distributions
    loc = DistributionLocation(
        id="loc-1",
        name="Big Bear Main Pantry",
        address="100 Pine St",
        capacity_households=100,
        created_at=now,
    )
    distribution_service._locations[loc.id] = loc
    ev = DistributionEvent(
        id="ev-1",
        name="Saturday Pantry",
        location_id=loc.id,
        event_date=today,
        target_households=50,
        created_at=now,
    )
    distribution_service._events[ev.id] = ev
    pkg1 = DistributionPackage(
        id="pkg-1",
        event_id=ev.id,
        household_id=hh1.id,
        household_size=4,
        status=PackageStatus.COMPLETED,
        lines=[
            PackageItemLine(
                line_id="line-1",
                requested_sku="RICE-5LB",
                selected_sku="RICE-5LB",
                item_name="White Rice 5lb",
                category="dry_goods",
                requested_quantity=2.0,
                allocated_quantity=2.0,
                shortage_quantity=0.0,
                status="fulfilled",
            )
        ],
        created_by="staff-1",
        created_at=now,
        completed_by="staff-1",
        completed_at=now,
    )
    pkg2 = DistributionPackage(
        id="pkg-2",
        event_id=ev.id,
        household_id=hh2.id,
        household_size=2,
        status=PackageStatus.PREPARED,
        lines=[
            PackageItemLine(
                line_id="line-2",
                requested_sku="RICE-5LB",
                selected_sku="RICE-5LB",
                item_name="White Rice 5lb",
                category="dry_goods",
                requested_quantity=1.0,
                allocated_quantity=1.0,
                shortage_quantity=0.0,
                status="fulfilled",
            )
        ],
        created_by="staff-1",
        created_at=now,
    )
    distribution_service._packages[pkg1.id] = pkg1
    distribution_service._packages[pkg2.id] = pkg2

    # 4. Donations
    donor = Donor(
        id="donor-1",
        name="Donor Confidential-PII",
        donor_type=DonorType.INDIVIDUAL,
        contact_email="donor.private@example.com",
        contact_phone="555-777-6666",
        mailing_address="742 Evergreen Terrace",
        created_at=now,
        updated_at=now,
    )
    donation_service._donors[donor.id] = donor
    don = Donation(
        id="don-1",
        donor_id=donor.id,
        donor_name=donor.name,
        donation_type=DonationType.MONETARY,
        donation_source=DonationSource.ONLINE_CAMPAIGN,
        status=DonationStatus.RECEIVED,
        monetary_amount_usd=250.50,
        received_at=now,
        created_at=now,
        updated_at=now,
    )
    donation_service._donations[don.id] = don

    # 5. Volunteers & Attendance
    person = PersonnelRecord(
        person_id="per-1",
        display_name="Vol Private-PII",
        person_type=PersonType.VOLUNTEER,
        role="distribution_volunteer",
        active=True,
        email="vol.private@example.com",
        phone="555-333-2222",
        created_at=now,
    )
    training_service._personnel[person.person_id] = person
    shift = ShiftRecord(
        shift_id="shift-1",
        title="Morning Sort",
        shift_date=today,
        start_time="08:00",
        end_time="12:00",
        site_name="Warehouse",
        required_role="distribution_volunteer",
        capacity=5,
        created_at=now,
    )
    training_service._shifts[shift.shift_id] = shift
    att = AttendanceRecord(
        attendance_id="att-1",
        shift_id=shift.shift_id,
        person_id=person.person_id,
        display_name=person.display_name,
        status=AttendanceStatus.CHECKED_IN,
        check_in_time=now - timedelta(hours=4),
        check_out_time=now,
        hours_logged=4.0,
    )
    training_service._attendance[att.attendance_id] = att

    # 6. Referrals
    partner = PartnerRecord(
        id="partner-1",
        name="Bear Valley Housing",
        contact_name="Intake Desk",
        categories=[ReferralCategory.HOUSING],
        contact_email="intake@bv-housing.org",
        created_at=now,
        updated_at=now,
    )
    referral_service._partners[partner.id] = partner
    ref = ReferralRecord(
        id="ref-1",
        household_id=hh1.id,
        client_name="Elena Vasquez-SecretPII",
        contact_phone="555-019-8877",
        contact_email="elena.secret@example.com",
        household_size=4,
        partner_id=partner.id,
        partner_name=partner.name,
        category=ReferralCategory.HOUSING,
        urgency=ReferralUrgency.HIGH,
        status=ReferralStatus.SUBMITTED,
        summary_notes="Rent assistance needed",
        created_by="staff-1",
        consent={"client_consented": True, "consent_method": "verbal"},
        created_at=now,
        updated_at=now,
    )
    referral_service._referrals[ref.id] = ref


def test_dashboard_reconciles_all_domain_reports() -> None:
    _seed_operational_data()

    resp = client.get("/api/v1/reports/dashboard")
    assert resp.status_code == 200
    data = resp.json()

    # Households
    assert data["households"]["total_households"] == 2
    assert data["households"]["total_individuals"] == 6
    assert data["households"]["total_adults"] == 3
    assert data["households"]["total_children"] == 2
    assert data["households"]["total_seniors"] == 1
    assert data["households"]["average_household_size"] == 3.0
    assert data["households"]["by_zip_code"] == {"92314": 1, "92315": 1}

    # Assistance requests
    assert data["assistance_requests"]["total_requests"] == 2
    assert data["assistance_requests"]["approved_requests"] == 1
    assert data["assistance_requests"]["pending_requests"] == 1

    # Inventory
    assert data["inventory"]["total_lots"] == 2
    assert data["inventory"]["active_lots"] == 1
    assert data["inventory"]["quarantined_lots"] == 1
    assert data["inventory"]["total_quantity_on_hand"] == 116.0
    assert data["inventory"]["total_quantity_damaged"] == 4.0

    # Food waste
    assert data["food_waste"]["total_damaged_units"] == 4.0
    assert data["food_waste"]["affected_lots_count"] == 1
    assert data["food_waste"]["quarantined_lots_count"] == 1
    assert data["food_waste"]["waste_movements_count"] == 1

    # Distributions
    assert data["distributions"]["total_events"] == 1
    assert data["distributions"]["total_packages"] == 2
    assert data["distributions"]["completed_packages"] == 1
    assert data["distributions"]["pending_packages"] == 1
    assert data["distributions"]["unique_households_served"] == 1
    assert data["distributions"]["total_units_distributed"] == 2.0

    # Donations
    assert data["donations"]["total_donors"] == 1
    assert data["donations"]["total_donations"] == 1
    assert data["donations"]["monetary_total_usd"] == 250.5

    # Volunteers
    assert data["volunteers"]["active_volunteers"] == 1
    assert data["volunteers"]["total_shifts"] == 1
    assert data["volunteers"]["total_hours_logged"] == 4.0

    # Referrals
    assert data["referrals"]["total_partners"] == len(referral_service._partners)
    assert data["referrals"]["total_referrals"] == 1
    assert data["referrals"]["open_referrals"] == 1

    # Outstanding tasks
    tasks = data["outstanding_tasks"]
    assert tasks["pending_assistance_requests"] == 1
    assert tasks["incomplete_distribution_packages"] == 1
    assert tasks["open_referrals"] == 1
    assert tasks["quarantined_or_recalled_lots"] == 1
    assert tasks["total_outstanding"] >= 4


def test_date_filtering_includes_and_excludes_records() -> None:
    _seed_operational_data()
    today = date.today()
    future_start = (today + timedelta(days=5)).isoformat()
    future_end = (today + timedelta(days=10)).isoformat()

    # Future range should exclude today's records
    resp = client.get(
        f"/api/v1/reports/dashboard?start_date={future_start}&end_date={future_end}"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["households"]["total_households"] == 0
    assert data["distributions"]["total_packages"] == 0
    assert data["donations"]["total_donations"] == 0
    assert data["referrals"]["total_referrals"] == 0

    # Today's range should include today's records
    today_str = today.isoformat()
    resp_today = client.get(
        f"/api/v1/reports/households?start_date={today_str}&end_date={today_str}"
    )
    assert resp_today.status_code == 200
    assert resp_today.json()["total_households"] == 2

    # Invalid date range returns 400
    bad = client.get(
        f"/api/v1/reports/dashboard?start_date={future_end}&end_date={future_start}"
    )
    assert bad.status_code == 400


def test_exports_require_authorization_and_restrict_pii() -> None:
    _seed_operational_data()

    # Unauthorized roles (missing, viewer, volunteer) must be rejected with 403
    assert client.get("/api/v1/reports/export/csv").status_code == 403
    assert (
        client.get(
            "/api/v1/reports/export/csv", headers={"X-User-Role": "viewer"}
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/reports/export/pdf", headers={"X-User-Role": "volunteer"}
        ).status_code
        == 403
    )

    # Authorized CSV export succeeds
    csv_resp = client.get(
        "/api/v1/reports/export/csv?report_type=dashboard",
        headers={"X-User-Role": "manager"},
    )
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    csv_text = csv_resp.text
    assert "section,metric,value" in csv_text
    assert "households,total_households,2" in csv_text
    assert "donations,monetary_total_usd,250.5" in csv_text

    # Authorized PDF export succeeds and is valid PDF 1.4
    pdf_resp = client.get(
        "/api/v1/reports/export/pdf?report_type=dashboard",
        headers={"X-User-Role": "admin"},
    )
    assert pdf_resp.status_code == 200
    assert "application/pdf" in pdf_resp.headers["content-type"]
    pdf_bytes = pdf_resp.content
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_bytes

    # PII must NEVER appear in CSV or PDF exports
    pii_tokens = [
        "Elena Vasquez-SecretPII",
        "Marcus Sterling-SecretPII",
        "elena.secret@example.com",
        "marcus.secret@example.com",
        "555-019-8877",
        "Donor Confidential-PII",
        "donor.private@example.com",
        "742 Evergreen Terrace",
        "Vol Private-PII",
        "vol.private@example.com",
    ]
    for token in pii_tokens:
        assert token not in csv_text
        assert token.encode("latin-1") not in pdf_bytes


def test_reporting_ui_view_renders() -> None:
    resp = client.get("/ui/reporting")
    assert resp.status_code == 200
    assert "Reporting &amp; Management Dashboard" in resp.text
    assert "/api/v1/reports/dashboard" in resp.text
