"""End-to-end integration tests for PR 3: ENVIOR Local AI Bridge (Ollama + Git + Scaffold)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_scaffold_and_think_edit_reject_and_approve(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    monkeypatch.setenv("ENVIOR_WORKSPACES_ROOT", str(ws_root))
    monkeypatch.setenv("ENVIOR_BRIDGE_DB_PATH", str(tmp_path / "bridge_runs.db"))
    monkeypatch.setenv("ENVIOR_BRIDGE_NO_AUTH", "true")

    import scripts.envior_local_bridge as bridge

    client = TestClient(bridge.app)

    # 1. Health endpoint reports repos & Ollama probe cleanly
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    # 2. Scaffold a real Harborlight-grade workspace with git + passing pytest suite
    sc = client.post(
        "/projects/scaffold",
        json={
            "slug": "budget-tracker-pro",
            "name": "Budget Tracker Pro",
            "prompt": "Track monthly budgets with SQLite persistence and REST API",
            "init_git": True,
        },
    )
    assert sc.status_code == 200
    sc_data = sc.json()
    assert sc_data["tests_passed"] is True, sc_data["test_output"]
    assert (ws_root / "budget-tracker-pro" / "DESIGN.md").exists()
    assert (ws_root / "budget-tracker-pro" / ".git").exists()

    # Register the scaffolded repo explicitly via env for isolation
    monkeypatch.setenv(
        "ENVIOR_EXTRA_REPOS_JSON",
        json.dumps({"budget-tracker-pro": str(ws_root / "budget-tracker-pro")}),
    )

    # 3. Think & Edit -> creates isolated branch, real edit, real git diff, passes pytest
    run1 = client.post(
        "/ai/think-and-edit",
        json={
            "repo_slug": "budget-tracker-pro",
            "prompt": "Add CHANGELOG.md documenting v1.0 release",
            "use_ollama": False,
            "explicit_edits": [
                {
                    "path": "CHANGELOG.md",
                    "content": "# Changelog\n\n- v1.0.0 Initial Harborlight-grade release\n",
                }
            ],
        },
    )
    assert run1.status_code == 200
    r1 = run1.json()
    assert r1["tests_passed"] is True
    assert "CHANGELOG.md" in r1["changed_files"]
    assert "Initial Harborlight-grade release" in r1["git_diff"]

    # 4. Reject & Revert cleanly removes file and deletes branch
    rej = client.post("/git/reject-revert", json={"run_id": r1["run_id"]})
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected_reverted"
    assert not (ws_root / "budget-tracker-pro" / "CHANGELOG.md").exists()

    # 5. Second run -> Approve & Merge cleanly commits to main
    run2 = client.post(
        "/ai/think-and-edit",
        json={
            "repo_slug": "budget-tracker-pro",
            "prompt": "Add RELEASE_NOTES.md",
            "use_ollama": False,
            "explicit_edits": [
                {"path": "RELEASE_NOTES.md", "content": "# Release Notes\n- Verified by ENVIOR\n"}
            ],
        },
    )
    assert run2.status_code == 200
    r2 = run2.json()
    app_res = client.post(
        "/git/approve-push",
        json={"run_id": r2["run_id"], "push_remote": False},
    )
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "approved_merged"
    assert app_res.json()["commit_sha"]
    assert (ws_root / "budget-tracker-pro" / "RELEASE_NOTES.md").exists()
