"""Compliance unit and API tests for PR QA-29 — USDA, TEFAP and Compliance Support."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.compliance_service import compliance_service
from app.main import app


@pytest.fixture(autouse=True)
def reset_compliance_state() -> None:
    compliance_service.reset()


client = TestClient(app)


def test_programs_and_not_applicable_enforcement() -> None:
    res = client.get("/api/v1/compliance/programs")
    assert res.status_code == 200
    programs = {p["program_code"]: p for p in res.json()}
    assert programs["csfp"]["applicability"] == "not_applicable"
    assert programs["private_donation"]["applicability"] == "applicable"

    # Recording against a not_applicable program (csfp) must be rejected
    blocked = client.post(
        "/api/v1/compliance/distributions",
        json={
            "distribution_date": "2026-12-10",
            "program_code": "csfp",
            "site_name": "Big Bear Main Pantry",
            "household_code": "HH-001",
            "household_size": 2,
            "pounds_distributed": 15.0,
        },
    )
    assert blocked.status_code == 400
    assert "not_applicable" in blocked.json()["detail"]

    # Confirm TEFAP applicability via PUT
    updated = client.put(
        "/api/v1/compliance/programs/tefap",
        json={
            "applicability": "applicable",
            "rationale": "Confirmed CAPSBC TEFAP sub-recipient site agreement.",
            "agreement_reference": "CAPSBC-TEFAP-2026-BB",
            "retention_years": 3,
            "updated_by": "director",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["applicability"] == "applicable"
    assert updated.json()["agreement_reference"] == "CAPSBC-TEFAP-2026-BB"


def test_tefap_household_documentation_rejects_proof_of_income() -> None:
    bad = client.post(
        "/api/v1/compliance/household-docs",
        json={
            "household_code": "HH-101",
            "program_code": "tefap",
            "self_attestation_signed": True,
            "residency_confirmed": True,
            "proof_of_income_required": True,
        },
    )
    assert bad.status_code == 400
    assert "self-attestation" in bad.json()["detail"]

    good = client.post(
        "/api/v1/compliance/household-docs",
        json={
            "household_code": "HH-101",
            "program_code": "tefap",
            "self_attestation_signed": True,
            "residency_confirmed": True,
            "proof_of_income_required": False,
        },
    )
    assert good.status_code == 201
    assert good.json()["proof_of_income_required"] is False


def test_notices_civil_rights_training_and_inventory_tagging() -> None:
    # Verify required "And Justice For All" notice
    v_res = client.post(
        "/api/v1/compliance/notices/NOTICE-AJFA-EN-ES/verify",
        json={"posted_location": "Main Intake Desk", "verified_by": "site_lead"},
    )
    assert v_res.status_code == 200
    assert v_res.json()["verified_posted"] is True
    assert v_res.json()["posted_location"] == "Main Intake Desk"

    # Record civil rights training
    t_res = client.post(
        "/api/v1/compliance/training",
        json={
            "staff_name": "Jordan Rivera",
            "role": "Intake Coordinator",
            "program_code": "tefap",
            "completed_date": "2026-01-15",
            "expires_date": "2027-01-15",
            "trainer_or_source": "CAPSBC Annual Civil Rights Module",
            "certificate_ref": "CRT-2026-01",
        },
    )
    assert t_res.status_code == 201

    active = client.get("/api/v1/compliance/training", params={"active_on": "2026-12-17"})
    assert active.status_code == 200
    assert len(active.json()) == 1

    # Tag USDA/TEFAP inventory lot
    tag_res = client.post(
        "/api/v1/compliance/inventory-tags",
        json={
            "lot_id": "LOT-TEFAP-01",
            "sku": "USDA-BEANS-1LB",
            "item_name": "USDA Pinto Beans 1lb",
            "program_code": "tefap",
            "usda_material_code": "100382",
            "commodity_lot_ref": "CAPSBC-2026-Q4",
            "pounds": 120.5,
            "storage_location": "Dry Rack A - TEFAP Section",
        },
    )
    assert tag_res.status_code == 201
    assert tag_res.json()["usda_material_code"] == "100382"


def test_monthly_report_and_audit_exports() -> None:
    # Record two TEFAP distributions in 2026-12
    for payload in [
        {
            "distribution_date": "2026-12-03",
            "program_code": "tefap",
            "site_name": "Big Bear Main Pantry",
            "household_code": "HH-010",
            "household_size": 4,
            "is_new_household": True,
            "pounds_distributed": 32.5,
        },
        {
            "distribution_date": "2026-12-10",
            "program_code": "tefap",
            "site_name": "Big Bear Main Pantry",
            "household_code": "HH-011",
            "household_size": 2,
            "is_new_household": False,
            "pounds_distributed": 18.0,
        },
    ]:
        r = client.post("/api/v1/compliance/distributions", json=payload)
        assert r.status_code == 201

    report = client.get(
        "/api/v1/compliance/reports/monthly",
        params={"program_code": "tefap", "period": "2026-12"},
    )
    assert report.status_code == 200
    data = report.json()
    assert data["total_distributions"] == 2
    assert data["unique_households"] == 2
    assert data["new_households"] == 1
    assert data["returning_households"] == 1
    assert data["total_individuals_served"] == 6
    assert data["total_pounds_distributed"] == 50.5
    assert "does not by itself constitute legal" in data["disclaimer"]

    # JSON audit export
    json_exp = client.get(
        "/api/v1/compliance/audit-export",
        params={"program_code": "tefap", "period": "2026-12", "format": "json"},
    )
    assert json_exp.status_code == 200
    body = json_exp.json()
    assert len(body["distributions"]) == 2
    assert "disclaimer" in body

    # CSV audit export
    csv_exp = client.get(
        "/api/v1/compliance/audit-export",
        params={"program_code": "tefap", "period": "2026-12", "format": "csv"},
    )
    assert csv_exp.status_code == 200
    assert "text/csv" in csv_exp.headers["content-type"]
    assert "HH-010" in csv_exp.text
    assert "HH-011" in csv_exp.text


def test_requirements_retention_ui_and_doc_exist() -> None:
    reqs = client.get("/api/v1/compliance/requirements")
    assert reqs.status_code == 200
    assert len(reqs.json()) >= 6

    ret = client.get("/api/v1/compliance/retention")
    assert ret.status_code == 200
    assert "3 federal fiscal years" in ret.json()["standard_rule"]

    ui = client.get("/compliance")
    assert ui.status_code == 200
    assert "PR QA-29" in ui.text
    assert "Export Audit JSON" in ui.text

    doc_path = (
        Path(__file__).resolve().parent.parent
        / "docs"
        / "production"
        / "BIG_BEAR_COMPLIANCE_IMPLEMENTATION.md"
    )
    assert doc_path.exists()
