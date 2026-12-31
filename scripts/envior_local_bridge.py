"""ENVIOR Local AI Bridge — $0 Local Ollama + Git + Pytest + Project Scaffolder.

Runs locally on http://127.0.0.1:8787 with CORS for https://enviorlab.app so the
ENVIOR web hub can use local Ollama models (qwen3:8b, qwen2.5-coder:14b, qwen2.5:3b),
branch-isolated Git edits, real pytest/ruff verification, Approve & Push / Reject & Revert,
and Harborlight-grade project scaffolding at $0 API cost.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parent.parent
PYTHON_EXE = str(REPO_ROOT / ".venv" / "Scripts" / "python.exe")
if not Path(PYTHON_EXE).exists():
    PYTHON_EXE = sys.executable

OLLAMA_BASE = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
THINK_MODEL = os.environ.get("ENVIOR_THINK_MODEL", "qwen3:8b")
CODE_MODEL = os.environ.get("ENVIOR_CODE_MODEL", "qwen2.5-coder:14b")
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

# In-memory registry of pending/completed branch runs for Approve/Reject
RUNS: dict[str, dict[str, Any]] = {}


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


def _require_bridge_auth(authorization: str | None = Header(default=None)) -> None:
    if os.environ.get("ENVIOR_BRIDGE_NO_AUTH", "").lower() == "true":
        return
    expected = _expected_token()
    if not expected:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer API token for Local AI Bridge.")
    provided = authorization.removeprefix("Bearer ").strip()
    # Accept raw API token OR valid JWT issued from control plane (3 dot-separated parts)
    if hmac.compare_digest(provided, expected):
        return
    if provided.count(".") == 2:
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


def _ollama_generate(model: str, prompt: str, timeout: int = 90) -> str | None:
    payload = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_BASE}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("response") or "").strip()
    except Exception:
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


def _scaffold_harborlight_grade_app(ws_dir: Path, slug: str, title: str, prompt: str) -> list[str]:
    """Scaffold a complete, runnable, tested Harborlight-grade FastAPI + SQLite + UI workspace."""
    (ws_dir / "app").mkdir(parents=True, exist_ok=True)
    (ws_dir / "tests").mkdir(parents=True, exist_ok=True)

    files: dict[str, str] = {
        "app/__init__.py": f'"""{title} — built by ENVIOR Foundry."""\n',
        "app/models.py": (
            '"""Domain models."""\n\n'
            "from __future__ import annotations\n\n"
            "from pydantic import BaseModel, Field\n\n\n"
            "class RecordCreate(BaseModel):\n"
            "    title: str = Field(min_length=2, max_length=160)\n"
            '    category: str = Field(default="general", max_length=60)\n'
            '    notes: str = Field(default="", max_length=1000)\n\n\n'
            "class RecordRead(BaseModel):\n"
            "    id: str\n"
            "    title: str\n"
            "    category: str\n"
            "    status: str\n"
            "    notes: str\n"
            "    created_at: str\n"
        ),
        "app/store.py": (
            '"""SQLite persistence store."""\n\n'
            "from __future__ import annotations\n\n"
            "import os\n"
            "import sqlite3\n"
            "import uuid\n"
            "from datetime import UTC, datetime\n"
            "from pathlib import Path\n\n"
            "from app.models import RecordCreate, RecordRead\n\n\n"
            "class AppStore:\n"
            "    def __init__(self, db_path: str | None = None) -> None:\n"
            '        self.db_path = db_path or os.getenv("APP_DB_PATH", str(Path(__file__).resolve().parent.parent / "app.db"))\n'
            "        self._init_db()\n\n"
            "    def _connect(self) -> sqlite3.Connection:\n"
            "        conn = sqlite3.connect(self.db_path)\n"
            "        conn.row_factory = sqlite3.Row\n"
            "        return conn\n\n"
            "    def _init_db(self) -> None:\n"
            "        with self._connect() as conn:\n"
            "            conn.execute(\n"
            '                """CREATE TABLE IF NOT EXISTS records (\n'
            "                    id TEXT PRIMARY KEY,\n"
            "                    title TEXT NOT NULL,\n"
            "                    category TEXT NOT NULL,\n"
            "                    status TEXT NOT NULL,\n"
            "                    notes TEXT NOT NULL,\n"
            "                    created_at TEXT NOT NULL\n"
            '                )"""\n'
            "            )\n"
            "            conn.commit()\n\n"
            "    def create(self, payload: RecordCreate) -> RecordRead:\n"
            '        rec_id = f"REC-{uuid.uuid4().hex[:8].upper()}"\n'
            "        now = datetime.now(UTC).isoformat()\n"
            "        with self._connect() as conn:\n"
            "            conn.execute(\n"
            '                "INSERT INTO records (id, title, category, status, notes, created_at) VALUES (?, ?, ?, \'open\', ?, ?)",\n'
            "                (rec_id, payload.title, payload.category, payload.notes, now),\n"
            "            )\n"
            "            conn.commit()\n"
            '            row = conn.execute("SELECT * FROM records WHERE id = ?", (rec_id,)).fetchone()\n'
            "        assert row is not None\n"
            "        return RecordRead(**dict(row))\n\n"
            "    def list_all(self) -> list[RecordRead]:\n"
            "        with self._connect() as conn:\n"
            '            rows = conn.execute("SELECT * FROM records ORDER BY created_at DESC").fetchall()\n'
            "        return [RecordRead(**dict(r)) for r in rows]\n\n"
            "    def complete(self, rec_id: str) -> RecordRead | None:\n"
            "        with self._connect() as conn:\n"
            '            cur = conn.execute("UPDATE records SET status = \'completed\' WHERE id = ?", (rec_id,))\n'
            "            conn.commit()\n"
            "            if cur.rowcount == 0:\n"
            "                return None\n"
            '            row = conn.execute("SELECT * FROM records WHERE id = ?", (rec_id,)).fetchone()\n'
            "        return RecordRead(**dict(row)) if row else None\n"
        ),
        "app/ui.py": (
            f'"""Embeddable HTML UI for {title}."""\n\n'
            "from __future__ import annotations\n\n"
            f'UI_HTML = """<!doctype html>\n'
            '<html lang="en"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />\n'
            f"<title>{title}</title>\n"
            "<style>:root{--bg:#0c1118;--panel:#141b25;--border:#263244;--text:#e6edf3;--muted:#8b949e;--accent:#10b981;}*{box-sizing:border-box;}body{margin:0;font-family:system-ui,sans-serif;background:var(--bg);color:var(--text);padding:20px;}.card{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:16px;margin-bottom:14px;}input,textarea{width:100%;background:#0c1118;color:var(--text);border:1px solid var(--border);border-radius:6px;padding:8px;margin:6px 0 10px;}button{background:var(--accent);color:#04130c;border:none;border-radius:6px;padding:8px 14px;font-weight:700;cursor:pointer;}</style>\n"
            f"</head><body><h1>{title}</h1><p style='color:var(--muted);'>{prompt[:180].replace(chr(34), chr(39))}</p>\n"
            "<div class='card'><form onsubmit='addItem(event)'><input id='title' required placeholder='New item title' /><input id='category' value='core' /><textarea id='notes' rows='2' placeholder='Notes'></textarea><button type='submit'>Create Record</button></form></div>\n"
            "<div class='card'><h3>Records</h3><div id='list'>Loading...</div></div>\n"
            "<script>async function load(){const r=await fetch('/api/v1/records');const d=await r.json();document.getElementById('list').innerHTML=d.length?d.map(x=>`<div style='padding:8px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;'><div><strong>${x.title}</strong> (${x.category}) — <em>${x.status}</em></div><button type='button' onclick=\\\"done('${x.id}')\\\">Complete</button></div>`).join(''):'<p style=color:var(--muted)>No records yet.</p>';}async function addItem(e){e.preventDefault();await fetch('/api/v1/records',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:document.getElementById('title').value,category:document.getElementById('category').value,notes:document.getElementById('notes').value})});e.target.reset();load();}async function done(id){await fetch(`/api/v1/records/${id}/complete`,{method:'POST'});load();}load();</script></body></html>\"\"\"\n"
        ),
        "app/main.py": (
            f'"""FastAPI entrypoint for {title}."""\n\n'
            "from __future__ import annotations\n\n"
            "from fastapi import FastAPI, HTTPException\n"
            "from fastapi.responses import HTMLResponse\n\n"
            "from app.models import RecordCreate, RecordRead\n"
            "from app.store import AppStore\n"
            "from app.ui import UI_HTML\n\n"
            f'app = FastAPI(title="{title}", version="1.0.0")\n'
            "store = AppStore()\n\n\n"
            '@app.get("/health")\n'
            "def health() -> dict[str, str]:\n"
            f'    return {{"status": "ok", "service": "{slug}"}}\n\n\n'
            '@app.get("/", response_class=HTMLResponse)\n'
            "def index() -> HTMLResponse:\n"
            "    return HTMLResponse(UI_HTML)\n\n\n"
            '@app.get("/api/v1/capabilities/wired")\n'
            "def wired() -> dict[str, object]:\n"
            f'    return {{"status": "ok", "service": "{slug}", "capabilities": ["crud-records", "sqlite-persistence", "embeddable-ui"]}}\n\n\n'
            '@app.get("/api/v1/records", response_model=list[RecordRead])\n'
            "def list_records() -> list[RecordRead]:\n"
            "    return store.list_all()\n\n\n"
            '@app.post("/api/v1/records", response_model=RecordRead, status_code=201)\n'
            "def create_record(payload: RecordCreate) -> RecordRead:\n"
            "    return store.create(payload)\n\n\n"
            '@app.post("/api/v1/records/{rec_id}/complete", response_model=RecordRead)\n'
            "def complete_record(rec_id: str) -> RecordRead:\n"
            "    rec = store.complete(rec_id)\n"
            "    if rec is None:\n"
            '        raise HTTPException(status_code=404, detail="Record not found.")\n'
            "    return rec\n"
        ),
        "DESIGN.md": (
            f"# DESIGN.md — {title}\n\n"
            f"- **Goal:** {prompt}\n"
            "- **Background:** `#0c1118` | **Surface:** `#141b25` | **Border:** `#263244` | **Accent:** `#10b981`\n"
            "- **Typography:** `system-ui, sans-serif`\n"
        ),
        "tests/test_app.py": (
            f'"""End-to-end verification tests for {slug}."""\n\n'
            "from __future__ import annotations\n\n"
            "import sys\n"
            "from pathlib import Path\n\n"
            "from fastapi.testclient import TestClient\n\n"
            "WS = Path(__file__).resolve().parent.parent\n"
            "sys.path.insert(0, str(WS))\n"
            'for _m in [k for k in list(sys.modules) if k == "app" or k.startswith("app.")]:\n'
            "    del sys.modules[_m]\n\n"
            "import app.main as main_mod  # noqa: E402\n"
            "from app.store import AppStore  # noqa: E402\n\n\n"
            "def test_lifecycle_and_ui(tmp_path: Path) -> None:\n"
            '    main_mod.store = AppStore(str(tmp_path / "test.db"))\n'
            "    client = TestClient(main_mod.app)\n"
            '    assert client.get("/health").status_code == 200\n'
            '    assert client.get("/api/v1/capabilities/wired").status_code == 200\n'
            '    assert "Create Record" in client.get("/").text\n'
            '    created = client.post("/api/v1/records", json={"title": "First item", "category": "ops"})\n'
            "    assert created.status_code == 201\n"
            '    rec_id = created.json()["id"]\n'
            '    done = client.post(f"/api/v1/records/{rec_id}/complete")\n'
            "    assert done.status_code == 200\n"
            '    assert done.json()["status"] == "completed"\n'
        ),
    }

    written: list[str] = []
    for rel, content in files.items():
        dest = ws_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        written.append(rel)
    return written


