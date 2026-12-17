"""Tests for PR QA-41 — Training, Documentation and Onboarding."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

DOCS_USER_DIR = Path(__file__).resolve().parent.parent / "docs" / "user"

REQUIRED_GUIDES = [
    "ADMINISTRATOR_GUIDE.md",
    "STAFF_GUIDE.md",
    "INTAKE_GUIDE.md",
    "INVENTORY_GUIDE.md",
    "DISTRIBUTION_GUIDE.md",
    "VOLUNTEER_GUIDE.md",
    "TROUBLESHOOTING_GUIDE.md",
    "EMERGENCY_PROCEDURES.md",
]


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_all_required_user_guides_exist_and_non_empty() -> None:
    for filename in REQUIRED_GUIDES:
        guide_path = DOCS_USER_DIR / filename
        assert guide_path.is_file(), f"Missing required guide: {filename}"
        content = guide_path.read_text(encoding="utf-8")
        assert len(content.strip()) > 200, f"Guide too short: {filename}"
        assert "PR QA-41" in content


def test_guides_cover_required_onboarding_and_training_topics() -> None:
    admin_text = (DOCS_USER_DIR / "ADMINISTRATOR_GUIDE.md").read_text(encoding="utf-8")
    assert "Administrator Onboarding" in admin_text
    assert "Role Assignment" in admin_text

    staff_text = (DOCS_USER_DIR / "STAFF_GUIDE.md").read_text(encoding="utf-8")
    assert "Staff Account Onboarding" in staff_text

    intake_text = (DOCS_USER_DIR / "INTAKE_GUIDE.md").read_text(encoding="utf-8")
    assert "Intake Training" in intake_text
    assert "/intake" in intake_text

    inventory_text = (DOCS_USER_DIR / "INVENTORY_GUIDE.md").read_text(encoding="utf-8")
    assert "Inventory Training" in inventory_text
    assert "FEFO" in inventory_text

    distribution_text = (DOCS_USER_DIR / "DISTRIBUTION_GUIDE.md").read_text(encoding="utf-8")
    assert "Distribution Training" in distribution_text
    assert "/distributions" in distribution_text

    volunteer_text = (DOCS_USER_DIR / "VOLUNTEER_GUIDE.md").read_text(encoding="utf-8")
    assert "Volunteer Onboarding" in volunteer_text
    assert "least-privilege" in volunteer_text

    troubleshooting_text = (DOCS_USER_DIR / "TROUBLESHOOTING_GUIDE.md").read_text(encoding="utf-8")
    assert "/health" in troubleshooting_text
    assert "Escalation Path" in troubleshooting_text

    emergency_text = (DOCS_USER_DIR / "EMERGENCY_PROCEDURES.md").read_text(encoding="utf-8")
    assert "Incident Escalation Matrix" in emergency_text
    assert "Paper Fallback" in emergency_text


def test_documentation_matches_actual_mounted_interface() -> None:
    application = create_app()
    mounted_paths = set(application.openapi()["paths"].keys())

    expected_ui_routes = [
        "/",
        "/health",
        "/intake",
        "/ui/intake",
        "/distributions",
        "/ui/distributions",
        "/donations",
        "/training",
        "/ui/training",
        "/onboarding",
        "/ui/onboarding",
        "/monitoring",
        "/ui/monitoring",
        "/disaster-recovery",
        "/ui/disaster-recovery",
    ]
    for route in expected_ui_routes:
        assert route in mounted_paths, f"Documented UI route not mounted: {route}"


def test_onboarding_guides_api(client: TestClient) -> None:
    resp = client.get("/api/v1/onboarding/guides")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["total"] == 8
    assert all(g["exists"] is True for g in payload["guides"])

    detail = client.get("/api/v1/onboarding/guides/administrator")
    assert detail.status_code == 200
    detail_data = detail.json()
    assert detail_data["filename"] == "ADMINISTRATOR_GUIDE.md"
    assert "Administrator Onboarding" in detail_data["content"]

    missing = client.get("/api/v1/onboarding/guides/nonexistent")
    assert missing.status_code == 404


def test_onboarding_checklists_api(client: TestClient) -> None:
    resp = client.get("/api/v1/onboarding/checklists")
    assert resp.status_code == 200
    data = resp.json()
    for role in ("administrator", "staff", "intake", "inventory", "distribution", "volunteer"):
        assert role in data["roles"]
        assert len(data["checklists"][role]) >= 3

    role_resp = client.get("/api/v1/onboarding/checklists/intake")
    assert role_resp.status_code == 200
    assert role_resp.json()["role"] == "intake"

    missing = client.get("/api/v1/onboarding/checklists/unknown-role")
    assert missing.status_code == 404


def test_onboarding_ui_routes(client: TestClient) -> None:
    for path in ("/onboarding", "/ui/onboarding"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "Harborlight" in resp.text
        assert "Administrator Guide" in resp.text
        assert "Emergency Procedures" in resp.text
        assert "Role Onboarding Checklists" in resp.text
