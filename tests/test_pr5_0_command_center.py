"""Unit and API tests for PR 5.0 — Discovery Workspace & ENVIOR Command Center."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from packages.command_orchestration.command_center import (
    DIAGNOSTIC_SUBSYSTEMS,
    SLASH_COMMANDS,
    get_diagnostics_report,
    register_command_center_commands,
    resolve_command_input,
)


def test_all_22_slash_commands_registered() -> None:
    reg = register_command_center_commands()
    registered = {c.name for c in reg.list_commands()}
    for cmd in SLASH_COMMANDS:
        assert cmd in registered, f"Missing command {cmd}"


def test_natural_language_resolution_and_ambiguity() -> None:
    reg = register_command_center_commands()

    ok = resolve_command_input(reg, "please run diagnostics")
    assert ok.status == "ready"
    assert ok.command == "/diagnostics"
    assert ok.requires_approval is False

    amb = resolve_command_input(reg, "do something with status and health")
    assert amb.status == "ambiguous"
    assert len(amb.clarification_options) >= 2

    missing = resolve_command_input(reg, "/build")
    assert missing.status == "validation_error"
    assert "project_id" in missing.usage


def test_diagnostics_covers_all_11_subsystems() -> None:
    report = get_diagnostics_report()
    names = {s.subsystem for s in report.subsystems}
    assert names == set(DIAGNOSTIC_SUBSYSTEMS)
    assert all(s.status in {"healthy", "degraded", "stale", "unknown"} for s in report.subsystems)


def test_command_center_api_and_discovery_workspace() -> None:
    client = TestClient(app)

    cmds_resp = client.get("/api/v1/command-center/commands")
    assert cmds_resp.status_code == 200
    assert len(cmds_resp.json()["commands"]) >= 22

    res_resp = client.post(
        "/api/v1/command-center/resolve",
        json={"input": "/build", "project_id": "proj-alpha"},
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["status"] == "ready"
    assert res_resp.json()["requires_approval"] is True

    exec_resp = client.post(
        "/api/v1/command-center/execute",
        json={"command": "/build", "project_id": "proj-alpha", "role": "admin"},
    )
    assert exec_resp.status_code == 200
    job_id = exec_resp.json()["job"]["id"]

    approve_resp = client.post(
        f"/api/v1/command-center/jobs/{job_id}/approve", json={"role": "admin"}
    )
    assert approve_resp.status_code == 200

    diag_resp = client.get("/api/v1/command-center/diagnostics")
    assert diag_resp.status_code == 200
    assert len(diag_resp.json()["subsystems"]) == 11

    ws_resp = client.get("/api/v1/discovery/workspace")
    assert ws_resp.status_code == 200
    assert ws_resp.json()["count"] >= 1
