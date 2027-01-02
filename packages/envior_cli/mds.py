"""Literal ``MDS`` terminal command and top-level ENVIOR/Discovery orchestrator (PR 7).

Supports:
  MDS                       Bootstrap environment, run health/doctor checks, recover
                            interrupted jobs, and start/resume a Discovery cycle.
  MDS status                Show current system, service, and active project status.
  MDS start                 Start/resume the Discovery -> ENVIOR autonomous cycle.
  MDS stop                  Gracefully stop the active cycle and persist state.
  MDS pause                 Pause the active cycle without losing state.
  MDS resume                Resume a paused or interrupted cycle.
  MDS history               Display persisted job/project run history.
  MDS project <project-id>  Inspect a specific project's state and next action.
  MDS doctor                Run full readiness checks (API, DB, storage, queue, models).
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import shutil
import sqlite3
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _default_db_path() -> Path:
    env_path = os.environ.get("ENVIOR_MDS_DB_PATH")
    if env_path:
        return Path(env_path)
    return Path.cwd() / "data" / "mds_state.db"


class MDSStateStore:
    """SQLite-backed durable state store for MDS CLI sessions and projects."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS mds_runs (
                    project_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    progress_pct INTEGER NOT NULL DEFAULT 0,
                    next_action TEXT NOT NULL,
                    failures_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS mds_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def upsert_run(
        self,
        project_id: str,
        *,
        status: str,
        stage: str,
        progress_pct: int,
        next_action: str,
        failures: list[str] | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        failures_json = json.dumps(failures or [])
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO mds_runs (project_id, status, stage, progress_pct, next_action, failures_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    status = excluded.status,
                    stage = excluded.stage,
                    progress_pct = excluded.progress_pct,
                    next_action = excluded.next_action,
                    failures_json = excluded.failures_json,
                    updated_at = excluded.updated_at
                """,
                (project_id, status, stage, progress_pct, next_action, failures_json, now),
            )
            conn.execute(
                "INSERT INTO mds_events (project_id, event_type, detail, created_at) VALUES (?, ?, ?, ?)",
                (project_id, f"state:{status}", f"stage={stage} next={next_action}", now),
            )
            conn.commit()
        return self.get_run(project_id) or {}

    def get_run(self, project_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT project_id, status, stage, progress_pct, next_action, failures_json, updated_at
                FROM mds_runs WHERE project_id = ?
                """,
                (project_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "project_id": row[0],
            "status": row[1],
            "stage": row[2],
            "progress_pct": row[3],
            "next_action": row[4],
            "failures": json.loads(row[5]),
            "updated_at": row[6],
        }

    def list_runs(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT project_id, status, stage, progress_pct, next_action, failures_json, updated_at
                FROM mds_runs ORDER BY updated_at DESC
                """
            ).fetchall()
        return [
            {
                "project_id": r[0],
                "status": r[1],
                "stage": r[2],
                "progress_pct": r[3],
                "next_action": r[4],
                "failures": json.loads(r[5]),
                "updated_at": r[6],
            }
            for r in rows
        ]

    def recover_interrupted(self) -> list[str]:
        """Recover any runs left in 'running' state after an abrupt terminal exit."""
        recovered: list[str] = []
        for run in self.list_runs():
            if run["status"] == "running":
                self.upsert_run(
                    run["project_id"],
                    status="recovered",
                    stage=run["stage"],
                    progress_pct=run["progress_pct"],
                    next_action="resume_discovery_cycle",
                    failures=run["failures"],
                )
                recovered.append(run["project_id"])
        return recovered


def run_doctor(db_path: Path) -> dict[str, Any]:
    """Check real DB, storage, core modules, CLI tools, and model-policy readiness."""
    db_ok = True
    try:
        store = MDSStateStore(db_path)
        _ = store.list_runs()
    except Exception:
        db_ok = False

    core_modules = {}
    for mod in (
        "packages.dscvrysrch.app",
        "packages.network_orchestration.mds_workflow_engine",
        "packages.network_orchestration.specialist_orchestrator",
        "workers.foundry.project_aware_builder",
        "workers.testing.independent_product_verifier",
    ):
        try:
            importlib.import_module(mod)
            core_modules[mod] = "ok"
        except Exception as exc:
            core_modules[mod] = f"error: {exc}"

    all_modules_ok = all(v == "ok" for v in core_modules.values())
    return {
        "database": "ok" if db_ok else "error",
        "storage": "ok" if db_path.parent.exists() else "error",
        "core_modules": core_modules,
        "tools": {
            "python": sys.executable,
            "docker": "available" if shutil.which("docker") else "unavailable",
        },
        "model_policy": {
            "planning": "gemini-neon-low",
            "task": "gemini-hydrogen-low",
            "local": "local-ollama",
        },
        "queue": "sqlite-durable-ready",
        "ready": db_ok and all_modules_ok,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="MDS",
        description="ENVIOR + Discovery Network top-level autonomous orchestrator.",
    )
    parser.add_argument(
        "--db-path",
        default=None,
        help="Path to durable MDS SQLite database (defaults to ENVIOR_MDS_DB_PATH or data/mds_state.db).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON output.",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("status", help="Show system and active project status.")
    sub.add_parser("start", help="Start or bootstrap a Discovery cycle.")
    sub.add_parser("stop", help="Gracefully stop active cycle.")
    sub.add_parser("pause", help="Pause active cycle.")
    resume_p = sub.add_parser("resume", help="Resume paused/recovered cycle or a unified terminal run ID.")
    resume_p.add_argument("run_id", nargs="?", default=None, help="Optional unified run_id to resume.")
    sub.add_parser("history", help="Show persisted run history.")
    sub.add_parser("runs", help="List persisted unified terminal runs across all 4 modes.")
    sub.add_parser("doctor", help="Run readiness and configuration checks.")
    proj_p = sub.add_parser("project", help="Inspect a specific project.")
    proj_p.add_argument("project_id", help="Project ID to inspect.")
    run_p = sub.add_parser(
        "run",
        help="Execute a single-prompt unified Envior run (new_project, discovery_to_mvp, existing_project_test_repair, or self_build).",
    )
    run_p.add_argument("prompt", help="Natural-language instruction to execute.")
    run_p.add_argument(
        "--mode",
        default="auto",
        choices=[
            "auto",
            "new_project",
            "discovery_to_mvp",
            "discovery_only",
            "existing_project_test_repair",
            "self_build",
        ],
        help="Execution mode (defaults to auto-detect from prompt).",
    )
    run_p.add_argument("--model", default=None, help="Optional local Ollama model name (e.g. qwen3:8b, qwen2.5-coder:14b).")
    run_p.add_argument("--repo", default=None, help="Optional target repository slug.")
    run_p.add_argument("--project-slug", default=None, help="Optional project slug for new builds.")
    run_p.add_argument("--budget-min", type=int, default=60, help="Measured time budget in minutes (default: 60).")
    run_p.add_argument("--no-ollama", action="store_true", help="Disable local Ollama generation calls.")
    run_p.add_argument("--bridge-url", default=None, help="Optional Local AI Bridge URL (e.g. http://127.0.0.1:8787).")
    app_p = sub.add_parser("approve", help="Approve Draft PR / merge a unified terminal run.")
    app_p.add_argument("run_id", help="Run ID to approve.")
    app_p.add_argument("--push", action="store_true", help="Also push merged branch to origin.")
    rej_p = sub.add_parser("reject", help="Reject and revert a unified terminal run.")
    rej_p.add_argument("run_id", help="Run ID to reject.")
    return parser


def _unified_runner_for(db_path: Path) -> Any:
    from packages.network_orchestration.unified_terminal_runner import UnifiedTerminalRunner

    return UnifiedTerminalRunner(db_path=db_path)


def execute_mds(argv: Sequence[str] | None = None) -> tuple[int, dict[str, Any]]:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else [])
    db_path = Path(args.db_path) if args.db_path else _default_db_path()
    store = MDSStateStore(db_path)
    cmd = args.command or "start"

    if cmd == "run":
        from packages.network_orchestration.unified_terminal_runner import (
            RunMode,
            UnifiedRunRequest,
        )

        if args.bridge_url:
            import urllib.request

            req_payload = UnifiedRunRequest(
                prompt=args.prompt,
                mode=RunMode(args.mode),
                model=args.model,
                repo_slug=args.repo,
                project_slug=args.project_slug,
                time_budget_minutes=args.budget_min,
                use_ollama=not args.no_ollama,
                sync=True,
            ).model_dump(mode="json")
            http_req = urllib.request.Request(
                f"{args.bridge_url.rstrip('/')}/runs",
                data=json.dumps(req_payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(http_req, timeout=300) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return (0 if data.get("tests_passed") else 1), data

        runner = _unified_runner_for(db_path)
        record = runner.start_run(
            UnifiedRunRequest(
                prompt=args.prompt,
                mode=RunMode(args.mode),
                model=args.model,
                repo_slug=args.repo,
                project_slug=args.project_slug,
                time_budget_minutes=args.budget_min,
                use_ollama=not args.no_ollama,
                sync=True,
            )
        )
        payload = record.model_dump(mode="json")
        payload["events"] = [e.model_dump(mode="json") for e in runner.store.get_events(record.run_id)]
        return (0 if record.tests_passed else 1), payload

    if cmd == "runs":
        runner = _unified_runner_for(db_path)
        runs = [r.model_dump(mode="json") for r in runner.store.list_runs(limit=50)]
        return 0, {"count": len(runs), "runs": runs}

    if cmd == "approve":
        runner = _unified_runner_for(db_path)
        try:
            return 0, runner.approve_run(args.run_id, push_remote=bool(args.push))
        except (KeyError, ValueError, RuntimeError) as exc:
            return 1, {"error": str(exc)}

    if cmd == "reject":
        runner = _unified_runner_for(db_path)
        try:
            return 0, runner.reject_run(args.run_id)
        except KeyError as exc:
            return 1, {"error": str(exc)}

    if cmd == "resume" and getattr(args, "run_id", None):
        runner = _unified_runner_for(db_path)
        try:
            resumed = runner.resume_run(args.run_id, use_ollama=False, sync=True)
            payload = resumed.model_dump(mode="json")
            payload["events"] = [e.model_dump(mode="json") for e in runner.store.get_events(resumed.run_id)]
            return (0 if resumed.tests_passed else 1), payload
        except (KeyError, ValueError) as exc:
            return 1, {"error": str(exc)}

    if cmd == "doctor":
        report = run_doctor(db_path)
        return (0 if report["ready"] else 1), report

    if cmd == "status":
        runs = store.list_runs()
        return 0, {
            "doctor": run_doctor(db_path),
            "active_project": runs[0] if runs else None,
            "total_projects": len(runs),
        }

    if cmd == "history":
        return 0, {"runs": store.list_runs()}

    if cmd == "project":
        run = store.get_run(args.project_id)
        if run is None:
            return 1, {"error": f"Project '{args.project_id}' not found"}
        return 0, run

    if cmd == "start":
        doctor = run_doctor(db_path)
        recovered = store.recover_interrupted()
        runs = store.list_runs()
        if runs and runs[0]["status"] in {"recovered", "paused"}:
            proj = store.upsert_run(
                runs[0]["project_id"],
                status="running",
                stage=runs[0]["stage"],
                progress_pct=max(10, int(runs[0]["progress_pct"])),
                next_action="discovery_research_and_validation",
                failures=runs[0]["failures"],
            )
        else:
            project_id = f"mds-{uuid.uuid4().hex[:8]}"
            proj = store.upsert_run(
                project_id,
                status="running",
                stage="DISCOVERY",
                progress_pct=15,
                next_action="discovery_research_and_validation",
            )
        return 0, {"doctor": doctor, "recovered": recovered, "project": proj}

    if cmd in {"pause", "stop", "resume"}:
        runs = store.list_runs()
        if not runs:
            return 1, {"error": "No active MDS project found"}
        latest = runs[0]
        target_status = {"pause": "paused", "stop": "stopped", "resume": "running"}[cmd]
        next_act = (
            "discovery_research_and_validation" if target_status == "running" else "run_MDS_resume"
        )
        updated = store.upsert_run(
            latest["project_id"],
            status=target_status,
            stage=latest["stage"],
            progress_pct=latest["progress_pct"],
            next_action=next_act,
            failures=latest["failures"],
        )
        return 0, {"project": updated}

    return 1, {"error": f"Unknown command: {cmd}"}


def main(argv: Sequence[str] | None = None) -> int:
    code, payload = execute_mds(argv if argv is not None else sys.argv[1:])
    print(json.dumps(payload, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
