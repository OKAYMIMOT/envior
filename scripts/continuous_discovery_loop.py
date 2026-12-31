"""Autonomous continuous discovery and question-answering loop for Envior/DscvrySrch.

Every single iteration creates a fresh numbered Roadmap & PR specification and
appends a verified capability lesson to the Knowledge Library (`catalog_memory.json`).
"""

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
CATALOG_MEMORY_FILE = REPO_ROOT / "catalog_memory.json"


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
        "knowledge_entries_added": 0,
        "last_error": None,
    }


def _save_status(state: dict[str, Any], status_path: Path = STATUS_FILE) -> None:
    status_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _append_knowledge_library(entry: dict[str, Any]) -> int:
    try:
        raw = (
            json.loads(CATALOG_MEMORY_FILE.read_text(encoding="utf-8"))
            if CATALOG_MEMORY_FILE.exists()
            else {}
        )
        if isinstance(raw, dict):
            items = list(raw.get("autonomous_capabilities", []))
            items.append(entry)
            raw["autonomous_capabilities"] = items[-200:]
            raw["last_updated_at"] = _utc_now()
            CATALOG_MEMORY_FILE.write_text(json.dumps(raw, indent=2), encoding="utf-8")
            return len(raw["autonomous_capabilities"])
    except OSError:
        pass
    return 0


def run_discovery_iteration(state: dict[str, Any]) -> dict[str, Any]:
    """Execute one project-aware continuous builder iteration with fresh PR/Roadmap + Knowledge Library growth."""
    from packages.dscvrysrch.continuous_builder import ContinuousBuilder, ProjectStateStore

    project_id = str(state.get("project_id") or "envior")
    project_goal = str(state.get("project_goal") or "Verify project health and open gaps")
    approved = bool(state.get("approved", True))

    store = ProjectStateStore(REPO_ROOT / "project-inbox" / "builder_state")
    builder = ContinuousBuilder(state_store=store, repo_root=REPO_ROOT)
    build_state = builder.run(project_id=project_id, project_goal=project_goal, approved=approved)

    iteration = int(state.get("iterations", 0)) + 1
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    state["iterations"] = iteration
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

        # Always write a fresh, unique numbered Roadmap & PR per iteration
        roadmap_name = f"RM-{iteration:03d}_{project_id}_{stamp}.md"
        pr_name = f"PR-{iteration:03d}_{project_id}_{stamp}.md"
        (roadmap_dir / roadmap_name).write_text(
            f"# {project_id} Roadmap — Iteration #{iteration:03d}\n\n"
            f"## Objective\n{project_goal}\n\n"
            f"## Verification\n- Run ID: `{build_state.run_id}`\n"
            f"- Generated At: `{_utc_now()}`\n"
            f"- Stage: `{build_state.current_stage}`\n"
            f"- Stop Reason: `{build_state.stop_reason}`\n",
            encoding="utf-8",
        )
        (PRS_DIR / pr_name).write_text(
            f"# {project_id} PR-{iteration:03d} Specification\n\n"
            f"## PR {iteration:03d} — Autonomous Discovery & Self-Improvement\n"
            f"- Goal: {project_goal}\n"
            f"- Roadmap: `project-inbox/roadmap/{roadmap_name}`\n"
            f"- Verified Run: `{build_state.run_id}`\n"
            f"- Acceptance: All unit, API, UI integrity, and Knowledge Library checks pass.\n",
            encoding="utf-8",
        )
        state["latest_roadmap"] = roadmap_name
        state["latest_pr"] = pr_name

        total_mem = _append_knowledge_library(
            {
                "name": f"{project_id}-discovery-r{iteration:03d}",
                "version": f"1.{iteration}.0",
                "maturity": "L3",
                "project_id": project_id,
                "goal": project_goal,
                "run_id": build_state.run_id,
                "roadmap_file": roadmap_name,
                "pr_file": pr_name,
                "created_at": _utc_now(),
            }
        )
        state["knowledge_entries_added"] = int(state.get("knowledge_entries_added", 0)) + 1
        state["knowledge_library_size"] = total_mem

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
