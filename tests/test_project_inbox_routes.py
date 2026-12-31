"""Regression tests for Project Inbox control-plane API (/api/v1/inbox/*)."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))


def test_project_inbox_upload_list_delete(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("ENVIOR_INBOX_ROOT", str(tmp_path))
    from app.main import app

    client = TestClient(app)

    # 1. Upload roadmap file (auto-normalizes extension to .md)
    res = client.post(
        "/api/v1/inbox/upload",
        json={
            "folder": "roadmap",
            "filename": "harborlight_launch.txt",
            "content": "# Harborlight Launch Roadmap\n- Ship production",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "saved"
    assert body["filename"] == "harborlight_launch.txt.md"

    # 2. List returns uploaded file
    res_list = client.get("/api/v1/inbox/list")
    assert res_list.status_code == 200
    data = res_list.json()
    assert len(data["roadmap"]) == 1
    assert data["roadmap"][0]["name"] == "harborlight_launch.txt.md"
    assert "Harborlight Launch Roadmap" in data["roadmap"][0]["content"]

    # 3. Invalid folder rejected
    res_bad = client.post(
        "/api/v1/inbox/upload",
        json={"folder": "invalid", "filename": "x.md", "content": "hi"},
    )
    assert res_bad.status_code == 422

    # 4. Delete removes file
    res_del = client.delete("/api/v1/inbox/roadmap/harborlight_launch.txt.md")
    assert res_del.status_code == 200
    assert res_del.json()["status"] == "deleted"

    res_list_after = client.get("/api/v1/inbox/list")
    assert res_list_after.status_code == 200
    assert res_list_after.json()["roadmap"] == []

    # 5. Status endpoint returns valid payload
    res_status = client.get("/api/v1/inbox/status")
    assert res_status.status_code == 200
    assert "running" in res_status.json()


def test_autonomous_self_build_creates_fresh_prs_and_grows_knowledge_library(
    tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("ENVIOR_INBOX_ROOT", str(tmp_path))
    from app.db import Base, engine
    from app.main import app

    Base.metadata.create_all(bind=engine)
    client = TestClient(app)

    # Capture raw Knowledge Library count before any run (Rule 1: assert raw state)
    before_caps = client.get("/api/v1/capabilities").json()
    before_count = len(before_caps)

    # Run #1
    r1 = client.post("/api/v1/inbox/self-build", json={"sync": True})
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["status"] == "completed"
    assert b1["latest_roadmap"]
    assert b1["latest_pr"]

    # Run #2 — must produce a DIFFERENT fresh roadmap & PR and grow Knowledge Library again
    r2 = client.post("/api/v1/inbox/self-build", json={"sync": True})
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["latest_roadmap"] != b1["latest_roadmap"]
    assert b2["latest_pr"] != b1["latest_pr"]

    # Cross-endpoint parity check (Rule 3): inbox list, /capabilities, and /capabilities/wired all agree
    inbox_list = client.get("/api/v1/inbox/list").json()
    assert len(inbox_list["roadmap"]) >= 2
    assert len(inbox_list["prs"]) >= 2

    after_caps = client.get("/api/v1/capabilities").json()
    assert len(after_caps) == before_count + 2

    wired_caps = client.get("/api/v1/capabilities/wired").json()
    assert wired_caps["count"] >= 2

    # Control-plane AGY terminal commands work live without a local bridge
    cmd_help = client.post("/api/v1/inbox/command", json={"command": "help"})
    assert cmd_help.status_code == 200
    assert "self-build" in cmd_help.json()["stdout"]

    cmd_caps = client.post("/api/v1/inbox/command", json={"command": "capabilities"})
    assert cmd_caps.status_code == 200
    assert "Knowledge Library:" in cmd_caps.json()["stdout"]

    # Auto-populate creates fresh artifacts on each call
    p1 = client.post("/api/v1/inbox/auto-populate").json()
    p2 = client.post("/api/v1/inbox/auto-populate").json()
    assert p1["pr_file"] != p2["pr_file"]
    assert p1["roadmap_file"] != p2["roadmap_file"]

    # Stop endpoint disables auto-loop cleanly
    stop_res = client.post("/api/v1/inbox/stop")
    assert stop_res.status_code == 200
    assert stop_res.json()["auto_loop"] is False

    # Approve/Reject decision persists cleanly
    dec_res = client.post(
        "/api/v1/inbox/runs/run-test-001/decision",
        json={"decision": "approve", "notes": "verified diff and pytest"},
    )
    assert dec_res.status_code == 200
    assert dec_res.json()["decision"] == "approve"

    # Workspace scaffold creates a live runnable preview immediately
    ws_tmp = tmp_path / "ws"
    monkeypatch.setenv("ENVIOR_WORKSPACES_ROOT", str(ws_tmp))
    sc = client.post(
        "/api/v1/inbox/scaffold-workspace",
        json={
            "slug": "hub-demo-app",
            "name": "Hub Demo App",
            "prompt": "Demonstrate instant Harborlight-grade scaffolding",
        },
    )
    assert sc.status_code == 200
    assert sc.json()["preview_url"] == "/api/v1/preview/hub-demo-app/"
    prev = client.get("/api/v1/preview/hub-demo-app/")
    assert prev.status_code == 200
    assert "Hub Demo App" in prev.text
