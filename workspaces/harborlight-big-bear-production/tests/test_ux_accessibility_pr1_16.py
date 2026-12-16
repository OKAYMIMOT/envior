"""Tests for PR 1.16 — 8.1 UX and accessibility."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from app.ux_accessibility import (
    PANTRY_NAV_ITEMS,
    SUPPORTED_UI_STATES,
    audit_html_document,
    contrast_ratio,
    evaluate_design_tokens_contrast,
)


def test_wcag_contrast_ratios_pass_aa() -> None:
    assert contrast_ratio("#000000", "#ffffff") == 21.0
    assert contrast_ratio("#ffffff", "#ffffff") == 1.0

    checks = evaluate_design_tokens_contrast()
    assert len(checks) >= 6
    for check in checks:
        assert check.passes_aa, (
            f"Token pair '{check.pair}' failed WCAG AA: "
            f"{check.ratio}:1 < {check.min_required}:1"
        )


def test_html_auditor_flags_dead_controls_and_a11y_violations() -> None:
    bad_html = """<!DOCTYPE html>
    <html>
    <head><title></title></head>
    <body>
      <a href="#">Dead Link</a>
      <form>
        <input name="household_name" type="text" />
        <button type="submit"></button>
      </form>
      <p>TODO: finish this screen</p>
    </body>
    </html>"""

    result = audit_html_document(bad_html, require_strict=True)
    assert result.passed is False
    assert result.score < 50
    joined = "\n".join(result.errors)
    assert "Missing lang attribute" in joined
    assert "Missing or empty <title>" in joined
    assert "Missing primary <h1>" in joined
    assert "Dead control detected" in joined
    assert "Inaccessible form control" in joined
    assert "button(s) missing accessible text" in joined
    assert "Placeholder text detected" in joined
    assert "Missing responsive <meta name='viewport'" in joined
    assert "Missing semantic <main>" in joined
    assert "Missing visible keyboard focus indicator" in joined


def test_ux_api_endpoints_return_navigation_contrast_and_states() -> None:
    client = TestClient(create_app())

    nav_resp = client.get("/api/v1/ux/navigation")
    assert nav_resp.status_code == 200
    nav_data = nav_resp.json()
    assert len(nav_data["nav_items"]) == len(PANTRY_NAV_ITEMS)
    assert any(item["path"] == "/ui/ux-accessibility" for item in nav_data["nav_items"])
    assert len(nav_data["terminology"]) >= 5
    assert [vp["device_class"] for vp in nav_data["viewports"]] == [
        "mobile",
        "tablet",
        "desktop",
    ]

    contrast_resp = client.get("/api/v1/ux/contrast")
    assert contrast_resp.status_code == 200
    contrast_data = contrast_resp.json()
    assert contrast_data["wcag_level"] == "AA"
    assert contrast_data["all_passed"] is True

    states_resp = client.get("/api/v1/ux/states")
    assert states_resp.status_code == 200
    states_data = states_resp.json()
    assert states_data["preserves_form_state_on_recoverable_error"] is True
    returned_states = {s["state"] for s in states_data["states"]}
    expected_states = {s.state for s in SUPPORTED_UI_STATES}
    assert returned_states == expected_states
    assert {
        "loading",
        "empty",
        "validation_error",
        "success",
        "permission_denied",
        "failure",
    }.issubset(returned_states)


def test_ux_audit_html_endpoint() -> None:
    client = TestClient(create_app())
    good_html = """<!DOCTYPE html>
    <html lang="en">
    <head>
      <meta name="viewport" content="width=device-width, initial-scale=1" />
      <title>Accessible Pantry View</title>
      <style>button:focus-visible { outline: 3px solid #0b57d0; }</style>
    </head>
    <body>
      <a class="skip-link" href="#main-content">Skip to main content</a>
      <main id="main-content">
        <h1>Pantry Check-In</h1>
        <form>
          <label for="hh">Household Name</label>
          <input id="hh" name="hh" type="text" />
          <button type="submit">Check In</button>
        </form>
      </main>
    </body>
    </html>"""

    resp = client.post(
        "/api/v1/ux/audit-html",
        json={"html": good_html, "require_strict": True},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["passed"] is True
    assert data["errors"] == []
    assert data["score"] == 100
    assert data["stats"]["skip_link_found"] is True
    assert data["stats"]["has_focus_style"] is True


def test_ux_accessibility_ui_passes_strict_audit() -> None:
    client = TestClient(create_app())
    resp = client.get("/ui/ux-accessibility")
    assert resp.status_code == 200
    html = resp.text

    audit = audit_html_document(html, require_strict=True)
    assert audit.passed is True, f"Strict audit failed: {audit.errors}"
    assert audit.errors == []
    assert audit.stats["html_lang"] == "en"
    assert audit.stats["has_viewport_meta"] is True
    assert audit.stats["skip_link_found"] is True
    assert audit.stats["has_focus_style"] is True
    assert audit.stats["live_region_count"] >= 2
    assert "nav" in audit.stats["landmarks"]
    assert "main" in audit.stats["landmarks"]
    assert "@media (max-width: 640px)" in html


def test_mounted_core_ui_routes_have_no_dead_controls() -> None:
    client = TestClient(create_app())
    core_routes = [
        "/",
        "/ui",
        "/ui/inventory",
        "/ui/food-safety",
        "/ui/distribution",
        "/ui/volunteers",
        "/ui/referrals",
        "/ui/ux-accessibility",
    ]
    for route in core_routes:
        resp = client.get(route)
        assert resp.status_code == 200, f"Route {route} returned {resp.status_code}"
        audit = audit_html_document(resp.text, require_strict=False)
        assert audit.passed is True, f"Route {route} failed baseline UX audit: {audit.errors}"
