"""Tests for PR 2: Same-origin Product Viewer Preview Proxy & Live Probes."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))


def test_preview_workspaces_and_same_origin_headers() -> None:
    from app.main import app

    client = TestClient(app)

    res = client.get("/api/v1/preview/workspaces")
    assert res.status_code == 200
    data = res.json()
    assert data["count"] >= 1
    slugs = [w["slug"] for w in data["workspaces"]]
    assert "incident-pulse-ops" in slugs

    # Same-origin iframe headers allow framing inside Product Viewer
    html_res = client.get("/api/v1/preview/incident-pulse-ops/")
    assert html_res.status_code == 200
    assert "Incident Pulse Ops" in html_res.text
    assert html_res.headers.get("x-frame-options") == "SAMEORIGIN"
    assert "frame-ancestors 'self'" in html_res.headers.get("content-security-policy", "")

    # Server-side health & wired capabilities probes succeed with 200
    p_health = client.get("/api/v1/preview/incident-pulse-ops/probe?path=/health")
    assert p_health.status_code == 200
    assert p_health.json()["status_code"] == 200

    p_caps = client.get("/api/v1/preview/incident-pulse-ops/probe?path=/api/v1/capabilities/wired")
    assert p_caps.status_code == 200
    assert p_caps.json()["status_code"] == 200

    # Snapshot fallback for non-workspace project slugs returns clean 200 HTML (never 404/CORS)
    snap = client.get("/api/v1/preview/harborlight/")
    assert snap.status_code == 200
    assert "LIVE CONTROL-PLANE PREVIEW" in snap.text
