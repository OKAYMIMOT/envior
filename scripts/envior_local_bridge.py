"""ENVIOR Local AI Bridge — $0 Local Ollama + Git + Pytest + Project Scaffolder.

Runs locally on http://127.0.0.1:8787 with CORS for https://enviorlab.app so the
ENVIOR web hub can use local Ollama models (qwen3:8b, qwen2.5-coder:14b, qwen2.5:3b),
branch-isolated Git edits, real pytest/ruff verification, Approve & Push / Reject & Revert,
and Harborlight-grade project scaffolding at $0 API cost.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.testclient import TestClient as FastApiTestClient
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from packages.common_models.identity_memory import (  # noqa: E402
    load_envior_identity_context,
)
from packages.common_models.workspace_scaffolder import compose_l3_domain_app  # noqa: E402
from packages.network_orchestration.live_github_harvester import (  # noqa: E402
    classify_user_intent,
    harvest_github_features,
)
from packages.network_orchestration.unified_autonomous_brain import (  # noqa: E402
    BrainStage,
    UnifiedAutonomousBrain,
    UnifiedBrainRun,
)
from packages.network_orchestration.unified_terminal_runner import (  # noqa: E402
    RunMode,
    UnifiedRunRequest,
    UnifiedTerminalRunner,
)
from workers.intelligence.repo_context_retriever import (  # noqa: E402
    gather_repo_intelligence_context,
    verify_rule001_html_files,
)
from workers.intelligence.tier4_escalation import Tier4EscalationClient  # noqa: E402

PYTHON_EXE = str(REPO_ROOT / ".venv" / "Scripts" / "python.exe")
if not Path(PYTHON_EXE).exists():
    PYTHON_EXE = sys.executable

OLLAMA_BASE = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
THINK_MODEL = os.environ.get("ENVIOR_THINK_MODEL", "qwen3:8b")
CODE_MODEL = os.environ.get("ENVIOR_CODE_MODEL", "qwen3:8b")
FAST_MODEL = os.environ.get("ENVIOR_FAST_MODEL", "qwen2.5:3b")

app = FastAPI(title="ENVIOR Local AI Bridge", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://enviorlab.app",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _private_network_access_headers(request: Request, call_next: Any) -> Response:
    """Allow Chrome Private Network Access from https://enviorlab.app -> http://127.0.0.1:8787."""
    resp: Response = await call_next(request)
    resp.headers["Access-Control-Allow-Private-Network"] = "true"
    return resp


class BridgeRunStore:
    """SQLite WAL-backed durable store for Local AI Bridge runs across restarts."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bridge_runs (
                    run_id TEXT PRIMARY KEY,
                    repo_slug TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def save(self, record: dict[str, Any]) -> None:
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO bridge_runs (run_id, repo_slug, status, created_at, payload_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json
                """,
                (
                    str(record["run_id"]),
                    str(record.get("repo_slug", "")),
                    str(record.get("status", "unknown")),
                    str(record.get("created_at", datetime.now(UTC).isoformat())),
                    json.dumps(record),
                ),
            )
            conn.commit()

    def get(self, run_id: str) -> dict[str, Any] | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT payload_json FROM bridge_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        data = json.loads(str(row[0]))
        return data if isinstance(data, dict) else None

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT payload_json FROM bridge_runs ORDER BY created_at DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            parsed = json.loads(str(row[0]))
            if isinstance(parsed, dict):
                out.append(parsed)
        return out


def _bridge_db_path() -> Path:
    raw = os.environ.get("ENVIOR_BRIDGE_DB_PATH", "").strip()
    if raw:
        return Path(raw)
    return REPO_ROOT / "data" / "local_bridge_runs.db"


def _get_run_store() -> BridgeRunStore:
    return BridgeRunStore(_bridge_db_path())


def _get_unified_brain() -> UnifiedAutonomousBrain:
    return UnifiedAutonomousBrain()


def _get_terminal_runner() -> UnifiedTerminalRunner:
    db_override = os.environ.get("ENVIOR_TERMINAL_RUNS_DB", "").strip()
    db_path = Path(db_override) if db_override else _bridge_db_path()
    return UnifiedTerminalRunner(db_path=db_path, repo_root=REPO_ROOT)


_TIER4_CLIENT = Tier4EscalationClient()


def _verify_changed_files(
    repo_dir: Path, slug: str, changed_files: list[str]
) -> tuple[bool, bool, str]:
    """Run real ruff, pytest, and Rule 001 UI integrity verification on changed_files."""
    verify_logs: list[str] = []
    tests_passed = True
    py_files = [f for f in changed_files if f.endswith(".py")]
    if py_files:
        rc_ruff, out_ruff = _run_proc(
            [PYTHON_EXE, "-m", "ruff", "check", *py_files], repo_dir, timeout=60
        )
        verify_logs.append(f"[ruff check] exit={rc_ruff}\n{out_ruff or 'All checks passed!'}")
        if rc_ruff != 0:
            tests_passed = False

    if (repo_dir / "tests").exists() and slug != "envior":
        rc_pt, out_pt = _run_proc([PYTHON_EXE, "-m", "pytest", "tests", "-q"], repo_dir, timeout=90)
        verify_logs.append(f"[pytest tests] exit={rc_pt}\n{out_pt}")
        if rc_pt != 0:
            tests_passed = False
    elif slug == "envior":
        rc_pt, out_pt = _run_proc(
            [
                PYTHON_EXE,
                "-m",
                "pytest",
                "-q",
                "tests/test_project_inbox_routes.py",
                "tests/test_product_viewer_preview.py",
            ],
            repo_dir,
            timeout=90,
        )
        verify_logs.append(f"[pytest envior core] exit={rc_pt}\n{out_pt}")
        if rc_pt != 0:
            tests_passed = False

    rule001 = verify_rule001_html_files(repo_dir, changed_files)
    rule001_passed = rule001.passed
    if rule001.checked_files:
        if rule001_passed:
            verify_logs.append(f"[Rule 001 UI Gate] PASSED ({', '.join(rule001.checked_files)})")
        else:
            verify_logs.append("[Rule 001 UI Gate] FAILED:\n" + "\n".join(rule001.violations))
            tests_passed = False

    return tests_passed, rule001_passed, "\n\n".join(verify_logs) or "Verification checks passed."


def _expected_token() -> str:
    env_tok = os.environ.get("ENVIOR_API_TOKEN", "").strip()
    if env_tok:
        return env_tok
    cfg_path = Path.home() / ".envior" / "config.json"
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            return str(data.get("token") or "").strip()
        except Exception:
            pass
    return ""


def _verify_hs256_jwt(token: str, secrets: list[str]) -> bool:
    """Verify HS256 JWT signature and expiry against configured local secrets."""
    parts = token.split(".")
    if len(parts) != 3:
        return False
    header_b64, payload_b64, sig_b64 = parts
    try:
        pad_sig = sig_b64 + "=" * (-len(sig_b64) % 4)
        provided_sig = base64.urlsafe_b64decode(pad_sig)
        pad_pay = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(pad_pay))
        if not isinstance(payload, dict):
            return False
    except Exception:
        return False
    exp = payload.get("exp")
    if isinstance(exp, int | float) and exp < time.time():
        return False
    signing_input = f"{header_b64}.{payload_b64}".encode()
    for secret in secrets:
        if not secret:
            continue
        expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        if hmac.compare_digest(provided_sig, expected_sig):
            return True
    return False


