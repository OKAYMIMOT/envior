"""Unit, integration, API, and UI tests for PR QA-43 — Complete Big Bear Pantry-Day Simulation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.simulation_models import SimulationRunRequest, SimulationStepStatus
from app.simulation_service import pantry_simulation_service

client = TestClient(app)


def test_pantry_day_simulation_executes_all_28_steps_and_assertions() -> None:
    pantry_simulation_service.reset()
    report = pantry_simulation_service.run_pantry_day_simulation()

    assert report.overall_status == SimulationStepStatus.PASSED
    assert report.total_steps == 28
    assert report.passed_steps == 28
    assert report.failed_steps == 0
    assert report.all_assertions_passed is True
    assert report.audit_trail_count >= 28
    assert report.backup_verified is True
    assert report.recovery_verified is True

    # Verify step numbering is contiguous 1..28
    assert [s.step_number for s in report.steps] == list(range(1, 29))

    # Verify key domain assertions exist and passed
    assertion_ids = {a.assertion_id for a in report.assertions}
    assert {
        "ASSERT-INV-01",
        "ASSERT-INV-02",
        "ASSERT-INV-03",
        "ASSERT-DB-01",
        "ASSERT-AUD-01",
        "ASSERT-DR-01",
    }.issubset(assertion_ids)
    assert all(a.passed for a in report.assertions)

    # Verify operational report metrics
    assert report.metrics["households_served"] == 3
    assert report.metrics["packages_completed"] == 3
    assert report.metrics["donations_usd"] == 500.0
    assert report.metrics["pii_redacted"] is True


def test_pantry_day_simulation_api_endpoints() -> None:
    pantry_simulation_service.reset()

    # Before any run, /latest returns 404
    resp_404 = client.get("/api/v1/simulation/pantry-day/latest")
    assert resp_404.status_code == 404

    # Trigger a simulation run via POST
    resp_run = client.post(
        "/api/v1/simulation/pantry-day/run",
        json=SimulationRunRequest(pantry_name="Big Bear API Test Pantry").model_dump(),
    )
    assert resp_run.status_code == 200
    data = resp_run.json()
    assert data["overall_status"] == "passed"
    assert data["passed_steps"] == 28
    assert data["all_assertions_passed"] is True
    run_id = data["run_id"]

    # Retrieve via /runs
    resp_list = client.get("/api/v1/simulation/pantry-day/runs")
    assert resp_list.status_code == 200
    runs = resp_list.json()
    assert len(runs) == 1
    assert runs[0]["run_id"] == run_id

    # Retrieve via /runs/{run_id}
    resp_get = client.get(f"/api/v1/simulation/pantry-day/runs/{run_id}")
    assert resp_get.status_code == 200
    assert resp_get.json()["pantry_name"] == "Big Bear API Test Pantry"

    # Retrieve via /latest
    resp_latest = client.get("/api/v1/simulation/pantry-day/latest")
    assert resp_latest.status_code == 200
    assert resp_latest.json()["run_id"] == run_id


def test_pantry_day_simulation_ui_renders() -> None:
    resp = client.get("/simulation")
    assert resp.status_code == 200
    assert "Big Bear Pantry-Day Simulation (PR QA-43)" in resp.text
    assert "ASSERT-INV-01" in resp.text
    assert "Verify backup and recovery" in resp.text


def test_simulation_report_document_exists() -> None:
    report_path = Path("docs/production/BIG_BEAR_PANTRY_SIMULATION_REPORT.md")
    assert report_path.exists()
    content = report_path.read_text(encoding="utf-8")
    assert "PR QA-43" in content
    assert "ASSERT-INV-01" in content
    assert "ASSERT-DR-01" in content
