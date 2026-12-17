"""Regression tests for Project Inbox control-plane API (/api/v1/inbox/*)."""

from __future__ import annotations

import os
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
