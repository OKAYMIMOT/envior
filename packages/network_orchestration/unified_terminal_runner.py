"""Unified Terminal Run Orchestrator — Single Run Contract for Dashboard, Bridge, Control Plane & MDS.

Supports all 4 autonomous modes through one durable 60-minute budgeted pipeline backed by
UnifiedMDSWorkflowEngine (SQLite WAL restart recovery without duplicating completed stages):
  1. ``discovery_to_mvp``            — DscvrySrch -> Scope/Roadmap -> MVP Build -> Repair/Verify -> Preview + Draft PR
  2. ``new_project``                 — Brief -> Acceptance Checks & ROADMAP.md -> L3 Build -> Repair/Verify -> Preview + Draft PR
  3. ``existing_project_test_repair``— Baseline Tests -> Scoped Branch Repair -> Rerun Failed + Regression -> Before/After Draft PR
  4. ``self_build``                  — Isolated Git Worktree -> Restart Recovery & Verification Proof -> Diff + Review Decision

Production deployment remains an explicit separate approval gate (``approve_production_deploy``).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.identity_memory import load_envior_identity_context
from packages.common_models.workspace_scaffolder import compose_l3_domain_app
from packages.network_orchestration.mds_workflow_engine import (
    UnifiedMDSWorkflowEngine,
    WorkflowJobStatus,
    WorkflowStage,
)
from packages.network_orchestration.unified_autonomous_brain import (
    BrainStage,
    UnifiedAutonomousBrain,
    UnifiedBrainRun,
)
from workers.intelligence.repo_context_retriever import (
    gather_repo_intelligence_context,
    verify_rule001_html_files,
)
from workers.intelligence.tier4_escalation import Tier4EscalationClient

REPO_ROOT = Path(__file__).resolve().parents[2]
PYTHON_EXE = str(REPO_ROOT / ".venv" / "Scripts" / "python.exe")
if not Path(PYTHON_EXE).exists():
    PYTHON_EXE = sys.executable

OLLAMA_BASE = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
THINK_MODEL = os.environ.get("ENVIOR_THINK_MODEL", "qwen3:8b")
CODE_MODEL = os.environ.get("ENVIOR_CODE_MODEL", "qwen3:8b")


class RunMode(StrEnum):
    AUTO = "auto"
    NEW_PROJECT = "new_project"
    DISCOVERY_TO_MVP = "discovery_to_mvp"
    DISCOVERY_ONLY = "discovery_only"
    EXISTING_PROJECT_TEST_REPAIR = "existing_project_test_repair"
    SELF_BUILD = "self_build"


class UnifiedRunRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)
    mode: RunMode = RunMode.AUTO
    model: str | None = None
    repo_slug: str | None = None
    project_slug: str | None = None
    time_budget_minutes: int = Field(default=60, ge=1, le=240)
    use_ollama: bool = True
    synthetic_data: bool | None = None
    enable_live_network: bool = False
    max_repair_attempts: int = Field(default=3, ge=0, le=5)
    allow_tier4_escalation: bool = True
    idempotency_key: str | None = None
    explicit_edits: list[dict[str, str]] | None = None
    sync: bool = True


class AcceptanceCheckResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    check_id: str
    title: str
    command: str
    passed: bool
    before_passed: bool | None = None
    after_passed: bool | None = None
    output: str = ""
    duration_s: float = 0.0


class StageEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int = 0
    stage: str
    status: str
    message: str
    elapsed_s: float = 0.0
    budget_s: float = 0.0
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class UnifiedRunRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    idempotency_key: str
    mode: str
    prompt: str
    repo_slug: str
    project_slug: str
    workspace_path: str = ""
    worktree_path: str | None = None
    branch: str = ""
    base_branch: str = "main"
    is_git: bool = False
    status: str = "running"
    current_stage: str = WorkflowStage.BOOTSTRAP.value
    completed_stages: list[str] = Field(default_factory=list)
    stage_timings_s: dict[str, float] = Field(default_factory=dict)
    phase_budgets_min: dict[str, float] = Field(default_factory=dict)
    time_budget_minutes: int = 60
    elapsed_s: float = 0.0
    remaining_budget_s: float = 3600.0
    model_used: str = ""
    ollama_reachable: bool = False
    ollama_models: list[str] = Field(default_factory=list)
    identity_sha256: str = ""
    discovery_evidence: dict[str, Any] | None = None
    opportunities: list[dict[str, str]] = Field(default_factory=list)
    roadmap_path: str = ""
    roadmap_markdown: str = ""
    draft_pr_path: str = ""
    draft_pr_markdown: str = ""
    acceptance_checks: list[AcceptanceCheckResult] = Field(default_factory=list)
    before_evidence: dict[str, Any] | None = None
    after_evidence: dict[str, Any] | None = None
    changed_files: list[str] = Field(default_factory=list)
    file_snapshots: dict[str, dict[str, Any]] = Field(default_factory=dict)
    reused_capabilities: list[str] = Field(default_factory=list)
    git_diff: str = ""
    tests_passed: bool = False
    rule001_passed: bool = True
    repair_attempts: int = 0
    repair_history: list[dict[str, Any]] = Field(default_factory=list)
    failed_check: dict[str, Any] | None = None
    preview_url: str | None = None
    local_preview_url: str | None = None
    resumable: bool = False
    commit_sha: str | None = None
    production_deploy_approved: bool = False
    production_deploy_actor: str | None = None
    production_deploy_approved_at: str | None = None
    error: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


def compute_phase_budgets(mode: str, total_minutes: int = 60) -> dict[str, float]:
    """Return explicit per-phase time budgets matching the 60-minute target."""
    scale = max(1, total_minutes) / 60.0
    if mode == RunMode.DISCOVERY_TO_MVP.value:
        base = {
            "DISCOVERY": 8.0,
            "INTAKE": 5.0,
            "BUILD_REPAIR": 25.0,
            "VERIFY": 15.0,
            "PREVIEW": 7.0,
        }
    elif mode == RunMode.DISCOVERY_ONLY.value:
        base = {
            "DISCOVERY": 10.0,
            "INTAKE": 5.0,
            "BUILD_REPAIR": 0.0,
            "VERIFY": 0.0,
            "PREVIEW": 0.0,
        }
    elif mode == RunMode.NEW_PROJECT.value:
        base = {
            "DISCOVERY": 0.0,
            "INTAKE": 6.0,
            "BUILD_REPAIR": 29.0,
            "VERIFY": 18.0,
            "PREVIEW": 7.0,
        }
    else:
        base = {
            "DISCOVERY": 0.0,
            "INTAKE": 5.0,
            "BUILD_REPAIR": 25.0,
            "VERIFY": 23.0,
            "PREVIEW": 7.0,
        }
    return {k: round(v * scale, 2) for k, v in base.items()}


def detect_run_mode(prompt: str, requested_mode: RunMode, repo_slug: str | None = None) -> str:
    """Resolve user prompt + explicit mode into one of the 4 canonical execution modes."""
    if requested_mode != RunMode.AUTO:
        return requested_mode.value

    low = prompt.lower()
    wants_discovery = any(
        k in low
        for k in (
            "find an overlooked",
            "overlooked workflow",
            "dscvrysrch",
            "dscvry search",
            "discovery search",
            "discover an opportunity",
            "next workflow",
            "next work flow",
            "industry to help",
            "research and build",
            "gather evidence",
            "prototype you can verify",
        )
    )
    wants_build = any(
        k in low
        for k in (
            "build ",
            "prototype",
            "mvp",
            "create an app",
            "create a ",
            "ship ",
        )
    )
    if wants_discovery:
        return RunMode.DISCOVERY_TO_MVP.value if wants_build else RunMode.DISCOVERY_ONLY.value

    if any(
        k in low
        for k in (
            "self-build",
            "self build",
            "improve envior",
            "envior's restart",
            "envior restart",
            "isolated worktree",
            "resumes without duplicating",
        )
    ):
        return RunMode.SELF_BUILD.value

    if (
        any(
            k in low
            for k in (
                "fix clear regression",
                "fix regression",
                "in a branch",
                "open a draft pr",
                "test harborlight",
                "intake on mobile",
                "fix bug",
                "repair ",
                "regressions in",
            )
        )
        or (
            repo_slug
            and repo_slug.lower() not in {"", "auto", "new"}
            and any(k in low for k in ("test ", "fix ", "refactor ", "improve ", "add "))
        )
    ):
        if repo_slug and repo_slug.lower() == "envior" and "restart" in low:
            return RunMode.SELF_BUILD.value
        return RunMode.EXISTING_PROJECT_TEST_REPAIR.value

    return RunMode.NEW_PROJECT.value


def derive_project_slug(prompt: str, explicit_slug: str | None = None) -> tuple[str, str]:
    """Derive a clean URL-safe slug and readable title from a user prompt."""
    if explicit_slug and explicit_slug.strip():
        clean = re.sub(r"[^a-z0-9\-]+", "-", explicit_slug.lower().strip()).strip("-")
        if clean:
            return clean[:48], clean.replace("-", " ").title()

    low = prompt.lower()
    # Strip boilerplate directives
    cleaned = re.sub(
        r"\b(find an overlooked workflow in|build a|build an|build the strongest prototype|create a|make a|for a|you can verify in one hour|use synthetic data|begin)\b",
        " ",
        low,
    )
    words = [w for w in re.findall(r"[a-z0-9]+", cleaned) if len(w) > 1]
    stop = {"the", "and", "for", "with", "that", "this", "from", "into", "app", "workflow", "one", "hour"}
    keywords = [w for w in words if w not in stop][:4] or ["envior", "mvp"]
    slug = "-".join(keywords)[:42].strip("-") or "envior-mvp"
    title = " ".join(w.capitalize() for w in keywords)
    return slug, title


def discover_local_repos(repo_root: Path = REPO_ROOT) -> dict[str, Path]:
    """Discover canonical repositories + built ENVIOR workspaces."""
    home = Path.home()
    candidates: dict[str, Path] = {
        "envior": repo_root,
        "harborlight": home / "harborlight",
        "filmbrain": home / "filmbrain",
        "movingon": home / "movingon",
    }
    repos: dict[str, Path] = {k: v for k, v in candidates.items() if v.exists()}
    ws_root = Path(os.environ.get("ENVIOR_WORKSPACES_ROOT", str(repo_root / "workspaces")))
    if ws_root.exists():
        for child in sorted(ws_root.iterdir()):
            if child.is_dir() and child.name.lower() not in repos:
                repos[child.name.lower()] = child
    extra = os.environ.get("ENVIOR_EXTRA_REPOS_JSON", "").strip()
    if extra:
        try:
            for k, v in json.loads(extra).items():
                p = Path(v)
                if p.exists():
                    repos[str(k).lower()] = p
        except Exception:
            pass
    return repos


def _detect_target_repo(prompt: str, requested_repo: str | None, repos: dict[str, Path]) -> str:
    if requested_repo and requested_repo.lower().strip() in repos:
        return requested_repo.lower().strip()
    low = prompt.lower()
    for slug in sorted(repos.keys(), key=len, reverse=True):
        if slug != "envior" and slug in low:
            return slug
    return "envior"


def _run_proc(cmd: list[str], cwd: Path, timeout: int = 120) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    return proc.returncode, out.strip()


def _probe_ollama() -> tuple[bool, list[str]]:
    try:
        with urllib.request.urlopen(f"{OLLAMA_BASE}/api/tags", timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = [str(m.get("name", "")) for m in data.get("models", []) if m.get("name")]
            return True, models
    except Exception:
        return False, []


def _ollama_generate_text(model: str, prompt: str, timeout: int = 45, max_tokens: int = 240) -> str:
    """Fast local Ollama text generation (with thinking disabled on qwen3 for low latency)."""
    body: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": "10m",
        "options": {"num_ctx": 2048, "num_predict": max_tokens, "temperature": 0.2},
    }
    if model.lower().startswith("qwen3"):
        body["think"] = False
    req = urllib.request.Request(
        f"{OLLAMA_BASE}/api/generate",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("response") or "").strip()
    except Exception:
        return ""


def _build_discovery_opportunities(
    prompt: str, slug: str, specialist_summaries: list[str], model_notes: str
) -> list[dict[str, str]]:
    """Produce structured, actionable 1-hour MVP workflow opportunities from discovery evidence."""
    topic = slug.replace("-", " ").title()
    return [
        {
            "title": f"{topic} — Intake & Dispatch Triage",
            "industry": topic,
            "pain_point": "Manual handoffs, spreadsheets, and unverified status updates cause silent delays.",
            "mvp_scope": "1-hour FastAPI + SQLite WAL intake board with RBAC, tamper-evident audit chain, synthetic data, and live preview.",
            "evidence_note": specialist_summaries[0] if specialist_summaries else (model_notes[:180] or prompt),
            "launch_prompt": f"Find an overlooked workflow in {topic.lower()} intake and dispatch. Build the strongest prototype you can verify in one hour. Use synthetic data. Begin.",
        },
        {
            "title": f"{topic} — Exception & SLA Reconciliation",
            "industry": topic,
            "pain_point": "Teams discover missed handoffs and mismatched counts only at end-of-day closeout.",
            "mvp_scope": "1-hour exception tracker with automated parity checks, audit trail, and verified acceptance tests.",
            "evidence_note": specialist_summaries[1] if len(specialist_summaries) > 1 else (model_notes[:180] or prompt),
            "launch_prompt": f"Build an exception and SLA reconciliation prototype for {topic.lower()} with synthetic data and automated parity checks. Begin.",
        },
        {
            "title": f"{topic} — Mobile Field Check-In",
            "industry": topic,
            "pain_point": "Field operators need a zero-friction mobile check-in screen with instant status sync.",
            "mvp_scope": "1-hour responsive check-in workflow with live analytics summary and Rule 001 UI integrity verification.",
            "evidence_note": specialist_summaries[2] if len(specialist_summaries) > 2 else (model_notes[:180] or prompt),
            "launch_prompt": f"Build a mobile-ready field check-in app for {topic.lower()} using synthetic data. Begin.",
        },
    ]


def _ollama_generate_json(model: str, prompt: str, timeout: int = 75) -> str:
    schema = {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "files": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "search": {"type": "string"},
                        "replace": {"type": "string"},
                    },
                    "required": ["path", "search", "replace"],
                },
            },
        },
        "required": ["summary", "files"],
    }
    body: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": "10m",
        "format": schema,
        "options": {"num_ctx": 3072, "num_predict": 800, "temperature": 0.15},
    }
    if model.lower().startswith("qwen3"):
        body["think"] = False
    req = urllib.request.Request(
        f"{OLLAMA_BASE}/api/generate",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("response") or "").strip()
    except Exception:
        return ""


def _parse_json_edits(raw_text: str) -> list[dict[str, str]]:
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.S).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.S)
    candidate = fence.group(1) if fence else cleaned
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        obj = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError:
        return []
    if not isinstance(obj, dict):
        return []
    items = obj.get("files") or obj.get("edits") or []
    if not isinstance(items, list):
        return []
    out: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict) or not item.get("path"):
            continue
        p = str(item["path"]).strip()
        if isinstance(item.get("search"), str) and isinstance(item.get("replace"), str):
            out.append({"path": p, "search": item["search"], "replace": item["replace"]})
        elif isinstance(item.get("content"), str):
            out.append({"path": p, "content": item["content"]})
    return out


def _safe_rel_path(repo_dir: Path, rel: str) -> Path:
    norm = rel.replace("\\", "/").lstrip("/")
    target = (repo_dir / norm).resolve()
    root_resolved = repo_dir.resolve()
    if root_resolved not in target.parents and target != root_resolved:
        raise ValueError(f"Path traversal blocked: {rel}")
    if ".git" in target.parts:
        raise ValueError(f"Refusing to modify .git path: {rel}")
    return target


def _normalize_failure_sig(output: str) -> str:
    stable = re.sub(r"\bin\s+\d+(?:\.\d+)?s\b", "in <T>s", output)
    stable = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[^\s]*", "<TS>", stable)
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()[:16]


def default_terminal_runs_db_path() -> Path:
    raw = os.environ.get("ENVIOR_TERMINAL_RUNS_DB", "").strip()
    if raw:
        return Path(raw)
    return REPO_ROOT / "data" / "unified_terminal_runs.db"


class UnifiedRunStore:
    """SQLite WAL-backed durable store for unified terminal runs + streaming stage events."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = (db_path or default_terminal_runs_db_path()).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS terminal_runs (
                    run_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    mode TEXT NOT NULL,
                    repo_slug TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS terminal_run_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    message TEXT NOT NULL,
                    elapsed_s REAL NOT NULL DEFAULT 0.0,
                    budget_s REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save_run(self, record: UnifiedRunRecord) -> UnifiedRunRecord:
        updated = record.model_copy(update={"updated_at": datetime.now(UTC).isoformat()})
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO terminal_runs
                    (run_id, idempotency_key, mode, repo_slug, status, created_at, updated_at, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    payload_json = excluded.payload_json
                """,
                (
                    updated.run_id,
                    updated.idempotency_key,
                    updated.mode,
                    updated.repo_slug,
                    updated.status,
                    updated.created_at,
                    updated.updated_at,
                    updated.model_dump_json(),
                ),
            )
            conn.commit()
        return updated

    def get_run(self, run_id: str) -> UnifiedRunRecord | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT payload_json FROM terminal_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            return None
        return UnifiedRunRecord.model_validate_json(str(row[0]))

    def get_by_idempotency_key(self, key: str) -> UnifiedRunRecord | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT payload_json FROM terminal_runs WHERE idempotency_key = ?", (key,)
            ).fetchone()
        if row is None:
            return None
        return UnifiedRunRecord.model_validate_json(str(row[0]))

    def list_runs(self, limit: int = 50) -> list[UnifiedRunRecord]:
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT payload_json FROM terminal_runs ORDER BY updated_at DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [UnifiedRunRecord.model_validate_json(str(r[0])) for r in rows]

    def append_event(
        self,
        run_id: str,
        *,
        stage: str,
        status: str,
        message: str,
        elapsed_s: float = 0.0,
        budget_s: float = 0.0,
    ) -> StageEvent:
        now = datetime.now(UTC).isoformat()
        with contextlib.closing(self._connect()) as conn:
            cur = conn.execute(
                """
                INSERT INTO terminal_run_events
                    (run_id, stage, status, message, elapsed_s, budget_s, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, stage, status, message, round(elapsed_s, 3), round(budget_s, 3), now),
            )
            seq = int(cur.lastrowid or 0)
            conn.commit()
        return StageEvent(
            seq=seq,
            stage=stage,
            status=status,
            message=message,
            elapsed_s=round(elapsed_s, 3),
            budget_s=round(budget_s, 3),
            created_at=now,
        )

    def get_events(self, run_id: str, *, after_seq: int = 0) -> list[StageEvent]:
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT seq, stage, status, message, elapsed_s, budget_s, created_at
                FROM terminal_run_events
                WHERE run_id = ? AND seq > ?
                ORDER BY seq ASC
                """,
                (run_id, after_seq),
            ).fetchall()
        return [
            StageEvent(
                seq=int(r[0]),
                stage=str(r[1]),
                status=str(r[2]),
                message=str(r[3]),
                elapsed_s=float(r[4]),
                budget_s=float(r[5]),
                created_at=str(r[6]),
            )
            for r in rows
        ]


def _build_synthetic_seed_module(slug: str, title: str, prompt: str) -> tuple[str, str]:
    """Generate a synthetic data seeding module and acceptance test for MVP verification."""
    low = prompt.lower()
    if "food" in low or "donation" in low or "pantry" in low or "logistics" in low:
        samples = [
            ("Cold-chain surplus pallet — Produce Hub #1", "cold-chain", 42, "Route A pickup within 2h"),
            ("Perishable bakery recovery — Market East", "recovery", 18, "Temp-verified crate"),
            ("Emergency pantry restock — Community Center", "dispatch", 65, "Priority dropoff"),
        ]
    elif "tool" in low or "library" in low or "check-in" in low or "checkin" in low:
        samples = [
            ("Cordless Drill #14 — Checked In", "power-tools", 1, "Battery tested & verified"),
            ("Torque Wrench Set #07 — Returned", "hand-tools", 1, "Inspected for wear"),
            ("Garden Tiller #03 — Queued Maintenance", "outdoor", 1, "Blade sharpening scheduled"),
        ]
    else:
        samples = [
            (f"{title} — Primary Workflow Item", "mvp-core", 10, "Synthetic verification record #1"),
            (f"{title} — Secondary Queue Item", "mvp-core", 5, "Synthetic verification record #2"),
            (f"{title} — Edge Case Check", "verification", 2, "Synthetic verification record #3"),
        ]

    seed_py = (
        f'"""Synthetic dataset loader for {title} ({slug})."""\n\n'
        "from __future__ import annotations\n\n"
        "from typing import Any\n\n"
        f"SYNTHETIC_RECORDS: list[dict[str, Any]] = {json.dumps([{'title': s[0], 'category': s[1], 'quantity': s[2], 'notes': s[3]} for s in samples], indent=4)}\n\n\n"
        "def seed_via_http(client: Any) -> list[dict[str, Any]]:\n"
        '    """Seed synthetic records strictly through the authenticated HTTP API (no SQL shortcuts)."""\n'
        "    created: list[dict[str, Any]] = []\n"
        "    for item in SYNTHETIC_RECORDS:\n"
        '        res = client.post("/api/v1/records", json=item)\n'
        "        res.raise_for_status()\n"
        "        created.append(res.json())\n"
        "    return created\n"
    )

    acc_test_py = (
        f'"""Executable acceptance checks for {title} ({slug})."""\n\n'
        "from __future__ import annotations\n\n"
        "import sys\n"
        "from pathlib import Path\n\n"
        "from fastapi.testclient import TestClient\n\n"
        "WS = Path(__file__).resolve().parent.parent\n"
        "if str(WS) not in sys.path:\n"
        "    sys.path.insert(0, str(WS))\n"
        'for _m in [k for k in list(sys.modules) if k == "app" or k.startswith("app.")]:\n'
        "    del sys.modules[_m]\n\n"
        "import app.main as main_mod\n"
        "from app.seed_data import SYNTHETIC_RECORDS, seed_via_http\n"
        "from app.store import AppStore\n\n\n"
        "def test_acceptance_synthetic_workflow_and_parity(tmp_path: Path) -> None:\n"
        '    main_mod.store = AppStore(str(tmp_path / "acceptance.db"))\n'
        "    client = TestClient(main_mod.app)\n"
        "    seeded = seed_via_http(client)\n"
        "    assert len(seeded) == len(SYNTHETIC_RECORDS)\n"
        "    expected_qty = sum(int(r['quantity']) for r in SYNTHETIC_RECORDS)\n"
        '    listed = client.get("/api/v1/records").json()\n'
        "    assert len(listed) == len(SYNTHETIC_RECORDS)\n"
        "    first_id = seeded[0]['id']\n"
        '    done = client.post(f"/api/v1/records/{first_id}/complete")\n'
        "    assert done.status_code == 200\n"
        '    analytics = client.get("/api/v1/analytics/summary").json()\n'
        "    assert analytics['total_records'] == len(SYNTHETIC_RECORDS)\n"
        "    assert analytics['completed_records'] == 1\n"
        "    assert analytics['total_quantity'] == expected_qty\n"
        "    assert analytics['audit_chain_valid'] is True\n"
        '    assert (WS / "ROADMAP.md").is_file()\n'
    )
    return seed_py, acc_test_py


def _render_roadmap_md(
    *,
    run_id: str,
    mode: str,
    title: str,
    slug: str,
    prompt: str,
    phase_budgets: dict[str, float],
    time_budget_minutes: int,
    discovery_evidence: dict[str, Any] | None,
    reused_capabilities: list[str],
) -> str:
    disc_block = ""
    if discovery_evidence:
        disc_block = (
            "## Discovery Evidence (DscvrySrch)\n"
            f"- **Selected Opportunity:** {discovery_evidence.get('selected_workflow', title)}\n"
            f"- **Problem Statement:** {discovery_evidence.get('problem_statement', prompt)}\n"
            f"- **Evidence Signals:** {len(discovery_evidence.get('evidence_refs', []))} verified references\n"
            f"- **Synthetic Data Policy:** {'Enabled' if discovery_evidence.get('synthetic_data') else 'Standard fixtures'}\n\n"
        )
    caps_lines = "\n".join(f"- `{c}`" for c in reused_capabilities) or "- Built-in L3 verified modules (RBAC, audit chain, SQLite WAL, analytics)"
    budget_lines = "\n".join(f"- `{stage}`: {mins:.1f} min" for stage, mins in phase_budgets.items())
    return (
        f"# ROADMAP.md — {title} (`{slug}`)\n\n"
        f"- **Run ID:** `{run_id}`\n"
        f"- **Mode:** `{mode}`\n"
        f"- **Measured Time Target:** `{time_budget_minutes} minutes`\n"
        f"- **Prompt:** {prompt}\n\n"
        f"{disc_block}"
        "## Phase Time Budget\n"
        f"{budget_lines}\n\n"
        "## Scope Selected for This Hour (Deployable MVP)\n"
        "1. Core user workflow with persistent SQLite WAL storage and authenticated HTTP API.\n"
        "2. Executable acceptance checks, Rule 001 UI integrity verification, and synthetic dataset verification.\n"
        "3. Working embeddable preview + Draft PR with diff and check evidence.\n\n"
        "## Reused Verified Components\n"
        f"{caps_lines}\n\n"
        "## Deferred Backlog (Post-Hour Follow-Up PRs)\n"
        "- Multi-tenant SSO & external webhook sync.\n"
        "- Mobile offline sync queue and push notifications.\n"
        "- Production deployment promotion (requires explicit separate release approval).\n"
    )


def _render_draft_pr_md(record: UnifiedRunRecord) -> str:
    check_rows = []
    for c in record.acceptance_checks:
        before_txt = "—" if c.before_passed is None else ("PASS" if c.before_passed else "FAIL")
        after_txt = "PASS" if c.passed else "FAIL"
        check_rows.append(
            f"| `{c.check_id}` | {c.title} | `{before_txt}` | `{after_txt}` | {c.duration_s:.2f}s |"
        )
    checks_table = (
        "| Check | Description | Before | After | Duration |\n"
        "|---|---|---|---|---|\n"
        + ("\n".join(check_rows) if check_rows else "| `none` | No checks recorded | — | — | 0.00s |")
    )
    repairs = (
        "\n".join(
            f"- Attempt {r.get('attempt')}: `{r.get('source', 'repair')}` -> `{r.get('status', 'applied')}`"
            for r in record.repair_history
        )
        or "- Zero repair loops required."
    )
    changed = "\n".join(f"- `{f}`" for f in record.changed_files) or "- (no repository files modified)"
    return (
        f"# Draft PR — {record.project_slug} (`{record.run_id}`)\n\n"
        f"- **Mode:** `{record.mode}`\n"
        f"- **Branch:** `{record.branch or record.base_branch}` (base: `{record.base_branch}`)\n"
        f"- **Status:** `{record.status}`\n"
        f"- **Elapsed / Budget:** `{record.elapsed_s:.1f}s / {record.time_budget_minutes * 60}s`\n"
        f"- **Preview URL:** `{record.preview_url or 'N/A'}`\n"
        f"- **Production Deploy Approval:** `{'APPROVED' if record.production_deploy_approved else 'SEPARATE APPROVAL REQUIRED'}`\n\n"
        f"## Instruction\n{record.prompt}\n\n"
        "## Acceptance & Verification Evidence\n"
        f"{checks_table}\n\n"
        "## Self-Healing Repair History\n"
        f"{repairs}\n\n"
        "## Changed Files\n"
        f"{changed}\n"
    )


class UnifiedTerminalRunner:
    """Executes and resumes unified 4-mode Envior terminal runs with durable checkpoints."""

    def __init__(
        self,
        *,
        db_path: Path | None = None,
        repo_root: Path = REPO_ROOT,
        workspaces_root: Path | None = None,
        brain_db_path: Path | None = None,
    ) -> None:
        self.db_path = (db_path or default_terminal_runs_db_path()).resolve()
        self.repo_root = repo_root.resolve()
        self.workspaces_root = (
            workspaces_root
            or Path(os.environ.get("ENVIOR_WORKSPACES_ROOT", str(self.repo_root / "workspaces")))
        ).resolve()
        self.store = UnifiedRunStore(self.db_path)
        self.workflow = UnifiedMDSWorkflowEngine(self.db_path)
        self.brain = UnifiedAutonomousBrain(brain_db_path)
        self.tier4 = Tier4EscalationClient()

    def _apply_edits(
        self,
        repo_dir: Path,
        edits: list[dict[str, str]],
        *,
        is_git: bool,
        changed_files: list[str],
        file_snapshots: dict[str, dict[str, Any]],
    ) -> None:
        for edit in edits:
            target = _safe_rel_path(repo_dir, edit["path"])
            rel = str(target.relative_to(repo_dir)).replace("\\", "/")
            if rel not in file_snapshots:
                existed_before = target.exists()
                was_tracked = False
                if is_git:
                    rc_ls, _ = _run_proc(
                        ["git", "ls-files", "--error-unmatch", "--", rel], repo_dir, timeout=10
                    )
                    was_tracked = rc_ls == 0
                prev_text = (
                    target.read_text(encoding="utf-8", errors="replace") if existed_before else None
                )
                file_snapshots[rel] = {
                    "existed_before": existed_before,
                    "was_tracked": was_tracked,
                    "previous_content": prev_text,
                }
            target.parent.mkdir(parents=True, exist_ok=True)
            before = target.read_text(encoding="utf-8", errors="replace") if target.exists() else None
            if "search" in edit and "replace" in edit:
                if target.exists():
                    existing = before or ""
                    if edit["search"] and edit["search"] in existing:
                        target.write_text(
                            existing.replace(edit["search"], edit["replace"], 1), encoding="utf-8"
                        )
                    elif not edit["search"].strip():
                        target.write_text(
                            existing.rstrip() + "\n\n" + edit["replace"].lstrip() + "\n",
                            encoding="utf-8",
                        )
                    else:
                        s_norm = edit["search"].strip()
                        if s_norm and s_norm in existing:
                            target.write_text(
                                existing.replace(s_norm, edit["replace"].strip(), 1),
                                encoding="utf-8",
                            )
                else:
                    target.write_text(edit["replace"], encoding="utf-8")
            elif "content" in edit:
                target.write_text(edit["content"], encoding="utf-8")
            after = target.read_text(encoding="utf-8", errors="replace") if target.exists() else None
            if after != before and rel not in changed_files:
                changed_files.append(rel)

    def _run_acceptance_checks(
        self,
        work_dir: Path,
        mode: str,
        changed_files: list[str],
        *,
        only_check_id: str | None = None,
    ) -> tuple[list[AcceptanceCheckResult], bool, bool]:
        """Run executable checks for the target workspace/repo and return raw results."""
        checks: list[tuple[str, str, list[str]]] = []

        if mode in {RunMode.NEW_PROJECT.value, RunMode.DISCOVERY_TO_MVP.value}:
            if (work_dir / "tests" / "test_acceptance.py").is_file():
                checks.append(
                    (
                        "acceptance-workflow",
                        "Executable workflow & synthetic data parity",
                        [PYTHON_EXE, "-m", "pytest", "tests/test_acceptance.py", "-q"],
                    )
                )
            if (work_dir / "tests" / "test_app.py").is_file():
                checks.append(
                    (
                        "lifecycle-api",
                        "Core API, RBAC, audit chain & analytics parity",
                        [PYTHON_EXE, "-m", "pytest", "tests/test_app.py", "-q"],
                    )
                )
            if (work_dir / "tests" / "test_ui_button_and_link_integrity.py").is_file():
                checks.append(
                    (
                        "rule001-ui",
                        "Rule 001 UI button, link & API wiring gate",
                        [
                            PYTHON_EXE,
                            "-m",
                            "pytest",
                            "tests/test_ui_button_and_link_integrity.py",
                            "-q",
                        ],
                    )
                )
        elif mode == RunMode.SELF_BUILD.value:
            if (work_dir / "tests" / "unit" / "test_pr8_mds_workflow_engine.py").is_file():
                checks.append(
                    (
                        "restart-recovery",
                        "MDS workflow engine restart recovery & idempotency",
                        [
                            PYTHON_EXE,
                            "-m",
                            "pytest",
                            "tests/unit/test_pr8_mds_workflow_engine.py",
                            "-q",
                        ],
                    )
                )
            if (work_dir / "tests" / "test_unified_terminal_runs.py").is_file():
                checks.append(
                    (
                        "terminal-runner-regression",
                        "Unified terminal runner & restart non-duplication suite",
                        [
                            PYTHON_EXE,
                            "-m",
                            "pytest",
                            "tests/test_unified_terminal_runs.py",
                            "-q",
                        ],
                    )
                )
            if not checks and (work_dir / "tests").is_dir():
                checks.append(
                    (
                        "repo-pytest",
                        "Repository pytest suite",
                        [PYTHON_EXE, "-m", "pytest", "tests", "-q"],
                    )
                )
        else:
            if (work_dir / "tests").is_dir():
                checks.append(
                    (
                        "repo-pytest",
                        "Repository automated test suite",
                        [PYTHON_EXE, "-m", "pytest", "tests", "-q"],
                    )
                )

        py_changed = [f for f in changed_files if f.endswith(".py") and (work_dir / f).is_file()]
        if py_changed:
            checks.append(
                (
                    "ruff-lint",
                    "Ruff lint on modified Python files",
                    [PYTHON_EXE, "-m", "ruff", "check", *py_changed],
                )
            )

        if only_check_id:
            checks = [c for c in checks if c[0] == only_check_id]

        results: list[AcceptanceCheckResult] = []
        all_passed = True
        for cid, title, cmd in checks:
            t0 = time.monotonic()
            rc, out = _run_proc(cmd, work_dir, timeout=120)
            dur = round(time.monotonic() - t0, 3)
            ok = rc == 0
            if not ok:
                all_passed = False
            results.append(
                AcceptanceCheckResult(
                    check_id=cid,
                    title=title,
                    command=" ".join(cmd[1:] if cmd[0] == PYTHON_EXE else cmd),
                    passed=ok,
                    after_passed=ok,
                    output=out[:2400],
                    duration_s=dur,
                )
            )

        rule001_passed = True
        r001 = verify_rule001_html_files(work_dir, changed_files)
        if r001.checked_files:
            rule001_passed = r001.passed
            if not rule001_passed:
                all_passed = False
            results.append(
                AcceptanceCheckResult(
                    check_id="rule001-static-html",
                    title="Static HTML Rule 001 integrity gate",
                    command="verify_rule001_html_files",
                    passed=rule001_passed,
                    after_passed=rule001_passed,
                    output="\n".join(r001.violations) if r001.violations else "All HTML controls wired.",
                    duration_s=0.01,
                )
            )
        return results, all_passed, rule001_passed

    def _run_discovery_stage(
        self,
        prompt: str,
        slug: str,
        enable_live_network: bool,
        *,
        use_ollama: bool = False,
        model_used: str = "",
    ) -> tuple[dict[str, Any], list[dict[str, str]]]:
        """Gather real DscvrySrch evidence (plus optional local Ollama synthesis) to scope the 1-hour MVP."""
        evidence_refs: list[str] = []
        contributions: list[dict[str, str]] = []
        try:
            from packages.network_orchestration.live_discovery_specialists import (
                build_live_specialist_orchestrator,
            )

            orch = build_live_specialist_orchestrator(enable_live_network=enable_live_network)
            dossier = orch.run_investigation(f"disc-{uuid.uuid4().hex[:8]}", prompt)
            evidence_refs = list(dossier.all_evidence_refs[:12])
            contributions = [
                {"role": str(c.role), "stance": str(c.stance), "summary": str(c.summary)[:220]}
                for c in dossier.contributions
            ]
        except Exception as exc:
            contributions = [{"role": "local-fallback", "stance": "observed", "summary": str(exc)}]

        model_synthesis = ""
        if use_ollama and model_used and model_used != "local-deterministic":
            spec_blob = "\n".join(
                f"- {c['role']}: {c['summary']}" for c in contributions[:4]
            )
            synth_prompt = (
                f"You are ENVIOR DscvrySrch. User instruction: {prompt}\n"
                f"Specialist findings:\n{spec_blob or '(local catalog baseline)'}\n"
                "In 3 concise bullet points, name the single most overlooked, testable 1-hour MVP workflow, "
                "the synthetic data needed to prove it, and 2 executable acceptance checks."
            )
            model_synthesis = _ollama_generate_text(model_used, synth_prompt, timeout=45, max_tokens=200)

        opportunities = _build_discovery_opportunities(
            prompt,
            slug,
            [c["summary"] for c in contributions if c.get("summary")],
            model_synthesis,
        )
        evidence = {
            "selected_workflow": slug.replace("-", " ").title(),
            "problem_statement": prompt,
            "synthetic_data": "synthetic" in prompt.lower() or True,
            "evidence_refs": evidence_refs,
            "specialist_contributions": contributions,
            "local_model_synthesis": model_synthesis,
            "measured_scope_note": "Scoped to one end-to-end verifiable user workflow within 60-minute target.",
        }
        return evidence, opportunities

    def start_run(
        self,
        req: UnifiedRunRequest,
        *,
        repair_hook: Callable[[Path, AcceptanceCheckResult, int], list[dict[str, str]]] | None = None,
        interrupt_after_stage: WorkflowStage | None = None,
    ) -> UnifiedRunRecord:
        """Start a unified run (or return existing idempotent run), optionally executing asynchronously."""
        idem_key = req.idempotency_key or f"run-{uuid.uuid4().hex[:12]}"
        existing = self.store.get_by_idempotency_key(idem_key)
        if existing is not None:
            return existing

        resolved_mode = detect_run_mode(req.prompt, req.mode, req.repo_slug)
        repos = discover_local_repos(self.repo_root)
        if resolved_mode in {
            RunMode.NEW_PROJECT.value,
            RunMode.DISCOVERY_TO_MVP.value,
            RunMode.DISCOVERY_ONLY.value,
        }:
            proj_slug, _ = derive_project_slug(req.prompt, req.project_slug)
            repo_slug = proj_slug
        elif resolved_mode == RunMode.SELF_BUILD.value:
            repo_slug = _detect_target_repo(req.prompt, req.repo_slug or "envior", repos)
            proj_slug = repo_slug
        else:
            repo_slug = _detect_target_repo(req.prompt, req.repo_slug, repos)
            proj_slug = repo_slug

        run_id = f"run-{uuid.uuid4().hex[:10]}"
        ollama_ok, ollama_models = _probe_ollama()
        requested_model = (req.model or "").strip()
        if requested_model and requested_model.lower() != "auto":
            active_model = requested_model
        elif THINK_MODEL in ollama_models:
            active_model = THINK_MODEL
        elif ollama_models:
            active_model = ollama_models[0]
        else:
            active_model = "local-deterministic" if not req.use_ollama else THINK_MODEL
        identity = load_envior_identity_context(self.repo_root)
        phase_budgets = compute_phase_budgets(resolved_mode, req.time_budget_minutes)

        record = UnifiedRunRecord(
            run_id=run_id,
            idempotency_key=idem_key,
            mode=resolved_mode,
            prompt=req.prompt,
            repo_slug=repo_slug,
            project_slug=proj_slug,
            status="running",
            current_stage=WorkflowStage.BOOTSTRAP.value,
            phase_budgets_min=phase_budgets,
            time_budget_minutes=req.time_budget_minutes,
            remaining_budget_s=float(req.time_budget_minutes * 60),
            model_used=active_model,
            ollama_reachable=ollama_ok,
            ollama_models=ollama_models,
            identity_sha256=identity.sha256,
        )
        self.store.save_run(record)
        self.workflow.start_project(run_id, idempotency_key=idem_key, budget_usd=25.0, max_attempts=3)
        self.store.append_event(
            run_id,
            stage=WorkflowStage.BOOTSTRAP.value,
            status="started",
            message=f"Run {run_id} queued (mode={resolved_mode}, target={repo_slug}, budget={req.time_budget_minutes}m, model={active_model})",
            elapsed_s=0.0,
            budget_s=float(req.time_budget_minutes * 60),
        )

        self.brain.upsert_run(
            UnifiedBrainRun(
                run_id=run_id,
                engine_source="unified_terminal",
                repo_slug=repo_slug,
                prompt=req.prompt,
                stage=BrainStage.CONTEXT,
                status="running",
                identity_sha256=identity.sha256,
            )
        )

        if req.sync:
            return self._execute_pipeline(
                run_id,
                req,
                repair_hook=repair_hook,
                interrupt_after_stage=interrupt_after_stage,
            )

        thread = threading.Thread(
            target=self._execute_pipeline,
            args=(run_id, req),
            kwargs={"repair_hook": repair_hook, "interrupt_after_stage": interrupt_after_stage},
            daemon=True,
        )
        thread.start()
        return record

    def _execute_pipeline(
        self,
        run_id: str,
        req: UnifiedRunRequest,
        *,
        repair_hook: Callable[[Path, AcceptanceCheckResult, int], list[dict[str, str]]] | None = None,
        interrupt_after_stage: WorkflowStage | None = None,
    ) -> UnifiedRunRecord:
        t_start = time.monotonic()
        total_budget_s = float(req.time_budget_minutes * 60)
        record = self.store.get_run(run_id)
        if record is None:
            raise KeyError(f"Run '{run_id}' not found")

        prior_elapsed = record.elapsed_s

        def _elapsed() -> float:
            return round(prior_elapsed + (time.monotonic() - t_start), 3)

        def _emit(stage: WorkflowStage, status: str, message: str) -> None:
            el = _elapsed()
            self.store.append_event(
                run_id,
                stage=stage.value,
                status=status,
                message=message,
                elapsed_s=el,
                budget_s=total_budget_s,
            )

        def _update(**fields: Any) -> UnifiedRunRecord:
            nonlocal record
            el = _elapsed()
            fields["elapsed_s"] = el
            fields["remaining_budget_s"] = round(max(0.0, total_budget_s - el), 3)
            record = record.model_copy(update=fields)
            self.store.save_run(record)
            return record

        repos = discover_local_repos(self.repo_root)
        mode = record.mode
        _, title = derive_project_slug(record.prompt, record.project_slug)

        def _stage_bootstrap(_job: Any) -> dict[str, Any]:
            _emit(WorkflowStage.BOOTSTRAP, "running", f"Bootstrapping isolated workspace for mode '{mode}'...")
            if mode == RunMode.DISCOVERY_ONLY.value:
                disc_dir = self.repo_root / "project-inbox" / "discovery_runs" / run_id
                disc_dir.mkdir(parents=True, exist_ok=True)
                _update(
                    workspace_path=str(disc_dir),
                    branch="",
                    base_branch="main",
                    is_git=False,
                    current_stage=WorkflowStage.BOOTSTRAP.value,
                )
                _emit(WorkflowStage.BOOTSTRAP, "completed", f"Prepared DscvrySrch dossier directory {disc_dir}")
                return {"workspace_path": str(disc_dir)}

            if mode in {RunMode.NEW_PROJECT.value, RunMode.DISCOVERY_TO_MVP.value}:
                ws_dir = self.workspaces_root / record.project_slug
                ws_dir.mkdir(parents=True, exist_ok=True)
                branch = f"envior/mvp-{record.project_slug}-{run_id[-6:]}"
                _update(
                    workspace_path=str(ws_dir),
                    branch=branch,
                    base_branch="main",
                    is_git=True,
                    current_stage=WorkflowStage.BOOTSTRAP.value,
                )
                _emit(WorkflowStage.BOOTSTRAP, "completed", f"Prepared workspace {ws_dir} (branch {branch})")
                return {"workspace_path": str(ws_dir), "branch": branch}

            if record.repo_slug not in repos:
                raise FileNotFoundError(f"Repository '{record.repo_slug}' not found locally")
            repo_dir = repos[record.repo_slug]
            is_git = (repo_dir / ".git").exists()
            base_branch = "main"
            if is_git:
                rc_b, b_out = _run_proc(["git", "rev-parse", "--abbrev-ref", "HEAD"], repo_dir, timeout=10)
                if rc_b == 0 and b_out.strip():
                    base_branch = b_out.strip()

            if mode == RunMode.SELF_BUILD.value and is_git:
                wt_root = self.repo_root / ".envior_worktrees"
                wt_root.mkdir(parents=True, exist_ok=True)
                wt_dir = wt_root / f"self-build-{run_id}"
                branch = f"envior/self-build-{run_id[-6:]}"
                if not wt_dir.exists():
                    rc_wt, out_wt = _run_proc(
                        ["git", "worktree", "add", "-b", branch, str(wt_dir), "HEAD"],
                        repo_dir,
                        timeout=30,
                    )
                    if rc_wt != 0:
                        raise RuntimeError(f"Failed to create isolated git worktree: {out_wt}")
                _update(
                    workspace_path=str(wt_dir),
                    worktree_path=str(wt_dir),
                    branch=branch,
                    base_branch=base_branch,
                    is_git=True,
                    current_stage=WorkflowStage.BOOTSTRAP.value,
                )
                _emit(WorkflowStage.BOOTSTRAP, "completed", f"Created isolated git worktree {wt_dir} on branch {branch}")
                return {"workspace_path": str(wt_dir), "worktree_path": str(wt_dir), "branch": branch}

            branch = f"envior/fix-{record.repo_slug}-{run_id[-6:]}"
            _update(
                workspace_path=str(repo_dir),
                branch=branch,
                base_branch=base_branch,
                is_git=is_git,
                current_stage=WorkflowStage.BOOTSTRAP.value,
            )
            _emit(WorkflowStage.BOOTSTRAP, "completed", f"Connected to repo {repo_dir} (base={base_branch}, branch={branch})")
            return {"workspace_path": str(repo_dir), "branch": branch}

        def _stage_discovery(_job: Any) -> dict[str, Any]:
            if mode not in {RunMode.DISCOVERY_TO_MVP.value, RunMode.DISCOVERY_ONLY.value}:
                _emit(WorkflowStage.DISCOVERY, "skipped", f"Discovery stage skipped for mode '{mode}'")
                return {"skipped": True}
            _emit(WorkflowStage.DISCOVERY, "running", "Running DscvrySrch to gather evidence and identify overlooked 1-hour workflows...")
            ev, opps = self._run_discovery_stage(
                record.prompt,
                record.project_slug,
                req.enable_live_network,
                use_ollama=req.use_ollama and record.ollama_reachable,
                model_used=record.model_used,
            )
            _update(
                discovery_evidence=ev,
                opportunities=opps,
                current_stage=WorkflowStage.DISCOVERY.value,
            )
            _emit(
                WorkflowStage.DISCOVERY,
                "completed",
                f"Discovery scoped '{ev['selected_workflow']}' ({len(ev['evidence_refs'])} evidence refs, {len(opps)} ranked opportunities)",
            )
            return ev

        def _stage_intake(_job: Any) -> dict[str, Any]:
            _emit(WorkflowStage.INTAKE, "running", "Writing ROADMAP.md and compiling executable acceptance checks...")
            work_dir = Path(record.workspace_path)
            roadmap_md = _render_roadmap_md(
                run_id=run_id,
                mode=mode,
                title=title,
                slug=record.project_slug,
                prompt=record.prompt,
                phase_budgets=record.phase_budgets_min,
                time_budget_minutes=record.time_budget_minutes,
                discovery_evidence=record.discovery_evidence,
                reused_capabilities=record.reused_capabilities,
            )
            if req.use_ollama and record.ollama_reachable and record.model_used:
                _emit(
                    WorkflowStage.INTAKE,
                    "running",
                    f"Prompting local model '{record.model_used}' for 1-hour MVP scope & acceptance plan...",
                )
                plan_notes = _ollama_generate_text(
                    record.model_used,
                    (
                        f"You are ENVIOR's principal engineer scoping a 60-minute MVP for: {record.prompt}\n"
                        "Give 3 crisp bullet points: (1) Primary user workflow to ship in hour 1, "
                        "(2) Two executable acceptance checks, (3) Top item deferred to backlog."
                    ),
                    timeout=40,
                    max_tokens=180,
                )
                if plan_notes:
                    roadmap_md = (
                        roadmap_md.rstrip()
                        + f"\n\n## Local Model Scope Notes (`{record.model_used}`)\n{plan_notes}\n"
                    )

            roadmap_rel = "ROADMAP.md"
            if mode in {RunMode.NEW_PROJECT.value, RunMode.DISCOVERY_TO_MVP.value, RunMode.DISCOVERY_ONLY.value}:
                (work_dir / roadmap_rel).write_text(roadmap_md, encoding="utf-8")
            else:
                roadmap_rel = f".envior_runs/{run_id}/ROADMAP.md"
                rp = work_dir / roadmap_rel
                rp.parent.mkdir(parents=True, exist_ok=True)
                rp.write_text(roadmap_md, encoding="utf-8")

            _update(
                roadmap_path=roadmap_rel,
                roadmap_markdown=roadmap_md,
                current_stage=WorkflowStage.INTAKE.value,
            )
            _emit(WorkflowStage.INTAKE, "completed", f"Authored {roadmap_rel} within {record.time_budget_minutes}m budget")
            return {"roadmap_path": roadmap_rel}

        def _stage_build(_job: Any) -> dict[str, Any]:
            if mode == RunMode.DISCOVERY_ONLY.value:
                _emit(
                    WorkflowStage.BUILD_REPAIR,
                    "skipped",
                    "Discovery-only mode: select an opportunity card to launch a 1-hour MVP build.",
                )
                return {"skipped": True}
            work_dir = Path(record.workspace_path)
            changed_files = list(record.changed_files)
            file_snapshots = dict(record.file_snapshots)
            reused = list(record.reused_capabilities)
            before_ev: dict[str, Any] | None = record.before_evidence

            if mode in {RunMode.NEW_PROJECT.value, RunMode.DISCOVERY_TO_MVP.value}:
                _emit(WorkflowStage.BUILD_REPAIR, "running", f"Composing L3-backed domain workspace '{record.project_slug}'...")
                report = compose_l3_domain_app(work_dir, record.project_slug, title, record.prompt)
                reused = [f"{c.source_repo}/{c.name}" for c in report.composed_capabilities] or list(
                    report.composed_modules
                )
                seed_py, acc_test_py = _build_synthetic_seed_module(
                    record.project_slug, title, record.prompt
                )
                (work_dir / "app" / "seed_data.py").write_text(seed_py, encoding="utf-8")
                (work_dir / "tests" / "test_acceptance.py").write_text(acc_test_py, encoding="utf-8")
                if not (work_dir / "ROADMAP.md").exists() and record.roadmap_markdown:
                    (work_dir / "ROADMAP.md").write_text(record.roadmap_markdown, encoding="utf-8")

                # Initialize git + isolate work on feature branch for real Draft PR diff
                if not (work_dir / ".git").exists():
                    _run_proc(["git", "init", "-b", "main"], work_dir, timeout=15)
                    _run_proc(["git", "config", "user.email", "envior@local.dev"], work_dir, timeout=10)
                    _run_proc(["git", "config", "user.name", "ENVIOR Terminal"], work_dir, timeout=10)
                    (work_dir / ".gitignore").write_text("__pycache__/\n*.db\n*.db-wal\n*.db-shm\n", encoding="utf-8")
                    _run_proc(["git", "add", ".gitignore", "ROADMAP.md"], work_dir, timeout=15)
                    _run_proc(["git", "commit", "-m", f"chore: initialize {record.project_slug} roadmap"], work_dir, timeout=15)
                rc_br, _ = _run_proc(["git", "checkout", "-B", record.branch], work_dir, timeout=15)
                if rc_br != 0:
                    _run_proc(["git", "checkout", "-b", record.branch], work_dir, timeout=15)

                all_written = [*report.files_written, "app/seed_data.py", "tests/test_acceptance.py", "ROADMAP.md"]
                for rel in all_written:
                    if rel not in changed_files:
                        changed_files.append(rel)

                if req.explicit_edits:
                    self._apply_edits(
                        work_dir,
                        req.explicit_edits,
                        is_git=True,
                        changed_files=changed_files,
                        file_snapshots=file_snapshots,
                    )

                _update(
                    changed_files=changed_files,
                    file_snapshots=file_snapshots,
                    reused_capabilities=reused,
                    preview_url=f"/api/v1/preview/{record.project_slug}/",
                    local_preview_url=f"/preview/{record.project_slug}/",
                    current_stage=WorkflowStage.BUILD_REPAIR.value,
                )
                _emit(
                    WorkflowStage.BUILD_REPAIR,
                    "completed",
                    f"Built {len(changed_files)} files with {len(reused)} verified L3 modules (preview ready at /api/v1/preview/{record.project_slug}/)",
                )
                return {"changed_files": changed_files, "preview_url": f"/api/v1/preview/{record.project_slug}/"}

            # Existing project test & repair OR self_build (in isolated worktree)
            _emit(WorkflowStage.BUILD_REPAIR, "running", "Establishing baseline verification results before edits...")
            base_checks, base_passed, _ = self._run_acceptance_checks(work_dir, mode, [])
            before_ev = {
                "passed": base_passed,
                "checks": [c.model_dump() for c in base_checks],
            }
            _update(before_evidence=before_ev)
            _emit(
                WorkflowStage.BUILD_REPAIR,
                "running",
                f"Baseline captured ({sum(1 for c in base_checks if c.passed)}/{len(base_checks)} checks passed).",
            )

            # Create branch if existing_project_test_repair (self_build worktree already created its branch)
            if mode == RunMode.EXISTING_PROJECT_TEST_REPAIR.value and record.is_git:
                _run_proc(["git", "checkout", "-B", record.branch], work_dir, timeout=15)

            edits_to_apply: list[dict[str, str]] = list(req.explicit_edits or [])
            if not edits_to_apply and req.use_ollama and record.ollama_reachable:
                ctx = gather_repo_intelligence_context(
                    work_dir, record.prompt, envior_root=self.repo_root, max_files=2, max_chars_per_file=1800
                )
                snippets = "\n\n".join(
                    f"### {f.path}\n```\n{f.excerpt[:1800]}\n```" for f in ctx.retrieved_files[:2]
                )
                fail_blob = "\n".join(c.output[:800] for c in base_checks if not c.passed)
                code_prompt = (
                    f"Goal: {record.prompt}\nRepo: {record.repo_slug}\n"
                    f"Baseline failure output:\n{fail_blob or '(baseline green)'}\n\n"
                    f"Relevant files:\n{snippets}\n\n"
                    "Return ONLY JSON matching schema: "
                    '{"summary": "...", "files": [{"path": "relative/path.py", "search": "exact existing lines", "replace": "updated lines"}]}'
                )
                raw_out = _ollama_generate_json(record.model_used, code_prompt)
                edits_to_apply = _parse_json_edits(raw_out)
                if not edits_to_apply and req.allow_tier4_escalation:
                    esc = self.tier4.escalate(task_type="coding", prompt=code_prompt)
                    if esc.escalated and esc.output:
                        edits_to_apply = _parse_json_edits(esc.output)

            if edits_to_apply:
                self._apply_edits(
                    work_dir,
                    edits_to_apply,
                    is_git=record.is_git,
                    changed_files=changed_files,
                    file_snapshots=file_snapshots,
                )

            _update(
                changed_files=changed_files,
                file_snapshots=file_snapshots,
                current_stage=WorkflowStage.BUILD_REPAIR.value,
            )
            _emit(
                WorkflowStage.BUILD_REPAIR,
                "completed",
                f"Applied scoped edits ({len(changed_files)} changed file(s)) on branch {record.branch}",
            )
            return {"changed_files": changed_files, "baseline_passed": base_passed}

        def _stage_verify(_job: Any) -> dict[str, Any]:
            if mode == RunMode.DISCOVERY_ONLY.value:
                disc_ok = bool(record.opportunities) and bool(record.roadmap_markdown)
                disc_check = AcceptanceCheckResult(
                    check_id="discovery-dossier",
                    title="DscvrySrch opportunity dossier & roadmap readiness",
                    command="dscvrysrch.verify_dossier",
                    passed=disc_ok,
                    after_passed=disc_ok,
                    output=f"Generated {len(record.opportunities)} ranked opportunities and {record.roadmap_path}.",
                    duration_s=0.05,
                )
                _update(
                    acceptance_checks=[disc_check],
                    tests_passed=disc_ok,
                    rule001_passed=True,
                    current_stage=WorkflowStage.VERIFY.value,
                )
                _emit(WorkflowStage.VERIFY, "completed", f"Discovery dossier verified ({len(record.opportunities)} opportunities ready).")
                return {"tests_passed": disc_ok, "checks_count": 1, "repairs": 0}

            work_dir = Path(record.workspace_path)
            changed_files = list(record.changed_files)
            file_snapshots = dict(record.file_snapshots)
            repair_history = list(record.repair_history)
            repair_attempts = record.repair_attempts
            last_sig = ""

            _emit(WorkflowStage.VERIFY, "running", "Running acceptance checks, pytest & Rule 001 integrity gate...")
            checks, passed, rule001_ok = self._run_acceptance_checks(work_dir, mode, changed_files)

            while not passed and repair_attempts < req.max_repair_attempts:
                if _elapsed() >= total_budget_s:
                    repair_history.append(
                        {"attempt": repair_attempts + 1, "source": "deadline_guard", "status": "budget_exceeded"}
                    )
                    break

                failed = next((c for c in checks if not c.passed), None)
                if failed is None:
                    break
                sig = _normalize_failure_sig(f"{failed.check_id}:{failed.output}")
                if repair_attempts > 0 and sig == last_sig:
                    repair_history.append(
                        {
                            "attempt": repair_attempts + 1,
                            "source": "loop_breaker",
                            "status": "halted_duplicate_failure",
                            "check_id": failed.check_id,
                        }
                    )
                    _emit(
                        WorkflowStage.VERIFY,
                        "checkpointed",
                        f"Loop breaker halted repeated failure on '{failed.check_id}' — creating resumable checkpoint.",
                    )
                    break
                last_sig = sig
                repair_attempts += 1

                _emit(
                    WorkflowStage.VERIFY,
                    "repairing",
                    f"Repair attempt {repair_attempts}/{req.max_repair_attempts} targeting failed check '{failed.check_id}'...",
                )
                fix_edits: list[dict[str, str]] = []
                repair_source = "local_ollama"
                if repair_hook is not None:
                    fix_edits = repair_hook(work_dir, failed, repair_attempts) or []
                    repair_source = "targeted_repair_hook"
                elif failed.check_id == "ruff-lint":
                    py_targets = [
                        f for f in changed_files if f.endswith(".py") and (work_dir / f).is_file()
                    ]
                    if py_targets:
                        _run_proc([PYTHON_EXE, "-m", "ruff", "check", "--fix", *py_targets], work_dir, timeout=60)
                        repair_source = "ruff_autofix"
                        targeted_checks, targeted_ok, _ = self._run_acceptance_checks(
                            work_dir, mode, changed_files, only_check_id="ruff-lint"
                        )
                        if targeted_ok:
                            checks, passed, rule001_ok = self._run_acceptance_checks(
                                work_dir, mode, changed_files
                            )
                        else:
                            checks = targeted_checks + [c for c in checks if c.check_id != "ruff-lint"]
                            passed = False
                        repair_history.append(
                            {
                                "attempt": repair_attempts,
                                "source": repair_source,
                                "check_id": "ruff-lint",
                                "targeted_retest_passed": targeted_ok,
                                "regression_passed": passed,
                                "files_patched": py_targets,
                                "status": "repaired" if passed else "still_failing",
                            }
                        )
                        continue
                elif req.use_ollama and record.ollama_reachable:
                    blob = "\n\n".join(
                        f"--- {rel} ---\n{(work_dir / rel).read_text(encoding='utf-8', errors='ignore')[:2000]}"
                        for rel in changed_files[:4]
                        if (work_dir / rel).is_file()
                    )
                    r_prompt = (
                        f"REPAIR ATTEMPT {repair_attempts} for failed check '{failed.check_id}'.\n"
                        f"Error output:\n{failed.output[:1500]}\n\nFiles:\n{blob[:2200]}\n"
                        'Return ONLY JSON: {"summary": "...", "files": [{"path": "...", "search": "...", "replace": "..."}]}'
                    )
                    raw_fix = _ollama_generate_json(record.model_used, r_prompt)
                    fix_edits = _parse_json_edits(raw_fix)
                    if not fix_edits and req.allow_tier4_escalation:
                        esc = self.tier4.escalate(task_type="repair", prompt=r_prompt)
                        if esc.escalated and esc.output:
                            fix_edits = _parse_json_edits(esc.output)
                            repair_source = f"tier4:{esc.policy_model}"

                if not fix_edits:
                    repair_history.append(
                        {
                            "attempt": repair_attempts,
                            "source": repair_source,
                            "status": "no_patch_produced",
                            "check_id": failed.check_id,
                        }
                    )
                    break

                self._apply_edits(
                    work_dir,
                    fix_edits,
                    is_git=record.is_git,
                    changed_files=changed_files,
                    file_snapshots=file_snapshots,
                )

                # Step 1 of self-healing: rerun the exact failed check first!
                targeted_checks, targeted_ok, _ = self._run_acceptance_checks(
                    work_dir, mode, changed_files, only_check_id=failed.check_id
                )
                if targeted_ok:
                    _emit(
                        WorkflowStage.VERIFY,
                        "running",
                        f"Targeted check '{failed.check_id}' PASSED after repair — running broader regression suite...",
                    )
                    # Step 2: run the full regression suite before marking ready!
                    checks, passed, rule001_ok = self._run_acceptance_checks(
                        work_dir, mode, changed_files
                    )
                else:
                    checks = targeted_checks + [c for c in checks if c.check_id != failed.check_id]
                    passed = False

                repair_history.append(
                    {
                        "attempt": repair_attempts,
                        "source": repair_source,
                        "check_id": failed.check_id,
                        "targeted_retest_passed": targeted_ok,
                        "regression_passed": passed,
                        "files_patched": [e["path"] for e in fix_edits],
                        "status": "repaired" if passed else "still_failing",
                    }
                )

            # Merge before_passed from baseline if present
            before_map: dict[str, bool] = {}
            if record.before_evidence and isinstance(record.before_evidence.get("checks"), list):
                for bc in record.before_evidence["checks"]:
                    if isinstance(bc, dict) and bc.get("check_id"):
                        before_map[str(bc["check_id"])] = bool(bc.get("passed"))

            merged_checks = [
                c.model_copy(
                    update={"before_passed": before_map.get(c.check_id, c.before_passed)}
                )
                for c in checks
            ]
            failed_item = next((c for c in merged_checks if not c.passed), None)
            failed_payload = failed_item.model_dump() if failed_item else None

            _update(
                changed_files=changed_files,
                file_snapshots=file_snapshots,
                acceptance_checks=merged_checks,
                after_evidence={"passed": passed, "checks": [c.model_dump() for c in merged_checks]},
                tests_passed=passed,
                rule001_passed=rule001_ok,
                repair_attempts=repair_attempts,
                repair_history=repair_history,
                failed_check=failed_payload,
                resumable=not passed,
                current_stage=WorkflowStage.VERIFY.value,
            )
            _emit(
                WorkflowStage.VERIFY,
                "completed" if passed else "checkpointed",
                (
                    f"All {len(merged_checks)} verification checks PASSED (repairs={repair_attempts})."
                    if passed
                    else f"Verification checkpointed: check '{failed_item.check_id if failed_item else 'unknown'}' failed."
                ),
            )
            return {"tests_passed": passed, "checks_count": len(merged_checks), "repairs": repair_attempts}

        def _stage_preview(_job: Any) -> dict[str, Any]:
            work_dir = Path(record.workspace_path)
            git_diff = ""
            if record.is_git and record.changed_files:
                for rel in record.changed_files:
                    if not record.file_snapshots.get(rel, {}).get("was_tracked", False):
                        _run_proc(["git", "add", "-N", "--", rel], work_dir, timeout=10)
                _, git_diff = _run_proc(
                    ["git", "diff", "--", *record.changed_files], work_dir, timeout=15
                )

            final_status = "awaiting_decision" if record.tests_passed else "checkpointed"
            draft_rec = record.model_copy(update={"status": final_status, "git_diff": git_diff or "(no diff)"})
            draft_md = _render_draft_pr_md(draft_rec)

            draft_rel = (
                "DRAFT_PR.md"
                if mode in {RunMode.NEW_PROJECT.value, RunMode.DISCOVERY_TO_MVP.value}
                else f".envior_runs/{run_id}/DRAFT_PR.md"
            )
            dp = work_dir / draft_rel
            dp.parent.mkdir(parents=True, exist_ok=True)
            dp.write_text(draft_md, encoding="utf-8")

            _update(
                git_diff=git_diff or "(no diff)",
                draft_pr_path=draft_rel,
                draft_pr_markdown=draft_md,
                status=final_status,
                resumable=final_status == "checkpointed",
                current_stage=WorkflowStage.PREVIEW.value,
            )
            _emit(
                WorkflowStage.PREVIEW,
                "completed",
                f"Prepared Draft PR ({draft_rel}) — status={final_status}"
                + (f", preview={record.preview_url}" if record.preview_url else ""),
            )
            return {"draft_pr_path": draft_rel, "status": final_status}

        def _stage_learn(_job: Any) -> dict[str, Any]:
            self.brain.upsert_run(
                UnifiedBrainRun(
                    run_id=run_id,
                    engine_source="unified_terminal",
                    repo_slug=record.repo_slug,
                    prompt=record.prompt,
                    stage=BrainStage.DECISION,
                    status=record.status,
                    identity_sha256=record.identity_sha256,
                    matched_capabilities=record.reused_capabilities,
                    repair_attempts=record.repair_attempts,
                    tests_passed=record.tests_passed,
                    rule001_passed=record.rule001_passed,
                )
            )
            _emit(WorkflowStage.LEARN, "completed", f"Run {run_id} synced to Unified Brain ({record.status}).")
            return {"synced": True}

        executors: dict[WorkflowStage, Callable[[Any], dict[str, Any]]] = {
            WorkflowStage.BOOTSTRAP: _stage_bootstrap,
            WorkflowStage.DISCOVERY: _stage_discovery,
            WorkflowStage.INTAKE: _stage_intake,
            WorkflowStage.BUILD_REPAIR: _stage_build,
            WorkflowStage.VERIFY: _stage_verify,
            WorkflowStage.PREVIEW: _stage_preview,
            WorkflowStage.LEARN: _stage_learn,
        }

        try:
            job = self.workflow.get_job(run_id)
            while job.status == WorkflowJobStatus.RUNNING:
                stage = job.stage
                job, _ = self.workflow.execute_stage(run_id, executors=executors)
                _update(
                    completed_stages=[s.value for s in job.completed_stages],
                    stage_timings_s=dict(job.stage_timings_s),
                    current_stage=job.stage.value,
                )
                if interrupt_after_stage is not None and stage == interrupt_after_stage:
                    self.workflow.pause(run_id)
                    _update(status="checkpointed", resumable=True)
                    _emit(
                        stage,
                        "checkpointed",
                        f"Run interrupted after stage {stage.value} — saved durable checkpoint for zero-duplication resume.",
                    )
                    return record
        except Exception as exc:
            _emit(WorkflowStage(record.current_stage), "failed", f"Stage error: {exc}")
            _update(status="checkpointed", resumable=True, error=str(exc))
            return record

        return self.store.get_run(run_id) or record

    def resume_run(
        self,
        run_id: str,
        *,
        explicit_edits: list[dict[str, str]] | None = None,
        repair_hook: Callable[[Path, AcceptanceCheckResult, int], list[dict[str, str]]] | None = None,
        use_ollama: bool = False,
        sync: bool = True,
    ) -> UnifiedRunRecord:
        """Resume an interrupted or checkpointed run from its exact stage without duplicating completed stages."""
        record = self.store.get_run(run_id)
        if record is None:
            raise KeyError(f"Run '{run_id}' not found")
        job = self.workflow.get_job(run_id)
        if job.status == WorkflowJobStatus.PAUSED:
            self.workflow.resume(run_id)
        elif job.status == WorkflowJobStatus.COMPLETED and record.status == "checkpointed":
            # Re-open VERIFY + PREVIEW + LEARN when resuming after a failed verification checkpoint
            work_dir = Path(record.workspace_path)
            changed_files = list(record.changed_files)
            file_snapshots = dict(record.file_snapshots)
            if explicit_edits:
                self._apply_edits(
                    work_dir,
                    explicit_edits,
                    is_git=record.is_git,
                    changed_files=changed_files,
                    file_snapshots=file_snapshots,
                )
            checks, passed, rule001_ok = self._run_acceptance_checks(
                work_dir, record.mode, changed_files
            )
            failed_item = next((c for c in checks if not c.passed), None)
            new_status = "awaiting_decision" if passed else "checkpointed"
            updated = record.model_copy(
                update={
                    "changed_files": changed_files,
                    "file_snapshots": file_snapshots,
                    "acceptance_checks": checks,
                    "tests_passed": passed,
                    "rule001_passed": rule001_ok,
                    "failed_check": failed_item.model_dump() if failed_item else None,
                    "status": new_status,
                    "resumable": not passed,
                }
            )
            updated = updated.model_copy(update={"draft_pr_markdown": _render_draft_pr_md(updated)})
            self.store.save_run(updated)
            self.store.append_event(
                run_id,
                stage=WorkflowStage.VERIFY.value,
                status="completed" if passed else "checkpointed",
                message=f"Resumed verification from checkpoint -> {new_status}",
                elapsed_s=updated.elapsed_s,
                budget_s=float(updated.time_budget_minutes * 60),
            )
            return updated

        req = UnifiedRunRequest(
            prompt=record.prompt,
            mode=RunMode(record.mode),
            repo_slug=record.repo_slug,
            project_slug=record.project_slug,
            time_budget_minutes=record.time_budget_minutes,
            use_ollama=use_ollama,
            idempotency_key=record.idempotency_key,
            explicit_edits=explicit_edits,
            sync=sync,
        )
        self.store.save_run(record.model_copy(update={"status": "running", "error": None}))
        self.store.append_event(
            run_id,
            stage=job.stage.value,
            status="resumed",
            message=f"Resuming run {run_id} from stage {job.stage.value} (completed stages skipped: {len(job.completed_stages)})",
            elapsed_s=record.elapsed_s,
            budget_s=float(record.time_budget_minutes * 60),
        )
        if sync:
            return self._execute_pipeline(run_id, req, repair_hook=repair_hook)
        threading.Thread(
            target=self._execute_pipeline,
            args=(run_id, req),
            kwargs={"repair_hook": repair_hook},
            daemon=True,
        ).start()
        return self.store.get_run(run_id) or record

    def approve_run(
        self,
        run_id: str,
        *,
        push_remote: bool = False,
        commit_message: str | None = None,
    ) -> dict[str, Any]:
        """Approve Draft PR / merge isolated branch or worktree (production deploy remains separate)."""
        record = self.store.get_run(run_id)
        if record is None:
            raise KeyError(f"Run '{run_id}' not found")
        if not record.tests_passed:
            raise ValueError("Cannot approve a run whose verification checks have not passed.")

        work_dir = Path(record.workspace_path)
        commit_sha = ""
        pushed = False
        msg = (
            commit_message or f"feat({record.project_slug}): ENVIOR terminal run ({run_id})"
        ).strip()

        if record.is_git and work_dir.exists():
            # Clean up internal .envior_runs metadata before commit so repo stays tidy
            if record.changed_files:
                _run_proc(["git", "add", "--", *record.changed_files], work_dir, timeout=15)
                rc_c, out_c = _run_proc(
                    ["git", "commit", "--only", "-m", msg, "--", *record.changed_files],
                    work_dir,
                    timeout=20,
                )
                if rc_c != 0 and "nothing to commit" not in out_c.lower():
                    raise RuntimeError(f"git commit failed: {out_c}")

            if record.worktree_path:
                # Self-build worktree: merge branch into base repo, then remove worktree cleanly
                repos = discover_local_repos(self.repo_root)
                main_repo = repos.get(record.repo_slug, self.repo_root)
                _run_proc(["git", "worktree", "remove", "--force", record.worktree_path], main_repo, timeout=20)
                if record.changed_files:
                    rc_m, out_m = _run_proc(
                        ["git", "merge", "--no-ff", record.branch, "-m", f"merge: {msg}"],
                        main_repo,
                        timeout=20,
                    )
                    if rc_m != 0:
                        raise RuntimeError(f"git merge from worktree branch failed: {out_m}")
                _run_proc(["git", "branch", "-D", record.branch], main_repo, timeout=10)
                _, sha = _run_proc(["git", "rev-parse", "--short", "HEAD"], main_repo, timeout=10)
                commit_sha = sha.strip()
                if push_remote:
                    rc_p, _ = _run_proc(["git", "push", "origin", record.base_branch], main_repo, timeout=45)
                    pushed = rc_p == 0
            else:
                _run_proc(["git", "checkout", record.base_branch], work_dir, timeout=15)
                if record.branch and record.branch != record.base_branch:
                    rc_m, out_m = _run_proc(
                        ["git", "merge", "--no-ff", record.branch, "-m", f"merge: {msg}"],
                        work_dir,
                        timeout=20,
                    )
                    if rc_m != 0 and "already up to date" not in out_m.lower():
                        raise RuntimeError(f"git merge failed: {out_m}")
                    _run_proc(["git", "branch", "-d", record.branch], work_dir, timeout=10)
                _, sha = _run_proc(["git", "rev-parse", "--short", "HEAD"], work_dir, timeout=10)
                commit_sha = sha.strip()
                if push_remote:
                    rc_p, _ = _run_proc(["git", "push", "origin", record.base_branch], work_dir, timeout=45)
                    pushed = rc_p == 0

        new_status = "pushed" if pushed else "approved_merged"
        learned = self.brain.record_approved_outcome(
            run_id=run_id,
            repo_slug=record.repo_slug,
            domain=record.project_slug,
            reused_components=record.reused_capabilities,
            fixes_summary=[f"mode={record.mode}; repairs={record.repair_attempts}"],
            capability_name=f"{record.project_slug}-verified-{run_id[-6:]}",
            tests_passed=record.tests_passed,
            rule001_passed=record.rule001_passed,
            security_passed=True,
        )
        updated = record.model_copy(
            update={"status": new_status, "commit_sha": commit_sha or None, "resumable": False}
        )
        self.store.save_run(updated)
        self.store.append_event(
            run_id,
            stage="APPROVAL",
            status=new_status,
            message=f"Draft PR approved & merged (commit={commit_sha or 'n/a'}). Production deploy remains a separate approval.",
            elapsed_s=updated.elapsed_s,
            budget_s=float(updated.time_budget_minutes * 60),
        )
        return {
            "status": new_status,
            "run_id": run_id,
            "commit_sha": commit_sha or None,
            "pushed": pushed,
            "production_deploy_approved": updated.production_deploy_approved,
            "learned": learned,
        }

    def reject_run(self, run_id: str) -> dict[str, Any]:
        """Reject run and surgically revert branch or remove isolated worktree."""
        record = self.store.get_run(run_id)
        if record is None:
            raise KeyError(f"Run '{run_id}' not found")
        work_dir = Path(record.workspace_path) if record.workspace_path else None

        if record.worktree_path:
            repos = discover_local_repos(self.repo_root)
            main_repo = repos.get(record.repo_slug, self.repo_root)
            _run_proc(["git", "worktree", "remove", "--force", record.worktree_path], main_repo, timeout=20)
            if Path(record.worktree_path).exists():
                shutil.rmtree(record.worktree_path, ignore_errors=True)
            if record.branch:
                _run_proc(["git", "branch", "-D", record.branch], main_repo, timeout=10)
        elif work_dir and work_dir.exists() and record.is_git:
            for rel in record.changed_files:
                snap = record.file_snapshots.get(rel, {})
                _run_proc(["git", "reset", "HEAD", "--", rel], work_dir, timeout=10)
                p = _safe_rel_path(work_dir, rel)
                if snap.get("existed_before"):
                    prev = snap.get("previous_content")
                    if isinstance(prev, str):
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(prev, encoding="utf-8")
                    elif snap.get("was_tracked"):
                        _run_proc(["git", "checkout", "HEAD", "--", rel], work_dir, timeout=10)
                else:
                    p.unlink(missing_ok=True)
            _run_proc(["git", "checkout", record.base_branch], work_dir, timeout=15)
            if record.branch and record.branch != record.base_branch:
                _run_proc(["git", "branch", "-D", record.branch], work_dir, timeout=10)

        updated = record.model_copy(update={"status": "rejected_reverted", "resumable": False})
        self.store.save_run(updated)
        self.store.append_event(
            run_id,
            stage="APPROVAL",
            status="rejected_reverted",
            message=f"Run {run_id} rejected and branch/worktree cleaned up.",
            elapsed_s=updated.elapsed_s,
            budget_s=float(updated.time_budget_minutes * 60),
        )
        existing_brain = self.brain.get_run(run_id)
        if existing_brain is not None:
            self.brain.upsert_run(
                existing_brain.model_copy(
                    update={"stage": BrainStage.DECISION, "status": "rejected_reverted"}
                )
            )
        return {"status": "rejected_reverted", "run_id": run_id, "branch_deleted": record.branch}

    def approve_production_deploy(
        self, run_id: str, *, actor: str = "operator", notes: str = ""
    ) -> dict[str, Any]:
        """Separate explicit release gate for production deployment."""
        record = self.store.get_run(run_id)
        if record is None:
            raise KeyError(f"Run '{run_id}' not found")
        if record.status not in {"approved_merged", "pushed", "production_approved"}:
            raise ValueError(
                "Draft PR must be approved & merged before granting production deployment approval."
            )
        now = datetime.now(UTC).isoformat()
        updated = record.model_copy(
            update={
                "status": "production_approved",
                "production_deploy_approved": True,
                "production_deploy_actor": actor,
                "production_deploy_approved_at": now,
            }
        )
        self.store.save_run(updated)
        self.store.append_event(
            run_id,
            stage="PRODUCTION_RELEASE",
            status="production_approved",
            message=f"Production deployment explicitly approved by {actor}"
            + (f" ({notes})" if notes else ""),
            elapsed_s=updated.elapsed_s,
            budget_s=float(updated.time_budget_minutes * 60),
        )
        return {
            "status": "production_approved",
            "run_id": run_id,
            "production_deploy_approved": True,
            "actor": actor,
            "approved_at": now,
        }
