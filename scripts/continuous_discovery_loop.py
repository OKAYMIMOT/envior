"""Autonomous continuous discovery and question-answering loop for Envior/DscvrySrch."""

from __future__ import annotations

import argparse
import json
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

STATUS_FILE = REPO_ROOT / "project-inbox" / "discovery_loop_status.json"
PRS_DIR = REPO_ROOT / "project-inbox" / "prs"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _load_status(status_path: Path = STATUS_FILE) -> dict[str, Any]:
    if status_path.exists():
        try:
            return json.loads(status_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "running": False,
        "started_at": None,
        "last_run_at": None,
        "iterations": 0,
        "questions_found": 0,
        "answers_verified": 0,
        "prs_generated": 0,
        "last_error": None,
    }


def _save_status(state: dict[str, Any], status_path: Path = STATUS_FILE) -> None:
    status_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def run_discovery_iteration(state: dict[str, Any]) -> dict[str, Any]:
    """Execute one project-aware continuous builder iteration."""
    from packages.dscvrysrch.continuous_builder import ContinuousBuilder, ProjectStateStore

    project_id = str(state.get("project_id") or "default-project")
    project_goal = str(state.get("project_goal") or "Verify project health and open gaps")
    approved = bool(state.get("approved", True))

    store = ProjectStateStore(REPO_ROOT / "project-inbox" / "builder_state")
    builder = ContinuousBuilder(state_store=store, repo_root=REPO_ROOT)
    build_state = builder.run(project_id=project_id, project_goal=project_goal, approved=approved)

    state["iterations"] = int(state.get("iterations", 0)) + 1
    state["last_run_at"] = _utc_now()
    state["project_id"] = build_state.project_id
    state["run_id"] = build_state.run_id
    state["current_stage"] = build_state.current_stage
    state["stop_reason"] = build_state.stop_reason
    state["questions_found"] = int(state.get("questions_found", 0)) + 1
    if build_state.stop_reason == "verified_success":
        state["answers_verified"] = int(state.get("answers_verified", 0)) + 1
        roadmap_dir = REPO_ROOT / "project-inbox" / "roadmap"
        roadmap_dir.mkdir(parents=True, exist_ok=True)
        PRS_DIR.mkdir(parents=True, exist_ok=True)
        roadmap_file = roadmap_dir / f"{project_id}.md"
        prs_file = PRS_DIR / f"{project_id}.md"
        if not roadmap_file.exists():
            roadmap_file.write_text(
                f"# {project_id} Roadmap\n\n"
                f"## Objective\n{project_goal}\n\n"
                f"## Verification\n- Run ID: `{build_state.run_id}`\n"
                f"- Stage: `{build_state.current_stage}`\n"
                f"- Stop Reason: `{build_state.stop_reason}`\n",
                encoding="utf-8",
            )
        if not prs_file.exists():
            prs_file.write_text(
                f"# {project_id} PR Specifications\n\n"
                f"## PR 1.1 — Core Platform & Verification\n"
                f"- Goal: {project_goal}\n"
                f"- Verified Run: `{build_state.run_id}`\n"
                f"- Acceptance: All unit, API, and health checks pass.\n",
                encoding="utf-8",
            )
    state["prs_generated"] = len(list(PRS_DIR.glob("*.md"))) if PRS_DIR.exists() else 0
    state["last_error"] = None
    return state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Envior continuous discovery Q&A loop.")
    parser.add_argument(
        "--interval", type=int, default=900, help="Seconds between iterations (default: 900)."
    )
    parser.add_argument("--once", action="store_true", help="Run a single iteration and exit.")
    parser.add_argument(
        "--project-id", type=str, default=None, help="Target project ID for the builder."
    )
    parser.add_argument(
        "--project-goal", type=str, default=None, help="Target project goal for the builder."
    )
    args = parser.parse_args(argv)

    stop_requested = False

    def _handle_signal(_signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    state = _load_status()
    if args.project_id:
        state["project_id"] = args.project_id
    if args.project_goal:
        state["project_goal"] = args.project_goal
    state["running"] = True
    state["started_at"] = state.get("started_at") or _utc_now()
    _save_status(state)

    try:
        while not stop_requested:
            try:
                state = run_discovery_iteration(state)
            except Exception as exc:  # noqa: BLE001
                state["last_error"] = str(exc)
                state["last_run_at"] = _utc_now()
            _save_status(state)

            if args.once or stop_requested:
                break
            time.sleep(max(1, args.interval))
    finally:
        state["running"] = False
        _save_status(state)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
