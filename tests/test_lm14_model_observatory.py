"""Tests for LM-14 — Model Observatory UI & Control Plane Snapshot API."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_PLANE_DIR = str(REPO_ROOT / "apps" / "control-plane")
if CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, CONTROL_PLANE_DIR)

REQUIRED_PANELS = {
    "model_registry",
    "specialist_profiles",
    "benchmarks",
    "active_sessions",
    "hardware_monitor",
    "routing_inspector",
    "agent_assignments",
    "execution_history",
    "learning_experiments",
    "runtime_health",
}

VALID_PANEL_STATUSES = {
    "qualified",
    "healthy",
    "empty",
    "degraded",
    "error",
    "experimental",
}


def _client() -> TestClient:
    from app.model_observatory_routes import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_model_observatory_snapshot_returns_all_ten_panels() -> None:
    client = _client()
    response = client.get("/api/v1/model-observatory/snapshot")
    assert response.status_code == 200
    payload = response.json()

    assert payload["panel_count"] == 10
    assert payload["overall_status"] in {"healthy", "degraded", "empty"}
    assert isinstance(payload["fetched_at"], str) and payload["fetched_at"]

    panels = payload["panels"]
    assert set(panels.keys()) == REQUIRED_PANELS
    for name, panel in panels.items():
        assert panel["status"] in VALID_PANEL_STATUSES, f"Invalid status for {name}: {panel}"
        assert "error" in panel


def test_model_observatory_unload_idle_endpoint() -> None:
    client = _client()
    response = client.post("/api/v1/model-observatory/sessions/unload-idle")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert "result" in payload
    assert "executed_at" in payload


def test_model_observatory_control_plane_and_dashboard_live_wiring() -> None:
    main_path = REPO_ROOT / "apps" / "control-plane" / "app" / "main.py"
    view_path = REPO_ROOT / "apps" / "dashboard" / "src" / "components" / "ModelObservatoryView.tsx"
    app_path = REPO_ROOT / "apps" / "dashboard" / "src" / "App.tsx"
    client_path = REPO_ROOT / "apps" / "dashboard" / "src" / "api" / "client.ts"
    design_path = REPO_ROOT / "DESIGN.md"

    main_src = main_path.read_text(encoding="utf-8")
    assert "model_observatory_router" in main_src
    assert "app.include_router(model_observatory_router)" in main_src

    assert view_path.exists()
    view_src = view_path.read_text(encoding="utf-8")
    assert "ModelObservatoryView" in view_src
    assert "fetchModelObservatorySnapshot" in view_src
    assert "unloadIdleLocalModels" in view_src

    app_src = app_path.read_text(encoding="utf-8")
    assert "ModelObservatoryView" in app_src
    assert '"model-observatory"' in app_src

    client_src = client_path.read_text(encoding="utf-8")
    assert "/api/v1/model-observatory/snapshot" in client_src
    assert "/api/v1/model-observatory/sessions/unload-idle" in client_src

    design_src = design_path.read_text(encoding="utf-8")
    assert "model-observatory" in design_src
