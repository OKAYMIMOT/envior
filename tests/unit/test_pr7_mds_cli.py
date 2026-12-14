"""PR 7: Literal MDS terminal command and durable bootstrap tests."""

from __future__ import annotations

from pathlib import Path

from packages.envior_cli.mds import execute_mds


def test_mds_lifecycle_persists_across_terminal_restarts(tmp_path: Path) -> None:
    db_path = tmp_path / "mds_state.db"
    base = ["--db-path", str(db_path)]

    code, doc = execute_mds([*base, "doctor"])
    assert code == 0
    assert doc["ready"] is True

    # Literal `MDS` (no subcommand) bootstraps and starts a Discovery cycle
    code, started = execute_mds(base)
    assert code == 0
    project_id = started["project"]["project_id"]
    assert started["project"]["status"] == "running"

    # Pause, resume, inspect project, check history, and stop
    code, paused = execute_mds([*base, "pause"])
    assert code == 0
    assert paused["project"]["status"] == "paused"

    code, resumed = execute_mds([*base, "resume"])
    assert code == 0
    assert resumed["project"]["status"] == "running"

    code, proj = execute_mds([*base, "project", project_id])
    assert code == 0
    assert proj["project_id"] == project_id

    code, hist = execute_mds([*base, "history"])
    assert code == 0
    assert any(r["project_id"] == project_id for r in hist["runs"])

    code, stopped = execute_mds([*base, "stop"])
    assert code == 0
    assert stopped["project"]["status"] == "stopped"
