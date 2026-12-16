"""Tests for PR 1.14 — 7.2 Director Dashboard and Reconciled Reports."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.director_reports import (
    ACCOUNTING_BOUNDARY_NOTICE,
    director_report_service,
)
from app.main import create_app


@pytest.fixture(autouse=True)
def _reset_director_store() -> None:
    director_report_service.reset()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def _seed_sample_records(client: TestClient) -> None:
    # Requests (in-window and out-of-window)
    client.post(
        "/api/v1/director/records/requests",
        json={
            "request_id": "req-1",
            "household_id": "hh-101",
            "status": "fulfilled",
            "created_at": "2026-12-10T18:00:00Z",
            "household_size": 4,
        },
    )
    client.post(
        "/api/v1/director/records/requests",
        json={
            "request_id": "req-2",
            "household_id": "hh-102",
            "status": "partially_fulfilled",
            "created_at": "2026-12-11T18:00:00Z",
            "household_size": None,  # missing size must not be fabricated
        },
    )
    client.post(
        "/api/v1/director/records/requests",
        json={
            "request_id": "req-outside",
            "household_id": "hh-999",
            "status": "submitted",
            "created_at": "2026-11-01T18:00:00Z",
            "household_size": 2,
        },
    )

    # Visits (distinct from households and distributions)
    client.post(
        "/api/v1/director/records/visits",
        json={
            "visit_id": "vis-1",
            "household_id": "hh-101",
            "visit_type": "appointment",
            "checked_in_at": "2026-12-10T19:00:00Z",
        },
    )
    client.post(
        "/api/v1/director/records/visits",
        json={
            "visit_id": "vis-2",
            "household_id": "hh-101",
            "visit_type": "walk_in",
            "checked_in_at": "2026-12-11T19:00:00Z",
        },
    )
    client.post(
        "/api/v1/director/records/visits",
        json={
            "visit_id": "vis-3",
            "household_id": "hh-102",
            "visit_type": "appointment",
            "checked_in_at": "2026-12-11T20:00:00Z",
        },
    )

    # Distributions: hh-101 gets 2 distributions (1 full, 1 partial), hh-102 gets 1 partial with missing size
    client.post(
        "/api/v1/director/records/distributions",
        json={
            "distribution_id": "dist-1",
            "household_id": "hh-101",
            "request_id": "req-1",
            "fulfilled_at": "2026-12-10T19:30:00Z",
            "fulfillment_status": "full",
            "requested_units": 10,
            "distributed_units": 10,
            "household_size": 4,
        },
    )
    client.post(
        "/api/v1/director/records/distributions",
        json={
            "distribution_id": "dist-2",
            "household_id": "hh-101",
            "request_id": "req-1",
            "fulfilled_at": "2026-12-11T19:30:00Z",
            "fulfillment_status": "partial",
            "requested_units": 10,
            "distributed_units": 7,
            "household_size": 4,
        },
    )
    client.post(
        "/api/v1/director/records/distributions",
        json={
            "distribution_id": "dist-3",
            "household_id": "hh-102",
            "request_id": "req-2",
            "fulfilled_at": "2026-12-11T20:30:00Z",
            "fulfillment_status": "partial",
            "requested_units": 8,
            "distributed_units": 5,
            "household_size": None,
        },
    )

    # Inventory snapshot + write-off
    client.post(
        "/api/v1/director/records/inventory",
        json={
            "sku": "SKU-BEANS",
            "on_hand": 100,
            "reserved": 20,
            "min_threshold": 30,
            "near_expiry_lots": 1,
            "held_lots": 1,
            "expired_lots": 0,
            "recalled_lots": 0,
        },
    )
    client.post(
        "/api/v1/director/records/inventory",
        json={
            "sku": "SKU-MILK",
            "on_hand": 15,
            "reserved": 10,
            "min_threshold": 10,
            "near_expiry_lots": 2,
            "held_lots": 0,
            "expired_lots": 1,
            "recalled_lots": 1,
        },
    )
    client.post(
        "/api/v1/director/records/write-offs",
        json={
            "write_off_id": "wo-1",
            "sku": "SKU-MILK",
            "quantity": 6,
            "reason": "expired",
            "recorded_at": "2026-12-11T16:00:00Z",
        },
    )

    # Donations (in-kind accepted + rejected, monetary operational log)
    client.post(
        "/api/v1/director/records/donations",
        json={
            "donation_id": "don-1",
            "donation_type": "in_kind",
            "status": "posted",
            "units_posted": 50,
            "recorded_at": "2026-12-10T15:00:00Z",
        },
    )
    client.post(
        "/api/v1/director/records/donations",
        json={
            "donation_id": "don-2",
            "donation_type": "in_kind",
            "status": "rejected",
            "units_posted": 0,
            "recorded_at": "2026-12-10T16:00:00Z",
        },
    )
    client.post(
        "/api/v1/director/records/donations",
        json={
            "donation_id": "don-3",
            "donation_type": "monetary",
            "status": "accepted",
            "monetary_amount_usd": 250.0,
            "recorded_at": "2026-12-11T15:00:00Z",
        },
    )

    # Volunteer shifts
    client.post(
        "/api/v1/director/records/volunteer-shifts",
        json={
            "shift_id": "sh-1",
            "shift_date": "2026-12-10",
            "required_volunteers": 4,
            "assigned_volunteers": 4,
            "hours_logged": 16.0,
        },
    )
    client.post(
        "/api/v1/director/records/volunteer-shifts",
        json={
            "shift_id": "sh-2",
            "shift_date": "2026-12-11",
            "required_volunteers": 4,
            "assigned_volunteers": 2,
            "hours_logged": 7.5,
        },
    )

    # Referrals (sent vs service_received)
    client.post(
        "/api/v1/director/records/referrals",
        json={
            "referral_id": "ref-1",
            "household_id": "hh-101",
            "status": "service_received",
            "sent_at": "2026-12-10T17:00:00Z",
        },
    )
    client.post(
        "/api/v1/director/records/referrals",
        json={
            "referral_id": "ref-2",
            "household_id": "hh-102",
            "status": "sent",
            "sent_at": "2026-12-11T17:00:00Z",
        },
    )

    # Communication exceptions
    client.post(
        "/api/v1/director/records/comm-exceptions",
        json={
            "exception_id": "ce-1",
            "channel": "sms",
            "exception_type": "delivery_failed",
            "recorded_at": "2026-12-11T18:30:00Z",
        },
    )
    client.post(
        "/api/v1/director/records/comm-exceptions",
        json={
            "exception_id": "ce-2",
            "channel": "email",
            "exception_type": "opt_out_blocked",
            "recorded_at": "2026-12-11T19:00:00Z",
        },
    )


def test_metrics_catalog_defines_semantics_and_sources(client: TestClient) -> None:
    resp = client.get("/api/v1/director/metrics-catalog")
    assert resp.status_code == 200
    catalog = resp.json()
    ids = {m["metric_id"] for m in catalog}
    assert {
        "households_served",
        "people_served",
        "requests_total",
        "visits_total",
        "fulfillment_rate",
        "unmet_demand_units",
        "inventory_risk",
        "write_offs_waste",
        "donations_posted",
        "volunteer_coverage",
        "referrals_outcome",
        "communication_exceptions",
    }.issubset(ids)
    for m in catalog:
        assert m["numerator"]
        assert m["denominator"]
        assert m["source_system"]
        assert m["timezone_policy"]


def test_dashboard_distinguishes_entities_and_reconciles(client: TestClient) -> None:
    _seed_sample_records(client)
    resp = client.get(
        "/api/v1/director/dashboard",
        params={"start_date": "2026-12-10", "end_date": "2026-12-11", "timezone": "America/Los_Angeles"},
    )
    assert resp.status_code == 200
    data = resp.json()

    # Entity distinction: 2 unique households, 4 recorded people (1 missing size not fabricated), 2 requests, 3 visits, 3 distributions
    ec = data["entity_counts"]
    assert ec["households_served"] == 2
    assert ec["people_served_recorded"] == 4
    assert ec["households_with_missing_size"] == 1
    assert ec["requests_total"] == 2
    assert ec["visits_total"] == 3
    assert ec["visits_appointment"] == 2
    assert ec["visits_walk_in"] == 1
    assert ec["distributions_total"] == 3

    # Fulfillment & unmet demand
    ful = data["fulfillment"]
    assert ful["full_distributions"] == 1
    assert ful["partial_distributions"] == 2
    assert ful["requested_units"] == 28
    assert ful["distributed_units"] == 22
    assert ful["unmet_demand_units"] == 6

    # Inventory & food safety & write-offs
    inv = data["inventory_and_food_safety"]
    assert inv["tracked_skus"] == 2
    assert inv["total_on_hand"] == 115
    assert inv["total_reserved"] == 30
    assert inv["total_available"] == 85
    assert inv["low_stock_skus"] == 1  # SKU-MILK available=5 <= 10
    assert inv["near_expiry_lots"] == 3
    assert inv["held_lots"] == 1
    assert inv["expired_lots"] == 1
    assert inv["recalled_lots"] == 1
    assert inv["write_off_units"] == 6

    # Donations + accounting boundary notice
    don = data["donations"]
    assert don["in_kind_units_posted"] == 50
    assert don["in_kind_rejected_count"] == 1
    assert don["monetary_log_total_usd"] == 250.0
    assert data["accounting_boundary_notice"] == ACCOUNTING_BOUNDARY_NOTICE

    # Volunteers
    vol = data["volunteers"]
    assert vol["scheduled_shifts"] == 2
    assert vol["understaffed_shifts"] == 1
    assert vol["coverage_rate"] == 0.75
    assert vol["total_hours_logged"] == 23.5

    # Referrals (sent vs service_received)
    ref = data["referrals"]
    assert ref["referrals_sent"] == 2
    assert ref["referrals_service_received"] == 1
    assert ref["referrals_unconfirmed"] == 1

    # Communication exceptions
    comm = data["communication_exceptions"]
    assert comm["total_exceptions"] == 2
    assert comm["delivery_failed"] == 1
    assert comm["opt_out_blocked"] == 1

    # Reconciliation
    rec = data["reconciliation"]
    assert rec["reconciled"] is True
    assert rec["discrepancy_count"] == 0


def test_timezone_date_boundary_filtering(client: TestClient) -> None:
    # 2026-12-12T02:00:00Z is 2026-12-11 18:00 in America/Los_Angeles (PST, UTC-8)
    client.post(
        "/api/v1/director/records/visits",
        json={
            "visit_id": "vis-tz",
            "household_id": "hh-tz",
            "visit_type": "walk_in",
            "checked_in_at": "2026-12-12T02:00:00Z",
        },
    )
    la_resp = client.get(
        "/api/v1/director/dashboard",
        params={"start_date": "2026-12-11", "end_date": "2026-12-11", "timezone": "America/Los_Angeles"},
    )
    assert la_resp.status_code == 200
    assert la_resp.json()["entity_counts"]["visits_total"] == 1

    utc_resp = client.get(
        "/api/v1/director/dashboard",
        params={"start_date": "2026-12-11", "end_date": "2026-12-11", "timezone": "UTC"},
    )
    assert utc_resp.status_code == 200
    assert utc_resp.json()["entity_counts"]["visits_total"] == 0


def test_role_restricted_exports_and_audit_log(client: TestClient) -> None:
    _seed_sample_records(client)

    # Unauthorized roles are denied (403)
    for denied_role in ("public", "viewer", "volunteer", "staff"):
        resp = client.get(
            "/api/v1/director/export",
            params={
                "start_date": "2026-12-10",
                "end_date": "2026-12-11",
                "format": "csv",
                "actor_id": f"user-{denied_role}",
                "actor_role": denied_role,
            },
        )
        assert resp.status_code == 403

    # Director can export JSON and CSV
    json_resp = client.get(
        "/api/v1/director/export",
        params={
            "start_date": "2026-12-10",
            "end_date": "2026-12-11",
            "format": "json",
            "actor_id": "dir-1",
            "actor_role": "director",
        },
    )
    assert json_resp.status_code == 200
    exported = json.loads(json_resp.text)
    assert exported["reconciliation"]["reconciled"] is True
    # Privacy-minimized: no household IDs leaked in export
    assert "hh-101" not in json_resp.text
    assert "hh-102" not in json_resp.text

    csv_resp = client.get(
        "/api/v1/director/export",
        params={
            "start_date": "2026-12-10",
            "end_date": "2026-12-11",
            "format": "csv",
            "actor_id": "admin-1",
            "actor_role": "admin",
        },
    )
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "households_served,2" in csv_resp.text
    assert "hh-101" not in csv_resp.text

    # Audit log records both denied and allowed attempts
    audit_resp = client.get("/api/v1/director/audit")
    assert audit_resp.status_code == 200
    entries = audit_resp.json()
    assert len(entries) == 6
    assert sum(1 for e in entries if e["outcome"] == "denied") == 4
    assert sum(1 for e in entries if e["outcome"] == "allowed") == 2


def test_director_ui_renders_cleanly(client: TestClient) -> None:
    _seed_sample_records(client)
    resp = client.get(
        "/ui/director",
        params={"start_date": "2026-12-10", "end_date": "2026-12-11"},
    )
    assert resp.status_code == 200
    html = resp.text
    assert "PR 1.14" in html
    assert "Reconciled (0 discrepancies)" in html
    assert "Finance &amp; Accounting Boundary" in html
    assert "Households Served" in html
    assert "People Served (Recorded)" in html