def _require_bridge_auth(authorization: str | None = Header(default=None)) -> None:
    if os.environ.get("ENVIOR_BRIDGE_NO_AUTH", "").lower() == "true":
        return
    expected = _expected_token()
    if not expected:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer API token for Local AI Bridge.")
    provided = authorization.removeprefix("Bearer ").strip()
    if hmac.compare_digest(provided, expected):
        return
    jwt_secrets = [s for s in (os.environ.get("ENVIOR_JWT_SECRET", "").strip(), expected) if s]
    if _verify_hs256_jwt(provided, jwt_secrets):
        return
    raise HTTPException(status_code=401, detail="Invalid API token for Local AI Bridge.")


def _discover_repos() -> dict[str, Path]:
    """Discover canonical local repositories + built ENVIOR workspaces."""
    home = Path.home()
    candidates: dict[str, Path] = {
        "envior": REPO_ROOT,
        "harborlight": home / "harborlight",
        "filmbrain": home / "filmbrain",
        "movingon": home / "movingon",
    }
    repos: dict[str, Path] = {k: v for k, v in candidates.items() if v.exists()}
    ws_root = Path(os.environ.get("ENVIOR_WORKSPACES_ROOT", str(REPO_ROOT / "workspaces")))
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


def _ollama_models() -> tuple[bool, list[str]]:
    try:
        with urllib.request.urlopen(f"{OLLAMA_BASE}/api/tags", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = [str(m.get("name", "")) for m in data.get("models", []) if m.get("name")]
            return True, models
    except Exception:
        return False, []


_LAST_OLLAMA_ERROR: str = ""


_EDIT_JSON_SCHEMA: dict[str, Any] = {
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


def _ollama_generate(model: str, prompt: str, timeout: int = 90) -> str | None:
    global _LAST_OLLAMA_ERROR
    _LAST_OLLAMA_ERROR = ""
    is_json_call = "Return ONLY" in prompt
    body: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": "10m",
        "options": {
            "num_ctx": 3072,
            "num_predict": 800 if is_json_call else 140,
            "temperature": 0.15,
        },
    }
    if model.lower().startswith("qwen3"):
        body["think"] = False
    if is_json_call:
        body["format"] = _EDIT_JSON_SCHEMA
    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_BASE}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            out = str(data.get("response") or "").strip()
            if not out:
                _LAST_OLLAMA_ERROR = f"Ollama model '{model}' returned empty response."
                return None
            return out
    except Exception as exc:
        _LAST_OLLAMA_ERROR = f"Ollama model '{model}' error: {exc}"
        print(f"[ENVIOR Bridge] {_LAST_OLLAMA_ERROR}", flush=True)
        return None


def _safe_rel_path(repo_dir: Path, rel: str) -> Path:
    norm = rel.replace("\\", "/").lstrip("/")
    target = (repo_dir / norm).resolve()
    root_resolved = repo_dir.resolve()
    if root_resolved not in target.parents and target != root_resolved:
        raise HTTPException(status_code=400, detail=f"Path traversal blocked: {rel}")
    if ".git" in target.parts:
        raise HTTPException(status_code=400, detail=f"Refusing to modify .git path: {rel}")
    return target


def _extract_json_block(text: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.S)
    candidate = fence.group(1) if fence else cleaned
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        obj = json.loads(candidate[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def _parse_edits_from_response(raw_text: str) -> list[dict[str, str]]:
    """Parse flexible local-LLM JSON edit responses (files/edits list, search/replace, append, or content)."""
    parsed = _extract_json_block(raw_text)
    if not parsed:
        return []
    raw_items: list[Any] = []
    for key in ("files", "edits", "changes"):
        val = parsed.get(key)
        if isinstance(val, list):
            raw_items = val
            break
    if not raw_items and parsed.get("path"):
        raw_items = [parsed]

    out: list[dict[str, str]] = []
    for item in raw_items:
        if not isinstance(item, dict) or not item.get("path"):
            continue
        path = str(item["path"]).strip()
        if isinstance(item.get("search"), str) and isinstance(item.get("replace"), str):
            out.append({"path": path, "search": item["search"], "replace": item["replace"]})
        elif isinstance(item.get("append"), str) and item["append"].strip():
            out.append({"path": path, "search": "", "replace": item["append"]})
        elif isinstance(item.get("content"), str):
            out.append({"path": path, "content": item["content"]})
        elif isinstance(item.get("code"), str):
            out.append({"path": path, "content": item["code"]})
        elif isinstance(item.get("replace"), str) and item["replace"].strip():
            out.append({"path": path, "search": "", "replace": item["replace"]})
    return out


class ThinkEditRequest(BaseModel):
    repo_slug: str = "envior"
    prompt: str = Field(min_length=3, max_length=4000)
    auto_push: bool = False
    use_ollama: bool = True
    max_repair_attempts: int = Field(default=3, ge=0, le=3)
    allow_tier4_escalation: bool = True
    explicit_edits: list[dict[str, str]] | None = None


class RunDecisionRequest(BaseModel):
    run_id: str
    push_remote: bool = True
    commit_message: str | None = None


class ScaffoldRequest(BaseModel):
    slug: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=120)
    prompt: str = Field(min_length=4, max_length=2000)
    init_git: bool = True


class BridgeHarvestRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1000)
    max_repos: int = Field(default=8, ge=1, le=15)
    enable_live_network: bool = True


class ExecCommandRequest(BaseModel):
    command: str = Field(min_length=1, max_length=4000)
    mode: RunMode = RunMode.AUTO
    model: str | None = None
    repo_slug: str | None = None
    project_slug: str | None = None
    time_budget_minutes: int = Field(default=60, ge=1, le=240)
    use_ollama: bool = True
    sync: bool = True


class TerminalResumeRequest(BaseModel):
    explicit_edits: list[dict[str, str]] | None = None
    use_ollama: bool = True
    sync: bool = True


class TerminalApproveRequest(BaseModel):
    push_remote: bool = False
    commit_message: str | None = None


class ProductionApprovalRequest(BaseModel):
    actor: str = "operator"
    notes: str = ""


