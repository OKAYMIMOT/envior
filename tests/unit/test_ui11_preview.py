"""Unit and API tests for UI-11 — Preview."""

from __future__ import annotations

import pytest
from app.ux_preview_routes import reset_preview_engine
from app.ux_preview_routes import router as ux_preview_router
from fastapi import FastAPI
from fastapi.testclient import TestClient

REQUIRED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


@pytest.fixture(autouse=True)
def _clean_engine() -> None:
    reset_preview_engine()


_app = FastAPI()
_app.include_router(ux_preview_router)
client = TestClient(_app)


def test_l3_capabilities_reused_endpoint() -> None:
    resp = client.get("/api/v1/ux/preview/capabilities/l3")
    assert resp.status_code == 200
    body = resp.json()
    assert REQUIRED_L3_CAPABILITIES.issubset(set(body.keys()))
    for cap_id in REQUIRED_L3_CAPABILITIES:
        assert body[cap_id]["maturity"] == "L3"


def test_default_preview_is_safe_unavailable_and_synthetic() -> None:
    resp = client.get("/api/v1/ux/preview/projects/proj-alpha?mode=guided&project_name=Alpha")
    assert resp.status_code == 200
    data = resp.json()

    assert data["project_id"] == "proj-alpha"
    assert data["project_name"] == "Alpha"
    assert data["experience_mode"] == "guided"
    assert data["connection_status"] == "unavailable"
    assert data["is_live_iframe_eligible"] is False
    assert data["data_mode"] == "synthetic"
    assert data["sensitive_data_guard_active"] is True
    assert data["synthetic_records_enforced"] is True
    assert data["runtime_health"] == "not_running"
    assert "unavailable" in data["warning_banner"].lower()

    # Unsupported actions must be explicitly marked unsupported with a reason
    actions = {a["action"]: a for a in data["supported_actions"]}
    assert actions["refresh"]["supported"] is False
    assert actions["refresh"]["reason"]
    assert actions["restart"]["supported"] is False
    assert actions["restart"]["reason"]


def test_configure_live_preview_and_execute_actions() -> None:
    cfg = {
        "project_name": "Atlas App",
        "environment_kind": "ephemeral_ecs",
        "environment_label": "ECS Ephemeral Preview",
        "preview_url": "https://preview-atlas.enviorlab.app",
        "connection_status": "connected",
        "data_mode": "synthetic",
        "build_id": "bld-42",
        "version": "1.2.3",
        "commit_sha": "abc1234",
        "runtime_health": "healthy",
        "supports_refresh": True,
        "supports_restart": True,
    }
    resp = client.put("/api/v1/ux/preview/projects/proj-atlas", json=cfg)
    assert resp.status_code == 200
    data = resp.json()

    assert data["connection_status"] == "connected"
    assert data["is_live_iframe_eligible"] is True
    assert data["warning_banner"] is None
    assert data["build_info"]["build_id"] == "bld-42"
    assert data["build_info"]["version"] == "1.2.3"
    assert data["build_info"]["last_successful_build_id"] == "bld-42"
    assert data["build_info"]["last_successful_at"] is not None

    # Refresh action works
    ref = client.post(
        "/api/v1/ux/preview/projects/proj-atlas/actions",
        json={"action": "refresh", "actor": "miles"},
    )
    assert ref.status_code == 200
    assert ref.json()["refresh_count"] == 1
    assert ref.json()["last_refreshed_at"] is not None

    # Record runtime error -> degrades health truthfully
    err = client.post(
        "/api/v1/ux/preview/projects/proj-atlas/errors",
        json={
            "severity": "error",
            "source": "api-gateway",
            "message": "Upstream timeout on /v1/items",
            "http_status": 504,
        },
    )
    assert err.status_code == 201
    after_err = client.get("/api/v1/ux/preview/projects/proj-atlas").json()
    assert after_err["runtime_health"] == "degraded"
    assert after_err["connection_status"] == "degraded"
    assert len(after_err["runtime_errors"]) == 1
    assert "degraded" in after_err["warning_banner"].lower()

    # Restart recovers transient errors
    rst = client.post(
        "/api/v1/ux/preview/projects/proj-atlas/actions",
        json={"action": "restart", "actor": "miles"},
    )
    assert rst.status_code == 200
    rst_data = rst.json()
    assert rst_data["restart_count"] == 1
    assert rst_data["runtime_health"] == "healthy"
    assert rst_data["connection_status"] == "connected"
    assert rst_data["runtime_errors"] == []


