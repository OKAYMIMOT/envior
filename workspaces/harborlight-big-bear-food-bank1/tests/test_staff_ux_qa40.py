"""Tests for PR QA-40 — Big Bear Staff Experience and Accessibility."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.staff_ux_service import (
    build_confirmation,
    get_form_defaults,
    get_simplified_navigation,
    list_staff_workflows,
    run_accessibility_audit,
    translate_error,
)
from app.staff_ux_ui import STAFF_HUB_HTML

client = TestClient(app)


def test_simplified_navigation_is_role_filtered_and_concise() -> None:
    pantry_nav = get_simplified_navigation("pantry_staff")
    volunteer_nav = get_simplified_navigation("volunteer")

    assert 4 <= len(pantry_nav) <= 6
    assert 3 <= len(volunteer_nav) <= 5
    assert pantry_nav[0].id == "staff_hub"
    assert all(item.shortcut_key.startswith("Alt+") for item in pantry_nav)
    assert "inventory" not in {item.id for item in volunteer_nav}


def test_staff_workflows_document_reduced_data_entry() -> None:
    workflows = list_staff_workflows("pantry_staff")
    assert len(workflows) >= 3
    for wf in workflows:
        assert wf.reduces_entry_notes
        assert len(wf.steps) >= 2
        assert any(step.auto_filled_fields for step in wf.steps)


def test_smart_form_defaults_minimize_manual_typing() -> None:
    defaults = get_form_defaults("quick_checkin", staff_name="Elena")
    assert defaults.defaults["site_location"] == "Big Bear Main Pantry"
    assert defaults.defaults["household_size"] == 1
    assert defaults.defaults["recorded_by"] == "Elena"
    assert defaults.required_fields == ["household_name"]


def test_plain_language_error_and_confirmation_messages() -> None:
    err = translate_error("insufficient_stock", field="quantity")
    assert err.severity == "error"
    assert err.technical_details_hidden is True
    assert "Quantity" in err.plain_language_message
    assert "422" not in err.plain_language_message
    assert "Traceback" not in err.plain_language_message

    conf = build_confirmation("household_checkin", "Maria Lopez")
    assert conf.severity == "success"
    assert "Maria Lopez" in conf.plain_language_message
    assert conf.next_step


def test_accessibility_audit_passes_for_staff_hub_html() -> None:
    report = run_accessibility_audit(STAFF_HUB_HTML)
    assert report.overall_passed is True
    assert report.passed_checks == report.total_checks
    assert report.blockers == []


def test_accessibility_audit_flags_missing_requirements() -> None:
    report = run_accessibility_audit("<html><body><p>Bare page</p></body></html>")
    assert report.overall_passed is False
    assert report.passed_checks < report.total_checks
    assert len(report.blockers) > 0


def test_staff_ux_api_endpoints() -> None:
    dash = client.get("/api/v1/staff-ux/dashboard?role=pantry_staff&staff_name=Rosa")
    assert dash.status_code == 200
    body = dash.json()
    assert body["role"] == "pantry_staff"
    assert "Rosa" in body["greeting"]
    assert body["accessibility_ready"] is True
    assert len(body["primary_actions"]) == 3

    nav = client.get("/api/v1/staff-ux/navigation?role=volunteer")
    assert nav.status_code == 200
    assert len(nav.json()) >= 3

    wfs = client.get("/api/v1/staff-ux/workflows?role=intake_worker")
    assert wfs.status_code == 200
    assert any(w["workflow_id"] == "wf-checkin-household" for w in wfs.json())

    defaults = client.get("/api/v1/staff-ux/forms/receive_lot/defaults?staff_name=Sam")
    assert defaults.status_code == 200
    assert defaults.json()["defaults"]["storage_location"] == "Dry Pantry"

    missing_form = client.get("/api/v1/staff-ux/forms/does_not_exist/defaults")
    assert missing_form.status_code == 404

    err = client.post(
        "/api/v1/staff-ux/feedback/error",
        json={"error_code": "missing_consent", "field": "client_consent"},
    )
    assert err.status_code == 200
    assert err.json()["severity"] == "error"

    confirm = client.post(
        "/api/v1/staff-ux/feedback/confirm",
        json={"action": "pack_box", "subject": "Household HH-202"},
    )
    assert confirm.status_code == 200
    assert confirm.json()["severity"] == "success"

    audit = client.get("/api/v1/staff-ux/accessibility/audit")
    assert audit.status_code == 200
    assert audit.json()["overall_passed"] is True


def test_usability_blocker_lifecycle_api() -> None:
    initial = client.get("/api/v1/staff-ux/blockers")
    assert initial.status_code == 200
    assert len(initial.json()) >= 3

    created = client.post(
        "/api/v1/staff-ux/blockers",
        json={
            "area": "intake_form",
            "description": "Font size on tablet helper text was slightly small.",
            "severity": "low",
        },
    )
    assert created.status_code == 201
    blocker_id = created.json()["blocker_id"]
    assert created.json()["status"] == "open"

    resolved = client.post(
        f"/api/v1/staff-ux/blockers/{blocker_id}/resolve",
        json={"resolution": "Increased helper text font size and contrast on tablets."},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"


def test_staff_hub_ui_routes_render_accessible_html() -> None:
    for path in ("/staff", "/ui/staff"):
        resp = client.get(path)
        assert resp.status_code == 200
        html = resp.text
        assert 'lang="en"' in html
        assert 'href="#main-content"' in html
        assert 'aria-label="Primary staff navigation"' in html
        assert 'role="status"' in html
        assert 'role="alert"' in html
        assert "aria-busy" in html
        assert ":focus-visible" in html
