"""End-to-end API, SLA, escalation, post-mortem, and Rule 001 UI tests for incident-pulse-ops."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

WS_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WS_ROOT))
for _mod in [k for k in list(sys.modules) if k == "app" or k.startswith("app.")]:
    del sys.modules[_mod]

from app.main import app, store  # noqa: E402
from app.store import IncidentStore  # noqa: E402


def test_health_and_wired_capabilities() -> None:
    client = TestClient(app)
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    w = client.get("/api/v1/capabilities/wired")
    assert w.status_code == 200
    assert "sla-timers" in w.json()["capabilities"]
    assert "postmortem-export" in w.json()["capabilities"]


def test_full_incident_lifecycle_and_postmortem(tmp_path: Path) -> None:
    import app.main as main_mod

    main_mod.store = IncidentStore(str(tmp_path / "test_incidents.db"))
    client = TestClient(app)

    created = client.post(
        "/api/v1/incidents",
        json={
            "title": "Checkout 502 spike",
            "service": "checkout-api",
            "severity": "SEV1",
            "summary": "Upstream gateway timeout",
            "runbook_url": "https://runbooks.internal/checkout-502",
        },
    )
    assert created.status_code == 201
    inc = created.json()
    inc_id = inc["id"]
    assert inc["status"] == "triggered"
    assert inc["sla_minutes"] == 15
    assert inc["escalation_level"] == 1

    acked = client.post(f"/api/v1/incidents/{inc_id}/ack")
    assert acked.status_code == 200
    assert acked.json()["status"] == "acknowledged"

    esc = client.post(f"/api/v1/incidents/{inc_id}/escalate")
    assert esc.status_code == 200
    assert esc.json()["status"] == "escalated"
    assert esc.json()["escalation_level"] == 2
    assert esc.json()["assignee"] == "sre-lead-backup"

    res = client.post(f"/api/v1/incidents/{inc_id}/resolve")
    assert res.status_code == 200
    assert res.json()["status"] == "resolved"
    assert res.json()["resolved_at"] is not None

    pm = client.get(f"/api/v1/incidents/{inc_id}/postmortem")
    assert pm.status_code == 200
    assert "Checkout 502 spike" in pm.json()["markdown"]
    assert "https://runbooks.internal/checkout-502" in pm.json()["markdown"]


def test_ui_rule_001_buttons_and_design_md() -> None:
    client = TestClient(app)
    html = client.get("/").text
    assert "Incident Pulse Ops" in html
    assert "createIncident(event)" in html
    assert "refreshAll()" in html
    assert "exportPm(" in html
    assert (WS_ROOT / "DESIGN.md").exists()
    assert store is not None