def test_simulated_preview_shows_clear_warning_and_blocks_live_iframe() -> None:
    resp = client.put(
        "/api/v1/ux/preview/projects/proj-sim",
        json={
            "environment_kind": "simulated",
            "preview_url": "https://sim.example.local",
            "simulated": True,
            "supports_refresh": True,
            "supports_restart": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["simulated"] is True
    assert data["connection_status"] == "simulated"
    assert data["is_live_iframe_eligible"] is False
    assert "simulated" in data["warning_banner"].lower()

    # Restart is not supported on simulated dry-run previews -> HTTP 409
    rst = client.post(
        "/api/v1/ux/preview/projects/proj-sim/actions",
        json={"action": "restart", "actor": "miles"},
    )
    assert rst.status_code == 409
    assert "simulated" in rst.json()["detail"].lower()


def test_server_enforced_sensitive_data_guard() -> None:
    # Switching to production without authorization is blocked (403)
    denied = client.patch(
        "/api/v1/ux/preview/projects/proj-sec/data-mode",
        json={
            "data_mode": "production",
            "authorized_for_real_data": False,
            "actor": "miles",
        },
    )
    assert denied.status_code == 403
    assert "blocked" in denied.json()["detail"].lower()

    # Missing ticket is also blocked (403)
    no_ticket = client.patch(
        "/api/v1/ux/preview/projects/proj-sec/data-mode",
        json={
            "data_mode": "staging",
            "authorized_for_real_data": True,
            "actor": "miles",
        },
    )
    assert no_ticket.status_code == 403

    # Explicit server-side authorization with actor + ticket succeeds
    allowed = client.patch(
        "/api/v1/ux/preview/projects/proj-sec/data-mode",
        json={
            "data_mode": "staging",
            "authorized_for_real_data": True,
            "actor": "security-admin",
            "authorization_ticket": "SEC-2026-991",
        },
    )
    assert allowed.status_code == 200
    body = allowed.json()
    assert body["data_mode"] == "staging"
    assert body["synthetic_records_enforced"] is False
    assert body["data_mode_authorized_by"] == "security-admin"
    assert body["data_mode_authorization_ticket"] == "SEC-2026-991"


def test_rejects_unsafe_url_and_secret_leak_in_auth_context() -> None:
    bad_url = client.put(
        "/api/v1/ux/preview/projects/proj-bad",
        json={"preview_url": "javascript:alert(1)"},
    )
    assert bad_url.status_code == 400

    bad_auth = client.put(
        "/api/v1/ux/preview/projects/proj-bad",
        json={
            "preview_url": "https://preview.enviorlab.app",
            "auth_context": {
                "actor_label": "Bearer eyJhbGciOiJIUzI1NiJ9.secret",
                "role": "admin",
                "auth_scheme": "oauth",
            },
        },
    )
    assert bad_auth.status_code == 400
    assert "prohibited" in bad_auth.json()["detail"].lower()


def test_viewport_controls_and_mode_consistency() -> None:
    # Switch to mobile preset
    vp = client.patch(
        "/api/v1/ux/preview/projects/proj-vp/viewport",
        json={"preset": "mobile"},
    )
    assert vp.status_code == 200
    assert vp.json()["width_px"] == 390
    assert vp.json()["height_px"] == 844
    assert vp.json()["orientation"] == "portrait"

    # Flip tablet to landscape
    vp2 = client.patch(
        "/api/v1/ux/preview/projects/proj-vp/viewport",
        json={"preset": "tablet", "orientation": "landscape"},
    )
    assert vp2.status_code == 200
    assert vp2.json()["width_px"] == 1024
    assert vp2.json()["height_px"] == 768

    # Custom preset without dimensions fails with 400
    vp_bad = client.patch(
        "/api/v1/ux/preview/projects/proj-vp/viewport",
        json={"preset": "custom"},
    )
    assert vp_bad.status_code == 400

    # Guided / Builder / Expert modes read the same underlying viewport state
    guided = client.get("/api/v1/ux/preview/projects/proj-vp?mode=guided").json()
    expert = client.get("/api/v1/ux/preview/projects/proj-vp?mode=expert").json()
    assert guided["viewport"]["width_px"] == 1024
    assert expert["viewport"]["width_px"] == 1024
    assert guided["experience_mode"] == "guided"
    assert expert["experience_mode"] == "expert"


def test_ui_html_render_truthfulness_for_unavailable_and_live() -> None:
    # Default unavailable -> warning banner, no iframe
    html_unavail = client.get("/api/v1/ux/preview/projects/proj-ui/ui")
    assert html_unavail.status_code == 200
    assert "Live Application Surface Not Active" in html_unavail.text
    assert "<iframe" not in html_unavail.text
    assert "data-testid=\"preview-warning\"" in html_unavail.text

    # Configure live preview -> sandboxed iframe rendered
    client.put(
        "/api/v1/ux/preview/projects/proj-ui",
        json={
            "project_name": "Live Demo",
            "environment_kind": "local_sandbox",
            "preview_url": "http://127.0.0.1:4173",
            "connection_status": "connected",
            "build_id": "bld-live-9",
            "version": "2.0.0",
        },
    )
    html_live = client.get("/api/v1/ux/preview/projects/proj-ui/ui?mode=builder")
    assert html_live.status_code == 200
    assert "<iframe" in html_live.text
    assert "http://127.0.0.1:4173" in html_live.text
    assert "bld-live-9" in html_live.text
    assert "Desktop 1440x900" in html_live.text