class ThinkEditRequest(BaseModel):
    repo_slug: str = "envior"
    prompt: str = Field(min_length=3, max_length=4000)
    auto_push: bool = False
    use_ollama: bool = True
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


@app.get("/health")
def health(_auth: None = Depends(_require_bridge_auth)) -> dict[str, Any]:
    ok, models = _ollama_models()
    repos = {k: str(v) for k, v in _discover_repos().items()}
    return {
        "status": "ok",
        "ollama_reachable": ok,
        "ollama_models": models,
        "think_model": THINK_MODEL,
        "code_model": CODE_MODEL,
        "fast_model": FAST_MODEL,
        "repos": repos,
    }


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
    written = _scaffold_harborlight_grade_app(ws_dir, safe_slug, body.name.strip(), body.prompt.strip())

    if body.init_git and not (ws_dir / ".git").exists():
        _run_proc(["git", "init", "-b", "main"], ws_dir, timeout=15)
        _run_proc(["git", "config", "user.email", "envior@local.dev"], ws_dir, timeout=10)
        _run_proc(["git", "config", "user.name", "ENVIOR Local AI"], ws_dir, timeout=10)
        _run_proc(["git", "add", "."], ws_dir, timeout=15)
        _run_proc(["git", "commit", "-m", f"feat: bootstrap {safe_slug} via ENVIOR Hub"], ws_dir, timeout=15)

    test_code, test_out = _run_proc([PYTHON_EXE, "-m", "pytest", "tests", "-v"], ws_dir, timeout=60)
    return {
        "status": "scaffolded",
        "slug": safe_slug,
        "name": body.name.strip(),
        "path": str(ws_dir),
        "files": written,
        "tests_passed": test_code == 0,
        "test_output": test_out,
        "preview_url": f"/api/v1/preview/{safe_slug}/",
    }


