"""Autonomous continuous discovery and question-answering loop for Envior/DscvrySrch."""

from __future__ import annotations

import argparse
import json
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

STATUS_FILE = REPO_ROOT / "project-inbox" / "discovery_loop_status.json"
PRS_DIR = REPO_ROOT / "project-inbox" / "prs"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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
    """Execute one autonomous discovery -> question -> answer verification cycle."""
    from packages.dscvrysrch.evidence_ledger import EvidenceLedgerStore
    from packages.dscvrysrch.factory_research import run_deep_factory_research
    from packages.dscvrysrch.registries import ProblemQuestionHypothesisStore

    reg_store = ProblemQuestionHypothesisStore()
    ev_store = EvidenceLedgerStore()

    problems = reg_store.list_problems() if hasattr(reg_store, "list_problems") else []
    questions = reg_store.list_questions() if hasattr(reg_store, "list_questions") else []
    evidence = ev_store.list_entries() if hasattr(ev_store, "list_entries") else []

    research_summary = run_deep_factory_research(
        "autonomous social media workflow bottlenecks and open research questions"
    )
    if isinstance(research_summary, dict) and research_summary.get("gaps"):
        PRS_DIR.mkdir(parents=True, exist_ok=True)
        pr_path = PRS_DIR / f"auto_gap_fix_iter_{int(state.get('iterations', 0)) + 1}.md"
        if not pr_path.exists():
            pr_path.write_text(
                f"# PR: Auto-Discovered Gap Fix (Iteration {int(state.get('iterations', 0)) + 1})\n\n"
                f"## Gaps Detected\n{json.dumps(research_summary['gaps'], indent=2)}\n",
                encoding="utf-8",
            )
            state["prs_generated"] = int(state.get("prs_generated", 0)) + 1

    state["iterations"] = int(state.get("iterations", 0)) + 1
    state["last_run_at"] = _utc_now()
    state["questions_found"] = len(questions) + len(problems)
    state["answers_verified"] = len(evidence)
    state["last_error"] = None
    return state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Envior continuous discovery Q&A loop.")
    parser.add_argument("--interval", type=int, default=900, help="Seconds between iterations (default: 900).")
    parser.add_argument("--once", action="store_true", help="Run a single iteration and exit.")
    args = parser.parse_args(argv)

    stop_requested = False

    def _handle_signal(_signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    state = _load_status()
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
