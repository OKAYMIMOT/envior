"""Unit and API tests for PR QA-27 — Food Safety Management."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_food_safety.db"
    monkeypatch.setenv("FOOD_SAFETY_DB_PATH", str(db_file))
    app = create_app()
    return TestClient(app)


def test_health_and_ui_routes(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    for path in ("/", "/ui"):
        res = client.get(path)
        assert res.status_code == 200
        assert "Food Safety Management" in res.text


def test_equipment_refrigerator_and_freezer_and_threshold_validation(client: TestClient) -> None:
    fridge = client.post(
        "/api/v1/food-safety/equipment",
        json={
            "name": "Walk-in Cooler #1",
            "equipment_type": "refrigerator",
            "location": "North Storage",
            "min_temp_f": 33.0,
            "max_temp_f": 40.0,
            "inspection_interval_hours": 4,
            "procedure_ref": "SOP-COLD-01",
            "created_by": "qa-manager",
        },
    )
    assert fridge.status_code == 201
    assert fridge.json()["equipment_type"] == "refrigerator"

    freezer = client.post(
        "/api/v1/food-safety/equipment",
        json={
            "name": "Deep Freezer #2",
            "equipment_type": "freezer",
            "location": "North Storage",
            "min_temp_f": -10.0,
            "max_temp_f": 0.0,
            "inspection_interval_hours": 6,
            "procedure_ref": "SOP-FREEZE-01",
            "created_by": "qa-manager",
        },
    )
    assert freezer.status_code == 201
    assert freezer.json()["equipment_type"] == "freezer"

    # Invalid thresholds (min >= max) rejected
    bad = client.post(
        "/api/v1/food-safety/equipment",
        json={
            "name": "Broken Config",
            "equipment_type": "refrigerator",
            "location": "Dock",
            "min_temp_f": 42.0,
            "max_temp_f": 40.0,
            "created_by": "qa-manager",
        },
    )
    assert bad.status_code == 422

    freezers_only = client.get("/api/v1/food-safety/equipment?equipment_type=freezer")
    assert freezers_only.status_code == 200
    assert len(freezers_only.json()) == 1
    assert freezers_only.json()[0]["name"] == "Deep Freezer #2"


def test_temperature_readings_out_of_range_alert_and_corrective_action(client: TestClient) -> None:
    eq = client.post(
        "/api/v1/food-safety/equipment",
        json={
            "name": "Produce Cooler",
            "equipment_type": "refrigerator",
            "location": "Main Pantry",
            "min_temp_f": 34.0,
            "max_temp_f": 40.0,
            "created_by": "qa-lead",
        },
    ).json()

    # In-range reading -> no alert
    ok_reading = client.post(
        "/api/v1/food-safety/temperatures",
        json={
            "equipment_id": eq["id"],
            "temperature_f": 37.2,
            "recorded_by": "staff-alice",
            "notes": "Morning check",
        },
    )
    assert ok_reading.status_code == 201
    assert ok_reading.json()["out_of_range"] is False
    assert ok_reading.json()["alert_id"] is None

    # Out-of-range reading -> generates critical alert
    bad_reading = client.post(
        "/api/v1/food-safety/temperatures",
        json={
            "equipment_id": eq["id"],
            "temperature_f": 46.5,
            "recorded_by": "staff-bob",
            "notes": "Door left ajar",
        },
    )
    assert bad_reading.status_code == 201
    bad_data = bad_reading.json()
    assert bad_data["out_of_range"] is True
    assert bad_data["alert_id"] is not None

    # Verify alert exists and can be acknowledged
    alerts = client.get("/api/v1/food-safety/alerts?unacknowledged_only=true").json()
    assert any(a["id"] == bad_data["alert_id"] and a["severity"] == "critical" for a in alerts)

    ack = client.post(
        f"/api/v1/food-safety/alerts/{bad_data['alert_id']}/acknowledge",
        json={"acknowledged_by": "qa-lead"},
    )
    assert ack.status_code == 200
    assert ack.json()["acknowledged"] is True

    # Record corrective action
    ca = client.post(
        "/api/v1/food-safety/corrective-actions",
        json={
            "reference_type": "temperature_reading",
            "reference_id": bad_data["id"],
            "action_taken": "Closed door, moved dairy to Cooler #2, verified temp returned to 38F.",
            "performed_by": "qa-lead",
            "resolved": True,
        },
    )
    assert ca.status_code == 201
    ca_list = client.get(f"/api/v1/food-safety/corrective-actions?reference_id={bad_data['id']}").json()
    assert len(ca_list) == 1
    assert ca_list[0]["resolved"] is True


def test_inspections_cleaning_checklists_and_incidents(client: TestClient) -> None:
    # Receiving inspection (fail) generates alert & blocks lot
    recv_fail = client.post(
        "/api/v1/food-safety/inspections",
        json={
            "inspection_type": "receiving",
            "inspector": "staff-carl",
            "outcome": "fail",
            "lot_id": "LOT-DAIRY-99",
            "location": "Receiving Dock",
            "temperature_f": 49.0,
            "notes": "Arrived above safe threshold",
        },
    )
    assert recv_fail.status_code == 201
    assert recv_fail.json()["alert_id"] is not None

    # Storage inspection (pass)
    stor_pass = client.post(
        "/api/v1/food-safety/inspections",
        json={
            "inspection_type": "storage",
            "inspector": "staff-carl",
            "outcome": "pass",
            "location": "Dry Goods Aisle",
        },
    )
    assert stor_pass.status_code == 201
    assert stor_pass.json()["alert_id"] is None

    # Cleaning checklist
    cln = client.post(
        "/api/v1/food-safety/cleaning-checklists",
        json={
            "area": "Prep Table & Scale",
            "completed_by": "volunteer-dana",
            "checklist_items": {
                "sanitized_surfaces": True,
                "swept_floor": True,
                "trash_emptied": True,
            },
        },
    )
    assert cln.status_code == 201
    assert cln.json()["all_passed"] is True

    # Food safety incident
    inc = client.post(
        "/api/v1/food-safety/incidents",
        json={
            "title": "Power flicker in Freezer #2",
            "severity": "high",
            "description": "15-minute outage; backup generator engaged.",
            "reported_by": "ops-lead",
            "affected_lot_ids": ["LOT-MEAT-10"],
        },
    )
    assert inc.status_code == 201
    assert inc.json()["alert_id"] is not None


def test_quarantine_recall_distribution_eligibility_and_audit_history(client: TestClient) -> None:
    lot_id = "LOT-PRODUCE-2026"

    # Initially eligible
    elig = client.get(f"/api/v1/food-safety/lots/{lot_id}/distribution-eligibility").json()
    assert elig["eligible"] is True
    assert elig["reasons"] == []

    # Quarantine blocks distribution
    qar = client.post(
        "/api/v1/food-safety/quarantines",
        json={
            "lot_id": lot_id,
            "reason": "Suspected bruising and temperature excursion",
            "initiated_by": "qa-lead",
        },
    ).json()

    blocked = client.get(f"/api/v1/food-safety/lots/{lot_id}/distribution-eligibility").json()
    assert blocked["eligible"] is False
    assert any("quarantine" in r.lower() for r in blocked["reasons"])

    # Release quarantine restores eligibility
    rel = client.post(
        f"/api/v1/food-safety/quarantines/{qar['id']}/release",
        json={"released_by": "qa-lead", "resolution_notes": "Re-inspected and cleared."},
    )
    assert rel.status_code == 200
    assert rel.json()["active"] is False

    re_elig = client.get(f"/api/v1/food-safety/lots/{lot_id}/distribution-eligibility").json()
    assert re_elig["eligible"] is True

    # Recall permanently blocks distribution
    rcl = client.post(
        "/api/v1/food-safety/recalls",
        json={
            "lot_id": lot_id,
            "recall_notice_ref": "FDA-2026-441",
            "reason": "Supplier listeria recall",
            "initiated_by": "qa-director",
        },
    )
    assert rcl.status_code == 201

    recalled_elig = client.get(f"/api/v1/food-safety/lots/{lot_id}/distribution-eligibility").json()
    assert recalled_elig["eligible"] is False
    assert any("FDA-2026-441" in r for r in recalled_elig["reasons"])

    # Audit history preserves all actions
    audit = client.get("/api/v1/food-safety/audit").json()
    actions = {entry["action"] for entry in audit}
    assert "quarantine.created" in actions
    assert "quarantine.released" in actions
    assert "recall.created" in actions