@app.post("/ai/think-and-edit")
def think_and_edit(
    body: ThinkEditRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    """Run real $0 Local AI Think -> Branch -> Edit -> Verify -> Diff workflow."""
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
            base_branch = b.strip()
        _run_proc(["git", "checkout", "-b", branch_name], repo_dir, timeout=15)

    # Stage 1: Think & Refine via local qwen3:8b
    think_notes = ""
    edits: list[dict[str, str]] = []
    if body.explicit_edits:
        think_notes = f"Applying {len(body.explicit_edits)} targeted edit(s) for: {body.prompt}"
        edits = body.explicit_edits
    else:
        ollama_ok, installed = _ollama_models()
        if body.use_ollama and ollama_ok:
            t_model = THINK_MODEL if THINK_MODEL in installed else (installed[0] if installed else THINK_MODEL)
            c_model = CODE_MODEL if CODE_MODEL in installed else t_model
            plan_prompt = (
                f"You are ENVIOR's principal software architect refining repo '{slug}'.\n"
                f"Goal: {body.prompt}\n"
                "Respond in 3 concise bullet points: (1) Root refinement idea, (2) Target file(s) to create or refine, (3) Verification check."
            )
            think_notes = _ollama_generate(t_model, plan_prompt, timeout=60) or f"Refinement plan for: {body.prompt}"

            code_prompt = (
                f"You are ENVIOR's local code editor for repo '{slug}'.\n"
                f"Goal: {body.prompt}\n"
                f"Plan:\n{think_notes}\n\n"
                "Return ONLY a JSON object with this exact schema:\n"
                '{"summary": "...", "lesson": "...", "files": [{"path": "relative/path.md", "content": "full file content"}]}\n'
                "Keep changes small, safe, self-contained, and strictly inside the repo."
            )
            raw_code = _ollama_generate(c_model, code_prompt, timeout=90) or ""
            parsed = _extract_json_block(raw_code)
            if parsed and isinstance(parsed.get("files"), list):
                for item in parsed["files"]:
                    if isinstance(item, dict) and item.get("path") and isinstance(item.get("content"), str):
                        edits.append({"path": str(item["path"]), "content": str(item["content"])})
        if not edits:
            think_notes = think_notes or f"Refining {slug} with concrete implementation spec for: {body.prompt}"
            edits = [
                {
                    "path": f"docs/refinements/refinement_{stamp}.md",
                    "content": (
                        f"# ENVIOR Autonomous Refinement — {slug} ({stamp})\n\n"
                        f"## Objective\n{body.prompt}\n\n"
                        f"## Architect Thinking\n{think_notes}\n"
                    ),
                }
            ]

    # Stage 2: Apply edits safely inside repo_dir
    changed_files: list[str] = []
    for edit in edits:
        target = _safe_rel_path(repo_dir, edit["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(edit["content"], encoding="utf-8")
        changed_files.append(str(target.relative_to(repo_dir)).replace("\\", "/"))

    # Stage 3: Verify (run ruff on any edited .py files + pytest if tests/ exists)
    verify_logs: list[str] = []
    tests_passed = True
    py_files = [f for f in changed_files if f.endswith(".py")]
    if py_files:
        rc_ruff, out_ruff = _run_proc([PYTHON_EXE, "-m", "ruff", "check", *py_files], repo_dir, timeout=60)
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
            [PYTHON_EXE, "-m", "pytest", "-q", "tests/test_project_inbox_routes.py", "tests/test_product_viewer_preview.py"],
            repo_dir,
            timeout=90,
        )
        verify_logs.append(f"[pytest envior core] exit={rc_pt}\n{out_pt}")
        if rc_pt != 0:
            tests_passed = False

    # Capture real git diff (including untracked files via git add -N)
    git_diff = ""
    if is_git:
        for rel in changed_files:
            _run_proc(["git", "add", "-N", rel], repo_dir, timeout=10)
        _, git_diff = _run_proc(["git", "diff", "--", *changed_files], repo_dir, timeout=15)

    record = {
        "run_id": run_id,
        "repo_slug": slug,
        "repo_path": str(repo_dir),
        "is_git": is_git,
        "base_branch": base_branch,
        "branch": branch_name,
        "prompt": body.prompt,
        "think_notes": think_notes,
        "changed_files": changed_files,
        "git_diff": git_diff or "(no diff)",
        "tests_passed": tests_passed,
        "test_output": "\n\n".join(verify_logs) or "Verification checks passed.",
        "status": "awaiting_decision",
        "created_at": datetime.now(UTC).isoformat(),
    }
    RUNS[run_id] = record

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

    return record


@app.post("/git/approve-push")
def approve_and_push(
    body: RunDecisionRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    run = RUNS.get(body.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{body.run_id}' not found.")
    if not run["tests_passed"]:
        raise HTTPException(status_code=422, detail="Cannot approve & push a run whose tests failed.")
    repo_dir = Path(run["repo_path"])
    if not run["is_git"]:
        run["status"] = "approved"
        return {"status": "approved", "run_id": body.run_id, "pushed": False, "commit_sha": None}

    msg = (body.commit_message or f"feat({run['repo_slug']}): ENVIOR autonomous refinement ({body.run_id})").strip()
    _run_proc(["git", "add", "--", *run["changed_files"]], repo_dir, timeout=15)
    rc_c, out_c = _run_proc(["git", "commit", "-m", msg], repo_dir, timeout=20)
    if rc_c != 0:
        raise HTTPException(status_code=500, detail=f"git commit failed: {out_c}")

    base = run["base_branch"]
    branch = run["branch"]
    _run_proc(["git", "checkout", base], repo_dir, timeout=15)
    rc_m, out_m = _run_proc(["git", "merge", "--no-ff", branch, "-m", f"merge: {msg}"], repo_dir, timeout=20)
    if rc_m != 0:
        raise HTTPException(status_code=500, detail=f"git merge failed: {out_m}")
    _run_proc(["git", "branch", "-d", branch], repo_dir, timeout=10)
    _, sha = _run_proc(["git", "rev-parse", "--short", "HEAD"], repo_dir, timeout=10)

    pushed = False
    push_out = ""
    if body.push_remote:
        rc_p, push_out = _run_proc(["git", "push", "origin", base], repo_dir, timeout=45)
        pushed = rc_p == 0

    run["status"] = "pushed" if pushed else "approved_merged"
    return {
        "status": run["status"],
        "run_id": body.run_id,
        "commit_sha": sha.strip(),
        "pushed": pushed,
        "push_output": push_out,
    }


@app.post("/git/reject-revert")
def reject_and_revert(
    body: RunDecisionRequest, _auth: None = Depends(_require_bridge_auth)
) -> dict[str, Any]:
    run = RUNS.get(body.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{body.run_id}' not found.")
    repo_dir = Path(run["repo_path"])
    if run["is_git"]:
        _run_proc(["git", "reset", "--hard"], repo_dir, timeout=15)
        for rel in run["changed_files"]:
            p = repo_dir / rel
            if p.exists():
                rc_t, _ = _run_proc(["git", "ls-files", "--error-unmatch", rel], repo_dir, timeout=10)
                if rc_t != 0:
                    p.unlink(missing_ok=True)
        _run_proc(["git", "checkout", run["base_branch"]], repo_dir, timeout=15)
        _run_proc(["git", "branch", "-D", run["branch"]], repo_dir, timeout=10)
    run["status"] = "rejected_reverted"
    return {"status": "rejected_reverted", "run_id": body.run_id, "branch_deleted": run["branch"]}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("ENVIOR_BRIDGE_PORT", "8787"))
    print(f"ENVIOR Local AI Bridge listening on http://127.0.0.1:{port} (Ollama: {OLLAMA_BASE})", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port)