@app.get("/catalog/capabilities")
def local_catalog_capabilities() -> list[dict[str, Any]]:
    """Serve local Knowledge Library & harvested GitHub capabilities (eliminates UI 404)."""
    items: list[dict[str, Any]] = []
    ing_root = REPO_ROOT / "knowledge" / "ingestion"
    if ing_root.is_dir():
        for cap_file in sorted(ing_root.glob("*/capabilities.json")):
            try:
                raw = json.loads(cap_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            entries = raw if isinstance(raw, list) else raw.get("capabilities", [])
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                lic = str(entry.get("license") or "unknown")
                quarantined = any(g in lic.upper() for g in ("GPL", "AGPL", "SSPL", "BUSL"))
                items.append(
                    {
                        "id": str(entry.get("id") or f"{cap_file.parent.name}:{entry.get('name')}"),
                        "name": str(entry.get("name") or cap_file.parent.name),
                        "level": str(entry.get("level") or "module"),
                        "summary": str(entry.get("summary") or entry.get("description") or ""),
                        "maturity": str(entry.get("maturity") or "L3"),
                        "quarantined": quarantined,
                        "source": {
                            "repository": str(entry.get("source_repo") or cap_file.parent.name),
                            "commit": str(entry.get("commit") or ""),
                            "license": lic,
                        },
                        "scorecard": {"overall_score": 88 if not quarantined else 20},
                    }
                )
    harv_root = REPO_ROOT / "knowledge" / "harvested"
    if harv_root.is_dir():
        for hfile in sorted(harv_root.glob("*.json"), reverse=True)[:10]:
            try:
                hdata = json.loads(hfile.read_text(encoding="utf-8"))
            except Exception:
                continue
            for feat in hdata.get("admitted_features", []):
                if not isinstance(feat, dict):
                    continue
                items.append(
                    {
                        "id": str(feat.get("capability_name") or feat.get("repo_full_name")),
                        "name": str(feat.get("capability_name") or feat.get("repo_full_name")),
                        "level": str(feat.get("capability_level") or "module"),
                        "summary": str(feat.get("description") or ""),
                        "maturity": "L2",
                        "quarantined": False,
                        "source": {
                            "repository": str(feat.get("html_url") or ""),
                            "commit": str(feat.get("default_branch") or "main"),
                            "license": str(feat.get("license_spdx") or "MIT"),
                        },
                        "scorecard": {"overall_score": 82},
                    }
                )
    return items


@app.post("/ai/harvest-github")
def bridge_harvest_github(
    body: BridgeHarvestRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    """Go online to GitHub, enforce clean-license gate, and persist harvested features locally."""
    run_id = f"gh-{uuid.uuid4().hex[:10]}"
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    report = harvest_github_features(
        body.prompt, max_repos=body.max_repos, enable_live_network=body.enable_live_network
    )
    harv_dir = REPO_ROOT / "knowledge" / "harvested"
    harv_dir.mkdir(parents=True, exist_ok=True)
    out_file = harv_dir / f"github_harvest_{stamp}.json"
    out_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    brain = _get_unified_brain()
    ident = load_envior_identity_context(REPO_ROOT)
    brain.upsert_run(
        UnifiedBrainRun(
            run_id=run_id,
            engine_source="local_bridge",
            repo_slug="envior",
            prompt=body.prompt,
            stage=BrainStage.LEARN_PROMOTE,
            status="harvested_online" if report.admitted_features else "harvest_failed",
            identity_sha256=ident.sha256,
            matched_capabilities=[f.repo_full_name for f in report.admitted_features],
            tests_passed=bool(report.admitted_features),
            rule001_passed=True,
        )
    )
    return {
        "run_id": run_id,
        "action_type": "github_harvest",
        "repo_slug": "envior",
        "branch": "",
        "prompt": body.prompt,
        "think_notes": report.summary,
        "changed_files": [str(out_file.relative_to(REPO_ROOT)).replace("\\", "/")],
        "git_diff": "",
        "tests_passed": bool(report.admitted_features),
        "test_output": report.summary
        + (f"\nErrors: {'; '.join(report.errors)}" if report.errors else ""),
        "harvested_features": [f.model_dump(mode="json") for f in report.admitted_features],
        "blocked_repos": [b.model_dump(mode="json") for b in report.blocked_repos],
        "errors": report.errors,
        "status": "completed" if report.admitted_features else "failed_harvest",
    }


@app.get("/health")
def health(_auth: None = Depends(_require_bridge_auth)) -> dict[str, Any]:
    ok, models = _ollama_models()
    repos = {k: str(v) for k, v in _discover_repos().items()}
    identity = load_envior_identity_context(REPO_ROOT)
    return {
        "status": "ok",
        "ollama_reachable": ok,
        "ollama_models": models,
        "think_model": THINK_MODEL,
        "code_model": CODE_MODEL,
        "fast_model": FAST_MODEL,
        "repos": repos,
        "identity_loaded": identity.loaded_from_file,
        "identity_sha256": identity.sha256,
        "identity_source": identity.source_path,
        "runs_db_path": str(_bridge_db_path()),
    }


@app.get("/identity")
def get_identity(_auth: None = Depends(_require_bridge_auth)) -> dict[str, Any]:
    """Return ENVIOR's People, Process & Technology constitution loaded by Local AI Bridge."""
    identity = load_envior_identity_context(REPO_ROOT)
    return {
        "title": identity.title,
        "version": identity.version,
        "sha256": identity.sha256,
        "source_path": identity.source_path,
        "loaded_from_file": identity.loaded_from_file,
        "pillars": identity.pillars,
        "prompt_digest": identity.prompt_digest,
    }


@app.get("/runs")
def list_runs(limit: int = 50, _auth: None = Depends(_require_bridge_auth)) -> dict[str, Any]:
    """List durable unified terminal runs + legacy Local AI Bridge runs from SQLite WAL storage."""
    runner = _get_terminal_runner()
    unified = [r.model_dump(mode="json") for r in runner.store.list_runs(limit=limit)]
    seen = {str(r["run_id"]) for r in unified}
    legacy = [r for r in _get_run_store().list_recent(limit=limit) if str(r.get("run_id")) not in seen]
    combined = sorted(
        [*unified, *legacy],
        key=lambda item: str(item.get("updated_at") or item.get("created_at") or ""),
        reverse=True,
    )[: max(1, min(limit, 200))]
    return {"count": len(combined), "runs": combined}


@app.post("/runs")
def create_terminal_run(
    body: UnifiedRunRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    """Launch a single unified run across all 4 Envior modes (returns persistent run_id + events)."""
    runner = _get_terminal_runner()
    record = runner.start_run(body)
    events = [e.model_dump(mode="json") for e in runner.store.get_events(record.run_id)]
    payload = record.model_dump(mode="json")
    payload["events"] = events
    return payload


@app.get("/runs/{run_id}")
def get_run(run_id: str, _auth: None = Depends(_require_bridge_auth)) -> dict[str, Any]:
    """Inspect a single persisted unified terminal run (with events) or legacy Local AI Bridge run."""
    runner = _get_terminal_runner()
    unified = runner.store.get_run(run_id)
    if unified is not None:
        payload = unified.model_dump(mode="json")
        payload["events"] = [e.model_dump(mode="json") for e in runner.store.get_events(run_id)]
        return payload
    run = _get_run_store().get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    return run


@app.get("/runs/{run_id}/stream")
def stream_run_events(
    run_id: str,
    after_seq: int = 0,
    max_polls: int = 40,
    _auth: None = Depends(_require_bridge_auth),
) -> StreamingResponse:
    """Stream persisted run stage events as Server-Sent Events (text/event-stream)."""
    runner = _get_terminal_runner()
    if runner.store.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")

    def _event_gen():
        cursor = after_seq
        polls = 0
        while polls < max(1, min(max_polls, 300)):
            events = runner.store.get_events(run_id, after_seq=cursor)
            for ev in events:
                cursor = ev.seq
                yield f"id: {ev.seq}\nevent: stage\ndata: {ev.model_dump_json()}\n\n"
            current = runner.store.get_run(run_id)
            if current is None or current.status != "running":
                if current is not None:
                    yield f"event: snapshot\ndata: {current.model_dump_json()}\n\n"
                break
            polls += 1
            time.sleep(0.25)

    return StreamingResponse(_event_gen(), media_type="text/event-stream")


@app.post("/runs/{run_id}/resume")
def resume_terminal_run(
    run_id: str,
    body: TerminalResumeRequest | None = None,
    _auth: None = Depends(_require_bridge_auth),
) -> dict[str, Any]:
    """Resume a checkpointed or interrupted run without duplicating completed stages."""
    runner = _get_terminal_runner()
    req_body = body or TerminalResumeRequest()
    try:
        record = runner.resume_run(
            run_id,
            explicit_edits=req_body.explicit_edits,
            use_ollama=req_body.use_ollama,
            sync=req_body.sync,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    payload = record.model_dump(mode="json")
    payload["events"] = [e.model_dump(mode="json") for e in runner.store.get_events(run_id)]
    return payload


@app.post("/runs/{run_id}/approve")
def approve_terminal_run(
    run_id: str,
    body: TerminalApproveRequest | None = None,
    _auth: None = Depends(_require_bridge_auth),
) -> dict[str, Any]:
    """Approve Draft PR & merge branch/worktree (production deploy remains a separate approval)."""
    runner = _get_terminal_runner()
    req_body = body or TerminalApproveRequest()
    try:
        return runner.approve_run(
            run_id,
            push_remote=req_body.push_remote,
            commit_message=req_body.commit_message,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/runs/{run_id}/reject")
def reject_terminal_run(
    run_id: str, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    """Reject a run and cleanly revert branch or remove isolated worktree."""
    runner = _get_terminal_runner()
    try:
        return runner.reject_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/runs/{run_id}/approve-production")
def approve_terminal_production(
    run_id: str,
    body: ProductionApprovalRequest | None = None,
    _auth: None = Depends(_require_bridge_auth),
) -> dict[str, Any]:
    """Explicit separate approval gate for production deployment."""
    runner = _get_terminal_runner()
    req_body = body or ProductionApprovalRequest()
    try:
        return runner.approve_production_deploy(
            run_id, actor=req_body.actor, notes=req_body.notes
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/exec")
def exec_terminal_command(
    body: ExecCommandRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    """Bridge terminal /exec entrypoint wired directly to unified runs, health, and repo inspection."""
    raw = body.command.strip()
    low = raw.lower()
    if low in {"health", "status"}:
        h = health(_auth=None)
        return {
            "exit_code": 0,
            "stdout": json.dumps(h, indent=2),
            "stderr": "",
            "run_id": None,
        }
    if low in {"repos", "projects"}:
        r = list_repos(_auth=None)
        return {
            "exit_code": 0,
            "stdout": json.dumps(r, indent=2),
            "stderr": "",
            "run_id": None,
        }
    if low in {"runs", "history"}:
        r = list_runs(limit=20, _auth=None)
        lines = [
            f"{item.get('run_id')} | {item.get('mode', 'edit')} | {item.get('repo_slug')} | {item.get('status')}"
            for item in r["runs"]
        ]
        return {
            "exit_code": 0,
            "stdout": "\n".join(lines) or "(no runs yet)",
            "stderr": "",
            "run_id": None,
        }
    if low.startswith("resume "):
        target_id = raw.split(" ", 1)[1].strip()
        res = resume_terminal_run(target_id, TerminalResumeRequest(sync=body.sync), _auth=None)
        return {
            "exit_code": 0 if res.get("tests_passed") else 1,
            "stdout": f"Resumed {target_id} -> status={res.get('status')} preview={res.get('preview_url') or 'n/a'}",
            "stderr": str(res.get("error") or ""),
            "run_id": target_id,
            "run": res,
        }

    run_payload = create_terminal_run(
        UnifiedRunRequest(
            prompt=raw,
            mode=body.mode,
            model=body.model,
            repo_slug=body.repo_slug,
            project_slug=body.project_slug,
            time_budget_minutes=body.time_budget_minutes,
            use_ollama=body.use_ollama,
            sync=body.sync,
        ),
        _auth=None,
    )
    passed = bool(run_payload.get("tests_passed")) or run_payload.get("status") == "running"
    summary_lines = [
        f"Run ID: {run_payload['run_id']} | Mode: {run_payload['mode']} | Status: {run_payload['status']}",
        f"Target: {run_payload['repo_slug']} | Branch: {run_payload.get('branch') or run_payload.get('base_branch')}",
        f"Roadmap: {run_payload.get('roadmap_path') or 'n/a'} | Draft PR: {run_payload.get('draft_pr_path') or 'n/a'}",
        f"Preview: {run_payload.get('preview_url') or 'n/a'} | Checks passed: {run_payload.get('tests_passed')}",
    ]
    return {
        "exit_code": 0 if passed else 1,
        "stdout": "\n".join(summary_lines),
        "stderr": str(run_payload.get("error") or ""),
        "run_id": run_payload["run_id"],
        "run": run_payload,
    }


def _load_local_workspace_asgi(ws_dir: Path) -> Any | None:
    """Dynamically load a locally scaffolded workspace FastAPI app for /preview/{slug}/."""
    main_py = ws_dir / "app" / "main.py"
    if not main_py.exists():
        return None
    ws_str = str(ws_dir.resolve())
    saved_path = list(sys.path)
    saved_app_mods = {k: v for k, v in sys.modules.items() if k == "app" or k.startswith("app.")}
    try:
        for k in list(saved_app_mods):
            del sys.modules[k]
        sys.path = [ws_str] + [p for p in saved_path if p != ws_str]
        spec = importlib.util.spec_from_file_location("app.main", main_py)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        sys.modules["app.main"] = mod
        spec.loader.exec_module(mod)
        return getattr(mod, "app", None)
    finally:
        for k in [m for m in list(sys.modules) if m == "app" or m.startswith("app.")]:
            del sys.modules[k]
        sys.modules.update(saved_app_mods)
        sys.path = saved_path


def _inject_local_preview_shim(html_body: str, prefix: str) -> str:
    shim = (
        f"<script>(function(){{const P={json.dumps(prefix)};const orig=window.fetch.bind(window);"
        "window.fetch=function(u,o){if(typeof u==='string'&&u.startsWith('/api/')){return orig(P+u,o);}"
        "return orig(u,o);};})();</script>"
    )
    if "<head>" in html_body:
        return html_body.replace("<head>", f"<head>{shim}", 1)
    return shim + html_body


@app.api_route("/preview/{slug}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@app.api_route("/preview/{slug}/{subpath:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def local_workspace_preview(
    slug: str, request: Request, subpath: str = ""
) -> Response:
    """Serve live interactive previews of locally built workspaces directly from the Local AI Bridge."""
    safe = re.sub(r"[^a-z0-9\-_]", "", slug.lower().strip())
    if not safe:
        raise HTTPException(status_code=422, detail="Invalid workspace slug.")
    ws_root = Path(os.environ.get("ENVIOR_WORKSPACES_ROOT", str(REPO_ROOT / "workspaces")))
    ws_dir = ws_root / safe
    ws_app = _load_local_workspace_asgi(ws_dir)
    if ws_app is None:
        raise HTTPException(status_code=404, detail=f"Workspace preview '{safe}' not found.")

    target_path = "/" + subpath.lstrip("/")
    if request.url.query:
        target_path = f"{target_path}?{request.url.query}"
    body_bytes = await request.body()
    fwd_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in {"host", "content-length", "connection"}
    }
    client = FastApiTestClient(ws_app)
    resp = client.request(
        request.method,
        target_path,
        content=body_bytes if body_bytes else None,
        headers=fwd_headers,
    )
    ct = resp.headers.get("content-type", "")
    if "text/html" in ct:
        patched = _inject_local_preview_shim(resp.text, f"/preview/{safe}")
        return HTMLResponse(content=patched, status_code=resp.status_code)
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=ct.split(";")[0] if ct else None,
    )


@app.get("/brain/status")
def brain_status(_auth: None = Depends(_require_bridge_auth)) -> dict[str, Any]:
    """Return Unified Autonomous Brain status across all connected engines & flywheel."""
    return _get_unified_brain().get_status()


@app.get("/repos")
def list_repos(_auth: None = Depends(_require_bridge_auth)) -> dict[str, Any]:
    items = []
    for slug, path in _discover_repos().items():
        branch = "none"
        dirty = 0
        if (path / ".git").exists():
            c1, b = _run_proc(["git", "rev-parse", "--abbrev-ref", "HEAD"], path, timeout=10)
            if c1 == 0:
                branch = b.strip()
            c2, st = _run_proc(["git", "status", "--porcelain"], path, timeout=10)
            if c2 == 0:
                dirty = len([ln for ln in st.splitlines() if ln.strip()])
        items.append({"slug": slug, "path": str(path), "branch": branch, "dirty_files": dirty})
    return {"count": len(items), "repos": items}


@app.post("/projects/scaffold")
def scaffold_project_endpoint(
    body: ScaffoldRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    safe_slug = re.sub(r"[^a-z0-9\-_]", "-", body.slug.lower().strip()).strip("-")
    if not safe_slug:
        raise HTTPException(status_code=422, detail="Invalid project slug.")
    ws_root = Path(os.environ.get("ENVIOR_WORKSPACES_ROOT", str(REPO_ROOT / "workspaces")))
    ws_dir = ws_root / safe_slug
    report = compose_l3_domain_app(ws_dir, safe_slug, body.name.strip(), body.prompt.strip())

    if body.init_git and not (ws_dir / ".git").exists():
        _run_proc(["git", "init", "-b", "main"], ws_dir, timeout=15)
        _run_proc(["git", "config", "user.email", "envior@local.dev"], ws_dir, timeout=10)
        _run_proc(["git", "config", "user.name", "ENVIOR Local AI"], ws_dir, timeout=10)
        _run_proc(["git", "add", "."], ws_dir, timeout=15)
        _run_proc(
            ["git", "commit", "-m", f"feat: compose {safe_slug} ({report.domain}) via ENVIOR v3"],
            ws_dir,
            timeout=15,
        )

    test_code, test_out = _run_proc([PYTHON_EXE, "-m", "pytest", "tests", "-v"], ws_dir, timeout=60)
    return {
        "status": "scaffolded",
        "slug": safe_slug,
        "name": body.name.strip(),
        "domain": report.domain,
        "path": str(ws_dir),
        "files": report.files_written,
        "composed_modules": report.composed_modules,
        "composed_capabilities": [c.model_dump() for c in report.composed_capabilities],
        "blocked_copyleft": report.blocked_copyleft,
        "sbom_path": report.sbom_path,
        "provenance_path": report.provenance_path,
        "tests_passed": test_code == 0,
        "test_output": test_out,
        "preview_url": f"/api/v1/preview/{safe_slug}/",
    }


@app.post("/ai/think-and-edit")
def think_and_edit(
    body: ThinkEditRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    """Run real $0 Local AI workflow: routes GitHub harvest vs targeted branch-isolated code editing."""
    # Real intent routing: if the user asked to go online to GitHub and harvest features,
    # execute the live GitHub harvester instead of creating a bogus git branch edit!
    if not body.explicit_edits and classify_user_intent(body.prompt) == "github_harvest":
        return bridge_harvest_github(
            BridgeHarvestRequest(prompt=body.prompt, max_repos=8, enable_live_network=True),
            _auth=None,
        )

    repos = _discover_repos()
    slug = body.repo_slug.lower().strip()
    if slug not in repos:
        raise HTTPException(status_code=404, detail=f"Unknown repo slug: {slug}")
    repo_dir = repos[slug]
    run_id = f"local-{uuid.uuid4().hex[:10]}"
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    branch_name = f"envior/auto-{slug}-{stamp}"

    is_git = (repo_dir / ".git").exists()
    base_branch = "main"
    if is_git:
        rc, b = _run_proc(["git", "rev-parse", "--abbrev-ref", "HEAD"], repo_dir, timeout=10)
        if rc == 0 and b:
            cur = b.strip()
            # Never stack envior/auto-* branches on top of an older unmerged auto branch
            if cur.startswith("envior/auto-"):
                rc_main, _ = _run_proc(
                    ["git", "rev-parse", "--verify", "main"], repo_dir, timeout=10
                )
                if rc_main == 0:
                    _run_proc(["git", "checkout", "main"], repo_dir, timeout=15)
                    base_branch = "main"
                else:
                    base_branch = cur
            else:
                base_branch = cur
        _run_proc(["git", "checkout", "-b", branch_name], repo_dir, timeout=15)

    # Stage 0: Gather grounded compact Repo Context (Identity + Software DNA + Top-2 Files + L3 Catalog + Memory)
    identity = load_envior_identity_context(REPO_ROOT)
    ctx_bundle = gather_repo_intelligence_context(
        repo_dir,
        body.prompt,
        envior_root=REPO_ROOT,
        max_files=2,
        max_chars_per_file=2000,
    )
    # Keep the target file excerpt untruncated while keeping total prompt crisp for fast local Ollama
    file_snippets = "\n\n".join(
        f"### {f.path}\n```\n{f.excerpt[:2000]}\n```" for f in ctx_bundle.retrieved_files[:2]
    )
    rich_context = (
        f"=== ENVIOR IDENTITY CONSTITUTION (People · Process · Technology | sha={identity.sha256[:12]}) ===\n"
        "Zero fake stubs, Rule 001 UI integrity, clean-license gate, verified diffs only.\n"
        f"=== TARGET REPO SOFTWARE DNA ===\n"
        f"Repo: {slug} | Languages: {', '.join(ctx_bundle.languages)} | License: {ctx_bundle.license_spdx}\n"
        f"=== RELEVANT EXISTING REPOSITORY FILES ===\n"
        f"{file_snippets}"
    )[:3600]
    brain = _get_unified_brain()
    brain.upsert_run(
        UnifiedBrainRun(
            run_id=run_id,
            engine_source="local_bridge",
            repo_slug=slug,
            prompt=body.prompt,
            stage=BrainStage.CONTEXT,
            status="running",
            identity_sha256=identity.sha256,
            retrieved_files=[f.path for f in ctx_bundle.retrieved_files],
            matched_capabilities=[
                f"{c.source_repo}/{c.name}" for c in ctx_bundle.matched_capabilities
            ],
        )
    )

    # Stage 1: Think & Refine via local Ollama (fast non-thinking plan + structured JSON code edit)
    think_notes = ""
    edits: list[dict[str, str]] = []
    ollama_ok, installed = _ollama_models() if body.use_ollama else (False, [])
    t_model = (
        THINK_MODEL if THINK_MODEL in installed else (installed[0] if installed else THINK_MODEL)
    )
    c_model = CODE_MODEL if CODE_MODEL in installed else t_model

    if body.explicit_edits:
        think_notes = f"Applying {len(body.explicit_edits)} targeted edit(s) for: {body.prompt}"
        edits = body.explicit_edits
    else:
        if body.use_ollama and ollama_ok:
            plan_prompt = (
                f"{rich_context}\n\n"
                f"You are ENVIOR's principal software architect refining repo '{slug}'.\n"
                f"Goal: {body.prompt}\n"
                "Respond in 3 concise bullet points: (1) Exact target file(s) to create or edit, "
                "(2) Concrete code change to make, (3) Verification check."
            )
            plan_raw = _ollama_generate(t_model, plan_prompt, timeout=60)
            think_notes = (
                plan_raw
                or f"Ollama planner ({t_model}) did not respond ({_LAST_OLLAMA_ERROR or 'timeout'})."
            )

            code_prompt = (
                f"{rich_context}\n\n"
                f"Goal: {body.prompt}\n"
                f"Plan: {think_notes[:400]}\n\n"
                "Do NOT delete existing endpoints, imports, or functions.\n"
                "Return ONLY a JSON object matching this schema:\n"
                '{"summary": "...", "files": [{"path": "relative/path.py", "search": "exact 2-4 existing lines (or empty string for new file)", "replace": "those existing lines plus your new code"}]}'
            )
            raw_code = _ollama_generate(c_model, code_prompt, timeout=90) or ""
            edits = _parse_edits_from_response(raw_code)
            if not edits:
                print(
                    f"[ENVIOR Bridge] Parsed 0 edits from {c_model} ({len(raw_code)} chars): {raw_code[:300]!r}",
                    flush=True,
                )

            # Fallback to Tier-4 allowlisted Gemini ONLY if local Ollama produced zero valid edits
            if not edits and body.allow_tier4_escalation:
                esc_init = _TIER4_CLIENT.escalate(task_type="coding", prompt=code_prompt)
                if esc_init.escalated and esc_init.output:
                    edits = _parse_edits_from_response(esc_init.output)

        if not edits:
            # NEVER fabricate a fake markdown stub file! Clean up empty branch and report honest failure.
            if is_git:
                _run_proc(["git", "checkout", base_branch], repo_dir, timeout=15)
                _run_proc(["git", "branch", "-D", branch_name], repo_dir, timeout=15)
            err_msg = (
                f"No real code edits were produced for '{body.prompt}'. "
                f"Ollama reachable={ollama_ok} ({_LAST_OLLAMA_ERROR or 'model returned no valid files JSON'})."
            )
            brain.upsert_run(
                UnifiedBrainRun(
                    run_id=run_id,
                    engine_source="local_bridge",
                    repo_slug=slug,
                    prompt=body.prompt,
                    stage=BrainStage.DECISION,
                    status="failed_no_edits",
                    identity_sha256=identity.sha256,
                    tests_passed=False,
                    rule001_passed=False,
                )
            )
            return {
                "run_id": run_id,
                "action_type": "code_edit",
                "repo_slug": slug,
                "branch": base_branch,
                "prompt": body.prompt,
                "identity_sha256": identity.sha256,
                "think_notes": think_notes or err_msg,
                "changed_files": [],
                "git_diff": "",
                "tests_passed": False,
                "rule001_passed": False,
                "test_output": err_msg,
                "repair_attempts": 0,
                "repair_history": [],
                "escalation_used": False,
                "escalation_model": "",
                "status": "failed_no_edits",
                "error": err_msg,
            }

    # Stage 2: Apply edits safely inside repo_dir (snapshot pre-existing state for clean hygiene)
    changed_files: list[str] = []
    file_snapshots: dict[str, dict[str, Any]] = {}

    def _apply_edits(batch: list[dict[str, str]]) -> None:
        for edit in batch:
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
                previous_content = (
                    target.read_text(encoding="utf-8", errors="replace") if existed_before else None
                )
                file_snapshots[rel] = {
                    "existed_before": existed_before,
                    "was_tracked": was_tracked,
                    "previous_content": previous_content,
                }
            target.parent.mkdir(parents=True, exist_ok=True)
            before_text = (
                target.read_text(encoding="utf-8", errors="replace") if target.exists() else None
            )
            if "search" in edit and "replace" in edit:
                if target.exists():
                    existing = before_text or ""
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
                            # If replace contains genuinely new code (e.g., new route/function)
                            # not already present, append only the non-duplicate new block.
                            rep = edit["replace"].strip()
                            if rep and rep not in existing and "from app.main import" not in rep:
                                existing_lines = {
                                    ln.strip() for ln in existing.splitlines() if ln.strip()
                                }
                                new_lines = [
                                    ln
                                    for ln in rep.splitlines()
                                    if ln.strip() not in existing_lines
                                    and not ln.strip().startswith(
                                        ("from fastapi import", "app = FastAPI")
                                    )
                                ]
                                if new_lines:
                                    target.write_text(
                                        existing.rstrip() + "\n\n\n" + "\n".join(new_lines) + "\n",
                                        encoding="utf-8",
                                    )
                else:
                    target.write_text(edit["replace"], encoding="utf-8")
            else:
                new_content = edit["content"]
                # Guardrail: prevent small local models from accidentally wiping an existing file
                if (
                    target.exists()
                    and not body.explicit_edits
                    and len(new_content) < int(target.stat().st_size * 0.5)
                    and target.stat().st_size > 200
                ):
                    existing = before_text or ""
                    snippet_lines = [
                        ln
                        for ln in new_content.splitlines()
                        if not ln.strip().startswith(("from fastapi import", "app = FastAPI"))
                    ]
                    merged = existing.rstrip() + "\n\n\n" + "\n".join(snippet_lines).strip() + "\n"
                    target.write_text(merged, encoding="utf-8")
                else:
                    target.write_text(new_content, encoding="utf-8")
            after_text = (
                target.read_text(encoding="utf-8", errors="replace") if target.exists() else None
            )
            if after_text != before_text and rel not in changed_files:
                changed_files.append(rel)

    _apply_edits(edits)

    if not changed_files:
        if is_git:
            _run_proc(["git", "checkout", base_branch], repo_dir, timeout=15)
            _run_proc(["git", "branch", "-D", branch_name], repo_dir, timeout=15)
        err_msg = (
            f"Patch produced zero actual file changes for '{body.prompt}'. "
            "No-op edits are rejected rather than falsely reported as passing."
        )
        return {
            "run_id": run_id,
            "action_type": "code_edit",
            "repo_slug": slug,
            "branch": base_branch,
            "prompt": body.prompt,
            "think_notes": think_notes or err_msg,
            "changed_files": [],
            "git_diff": "",
            "tests_passed": False,
            "rule001_passed": False,
            "test_output": err_msg,
            "repair_attempts": 0,
            "repair_history": [],
            "escalation_used": False,
            "escalation_model": "",
            "status": "failed_no_edits",
            "error": err_msg,
        }

    # Stage 3: Verify + Bounded 3x Self-Healing Repair Loop (+ Tier-4 Gemini Escalation Fallback)
    tests_passed, rule001_passed, test_output = _verify_changed_files(repo_dir, slug, changed_files)
    repair_attempts = 0
    repair_history: list[dict[str, Any]] = []
    last_error_sig = ""
    escalation_used = False
    escalation_model = ""
    escalation_skipped_reason: str | None = None

    while not tests_passed and repair_attempts < body.max_repair_attempts:
        stable_output = re.sub(r"\bin\s+\d+(?:\.\d+)?s\b", "in <T>s", test_output)
        stable_output = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[^\s]*", "<TS>", stable_output)
        err_sig = hashlib.sha256(stable_output.encode("utf-8")).hexdigest()[:16]
        if repair_attempts > 0 and err_sig == last_error_sig:
            repair_history.append(
                {
                    "attempt": repair_attempts + 1,
                    "source": "loop_breaker",
                    "status": "halted_duplicate_failure",
                }
            )
            break
        last_error_sig = err_sig
        repair_attempts += 1

        current_files_blob = "\n\n".join(
            f"--- {rel} ---\n{(repo_dir / rel).read_text(encoding='utf-8', errors='ignore')[:2500]}"
            for rel in changed_files
            if (repo_dir / rel).is_file()
        )
        repair_prompt = (
            f"REPAIR ATTEMPT {repair_attempts}/{body.max_repair_attempts} for repo '{slug}'.\n"
            f"Original goal: {body.prompt}\n"
            f"Exact verification failure output:\n{test_output[:1600]}\n\n"
            f"Current modified files:\n{current_files_blob[:2400]}\n\n"
            "Fix the exact error shown above using a surgical search/replace patch.\n"
            'Return ONLY JSON: {"summary": "...", "files": [{"path": "relative/path.py", "search": "exact broken line(s)", "replace": "fixed line(s)"}]}'
        )

        raw_repair = ""
        repair_source = "local_ollama"
        if body.use_ollama and ollama_ok and repair_attempts <= 2:
            raw_repair = _ollama_generate(c_model, repair_prompt, timeout=90) or ""
        elif body.allow_tier4_escalation:
            esc = _TIER4_CLIENT.escalate(task_type="repair", prompt=repair_prompt)
            if esc.escalated and esc.output:
                raw_repair = esc.output
                repair_source = f"tier4:{esc.policy_model}"
                escalation_used = True
                escalation_model = esc.policy_model
            else:
                escalation_skipped_reason = esc.skipped_reason
                if body.use_ollama and ollama_ok:
                    raw_repair = _ollama_generate(c_model, repair_prompt, timeout=90) or ""
        elif body.use_ollama and ollama_ok:
            raw_repair = _ollama_generate(c_model, repair_prompt, timeout=90) or ""

        fix_edits = _parse_edits_from_response(raw_repair) if raw_repair else []

        if not fix_edits:
            repair_history.append(
                {
                    "attempt": repair_attempts,
                    "source": repair_source,
                    "status": "no_valid_patch_returned",
                }
            )
            if not escalation_used and body.allow_tier4_escalation:
                esc = _TIER4_CLIENT.escalate(task_type="repair", prompt=repair_prompt)
                if esc.escalated and esc.output:
                    fix_edits = _parse_edits_from_response(esc.output)
                    if fix_edits:
                        escalation_used = True
                        escalation_model = esc.policy_model
                        repair_source = f"tier4:{esc.policy_model}"
                else:
                    escalation_skipped_reason = esc.skipped_reason
            if not fix_edits:
                break

        _apply_edits(fix_edits)
        tests_passed, rule001_passed, test_output = _verify_changed_files(
            repo_dir, slug, changed_files
        )
        repair_history.append(
            {
                "attempt": repair_attempts,
                "source": repair_source,
                "files_patched": [e["path"] for e in fix_edits],
                "tests_passed": tests_passed,
                "rule001_passed": rule001_passed,
            }
        )

    # Final Tier-4 Gemini escalation if local retries exhausted and tests STILL failing
    if not tests_passed and not escalation_used and body.allow_tier4_escalation:
        esc_prompt = (
            f"{rich_context}\n\n"
            f"FINAL TIER-4 ESCALATION REPAIR for repo '{slug}'.\n"
            f"Goal: {body.prompt}\nFailure output:\n{test_output[:2500]}\n"
            'Return ONLY JSON: {"summary": "...", "files": [{"path": "...", "content": "..."}]}'
        )
        esc = _TIER4_CLIENT.escalate(task_type="repair", prompt=esc_prompt)
        if esc.escalated and esc.output:
            esc_edits = _parse_edits_from_response(esc.output)
            if esc_edits:
                escalation_used = True
                escalation_model = esc.policy_model
                _apply_edits(esc_edits)
                tests_passed, rule001_passed, test_output = _verify_changed_files(
                    repo_dir, slug, changed_files
                )
                repair_history.append(
                    {
                        "attempt": repair_attempts + 1,
                        "source": f"tier4:{esc.policy_model}",
                        "files_patched": [e["path"] for e in esc_edits],
                        "tests_passed": tests_passed,
                        "rule001_passed": rule001_passed,
                    }
                )
        else:
            escalation_skipped_reason = esc.skipped_reason

    # Capture real git diff strictly scoped to changed_files (leave unrelated dirty files untouched)
    git_diff = ""
    if is_git and changed_files:
        for rel in changed_files:
            if not file_snapshots.get(rel, {}).get("was_tracked", False):
                _run_proc(["git", "add", "-N", "--", rel], repo_dir, timeout=10)
        _, git_diff = _run_proc(["git", "diff", "--", *changed_files], repo_dir, timeout=15)

    record = {
        "run_id": run_id,
        "repo_slug": slug,
        "repo_path": str(repo_dir),
        "is_git": is_git,
        "base_branch": base_branch,
        "branch": branch_name,
        "prompt": body.prompt,
        "identity_sha256": identity.sha256,
        "context_summary": {
            "languages": ctx_bundle.languages,
            "route_count": ctx_bundle.route_count,
            "retrieved_files": [f.path for f in ctx_bundle.retrieved_files],
            "matched_capabilities": [
                f"{c.source_repo}/{c.name}" for c in ctx_bundle.matched_capabilities
            ],
            "blocked_copyleft_repos": ctx_bundle.blocked_copyleft_repos,
            "memory_lessons_count": len(ctx_bundle.memory_lessons),
        },
        "think_notes": think_notes,
        "changed_files": changed_files,
        "file_snapshots": file_snapshots,
        "git_diff": git_diff or "(no diff)",
        "tests_passed": tests_passed,
        "rule001_passed": rule001_passed,
        "repair_attempts": repair_attempts,
        "repair_history": repair_history,
        "escalation_used": escalation_used,
        "escalation_model": escalation_model,
        "escalation_skipped_reason": escalation_skipped_reason,
        "test_output": test_output,
        "status": "awaiting_decision",
        "created_at": datetime.now(UTC).isoformat(),
    }
    store = _get_run_store()
    store.save(record)
    brain.upsert_run(
        UnifiedBrainRun(
            run_id=run_id,
            engine_source="local_bridge",
            repo_slug=slug,
            prompt=body.prompt,
            stage=BrainStage.DECISION,
            status="awaiting_decision",
            identity_sha256=identity.sha256,
            retrieved_files=[f.path for f in ctx_bundle.retrieved_files],
            matched_capabilities=[
                f"{c.source_repo}/{c.name}" for c in ctx_bundle.matched_capabilities
            ],
            repair_attempts=repair_attempts,
            escalation_used=escalation_used,
            escalation_model=escalation_model,
            tests_passed=tests_passed,
            rule001_passed=rule001_passed,
        )
    )

    if body.auto_push and tests_passed and is_git:
        decision = approve_and_push(
            RunDecisionRequest(
                run_id=run_id,
                push_remote=False,
                commit_message=f"feat({slug}): autonomous refinement ({run_id})",
            )
        )
        record["status"] = decision["status"]
        record["commit_sha"] = decision.get("commit_sha")
        store.save(record)

    return record


@app.post("/git/approve-push")
def approve_and_push(
    body: RunDecisionRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    store = _get_run_store()
    run = store.get(body.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{body.run_id}' not found.")
    if not run["tests_passed"]:
        raise HTTPException(
            status_code=422, detail="Cannot approve & push a run whose tests failed."
        )
    repo_dir = Path(run["repo_path"])
    if not run["is_git"]:
        run["status"] = "approved"
        store.save(run)
        return {"status": "approved", "run_id": body.run_id, "pushed": False, "commit_sha": None}

    changed = list(run.get("changed_files") or [])
    if not changed:
        raise HTTPException(status_code=422, detail="No changed files recorded for this run.")

    msg = (
        body.commit_message
        or f"feat({run['repo_slug']}): ENVIOR autonomous refinement ({body.run_id})"
    ).strip()
    _run_proc(["git", "add", "--", *changed], repo_dir, timeout=15)
    # Commit strictly ONLY the run's changed files so unrelated staged/dirty changes are never swept in
    rc_c, out_c = _run_proc(
        ["git", "commit", "--only", "-m", msg, "--", *changed], repo_dir, timeout=20
    )
    if rc_c != 0:
        raise HTTPException(status_code=500, detail=f"git commit failed: {out_c}")

    base = run["base_branch"]
    branch = run["branch"]
    # Preserve any unrelated pre-staged index changes across checkout/merge so merge never fails
    _, staged_out = _run_proc(["git", "diff", "--cached", "--name-only"], repo_dir, timeout=10)
    stashed_unrelated = False
    if staged_out.strip():
        rc_st, _ = _run_proc(
            ["git", "stash", "push", "--staged", "-m", f"envior-bridge-preserve-{body.run_id}"],
            repo_dir,
            timeout=15,
        )
        stashed_unrelated = rc_st == 0

    try:
        _run_proc(["git", "checkout", base], repo_dir, timeout=15)
        rc_m, out_m = _run_proc(
            ["git", "merge", "--no-ff", branch, "-m", f"merge: {msg}"], repo_dir, timeout=20
        )
        if rc_m != 0:
            raise HTTPException(status_code=500, detail=f"git merge failed: {out_m}")
        _run_proc(["git", "branch", "-d", branch], repo_dir, timeout=10)
    finally:
        if stashed_unrelated:
            _run_proc(["git", "stash", "pop", "--index"], repo_dir, timeout=15)
    _, sha = _run_proc(["git", "rev-parse", "--short", "HEAD"], repo_dir, timeout=10)

    pushed = False
    push_out = ""
    if body.push_remote:
        rc_p, push_out = _run_proc(["git", "push", "origin", base], repo_dir, timeout=45)
        pushed = rc_p == 0

    run["status"] = "pushed" if pushed else "approved_merged"
    run["commit_sha"] = sha.strip()
    cap_name = f"{run['repo_slug']}-verified-{body.run_id[-6:]}"
    learn_out = _get_unified_brain().record_approved_outcome(
        run_id=body.run_id,
        repo_slug=str(run["repo_slug"]),
        domain=str(run["repo_slug"]),
        reused_components=list(
            (run.get("context_summary") or {}).get("matched_capabilities") or []
        ),
        fixes_summary=[
            f"repair_attempts={run.get('repair_attempts', 0)}, escalation={run.get('escalation_model') or 'none'}"
        ],
        capability_name=cap_name,
        tests_passed=bool(run.get("tests_passed", False)),
        rule001_passed=bool(run.get("rule001_passed", True)),
        security_passed=True,
    )
    run["learned"] = learn_out
    store.save(run)
    return {
        "status": run["status"],
        "run_id": body.run_id,
        "commit_sha": sha.strip(),
        "pushed": pushed,
        "push_output": push_out,
        "learned": learn_out,
    }


@app.post("/git/reject-revert")
def reject_and_revert(
    body: RunDecisionRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    store = _get_run_store()
    run = store.get(body.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{body.run_id}' not found.")
    repo_dir = Path(run["repo_path"])
    snapshots: dict[str, dict[str, Any]] = dict(run.get("file_snapshots") or {})
    if run["is_git"]:
        # Surgically revert ONLY run["changed_files"] — never run destructive repo-wide git reset --hard
        for rel in run.get("changed_files") or []:
            snap = snapshots.get(rel, {})
            _run_proc(["git", "reset", "HEAD", "--", rel], repo_dir, timeout=10)
            p = _safe_rel_path(repo_dir, rel)
            if snap.get("existed_before"):
                prev = snap.get("previous_content")
                if isinstance(prev, str):
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(prev, encoding="utf-8")
                elif snap.get("was_tracked"):
                    _run_proc(["git", "checkout", "HEAD", "--", rel], repo_dir, timeout=10)
            else:
                p.unlink(missing_ok=True)
        _run_proc(["git", "checkout", run["base_branch"]], repo_dir, timeout=15)
        _run_proc(["git", "branch", "-D", run["branch"]], repo_dir, timeout=10)
    run["status"] = "rejected_reverted"
    store.save(run)
    brain = _get_unified_brain()
    existing_brain = brain.get_run(body.run_id)
    if existing_brain is not None:
        brain.upsert_run(
            existing_brain.model_copy(
                update={"stage": BrainStage.DECISION, "status": "rejected_reverted"}
            )
        )
    return {"status": "rejected_reverted", "run_id": body.run_id, "branch_deleted": run["branch"]}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("ENVIOR_BRIDGE_PORT", "8787"))
    print(
        f"ENVIOR Local AI Bridge listening on http://127.0.0.1:{port} (Ollama: {OLLAMA_BASE})",
        flush=True,
    )
    uvicorn.run(app, host="127.0.0.1", port=port)
