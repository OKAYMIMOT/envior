"""Local-only AGY Terminal Bridge for the POC Lab Overview dashboard (127.0.0.1:8787)."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

INBOX_ROOT = Path(r"C:\Users\miles\ENVIOR\project-inbox")
WORKSPACES_ROOT = Path(r"C:\Users\miles\ENVIOR\workspaces")
(INBOX_ROOT / "roadmap").mkdir(parents=True, exist_ok=True)
(INBOX_ROOT / "prs").mkdir(parents=True, exist_ok=True)

app = FastAPI(title="AGY Local Terminal Bridge", version="0.3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["POST", "GET", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_pna_header(request: Request, call_next):  # type: ignore[no-untyped-def]
    if request.method == "OPTIONS":
        resp = Response(status_code=204)
    else:
        resp = await call_next(request)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "*"
    resp.headers["Access-Control-Allow-Private-Network"] = "true"
    return resp


class InboxUpload(BaseModel):
    folder: str  # "roadmap" | "prs"
    filename: str
    content: str


@app.get("/inbox/list")
def list_inbox() -> dict[str, list[dict[str, object]]]:
    result: dict[str, list[dict[str, object]]] = {"roadmap": [], "prs": []}
    for folder in ("roadmap", "prs"):
        target = INBOX_ROOT / folder
        if target.exists():
            for p in sorted(target.glob("*.md")):
                result[folder].append(
                    {
                        "name": p.name,
                        "size": p.stat().st_size,
                        "content": p.read_text(encoding="utf-8", errors="replace"),
                    }
                )
    return result


@app.post("/inbox/upload")
def upload_inbox_file(body: InboxUpload) -> dict[str, str]:
    if body.folder not in {"roadmap", "prs"}:
        raise HTTPException(status_code=422, detail="folder must be 'roadmap' or 'prs'")
    safe_name = Path(body.filename).name
    if not safe_name.lower().endswith(".md"):
        safe_name += ".md"
    dest = INBOX_ROOT / body.folder / safe_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(body.content, encoding="utf-8")
    return {"status": "saved", "folder": body.folder, "filename": safe_name, "path": str(dest)}


@app.post("/inbox/auto-populate")
def auto_populate_top_discovery() -> dict[str, object]:
    """Populate project-inbox with the highest-impact validated Discovery project."""
    roadmap_dir = INBOX_ROOT / "roadmap"
    prs_dir = INBOX_ROOT / "prs"
    roadmap_dir.mkdir(parents=True, exist_ok=True)
    prs_dir.mkdir(parents=True, exist_ok=True)

    roadmap_md = (
        "# Roadmap: AtlasDesk — Highest-Impact Discovery Build\n\n"
        "Selected by Discovery Ecosystem (Impact: 98/100 · Validated Problem: Fragmented Focus, Habits & Spatial Synthesis).\n\n"
        "## Phase 1 — Core Foundation & Storage\n"
        "- Unified Workspace Shell, Dual Theme & Local-First Storage\n"
        "- Command Palette (Ctrl/Cmd+K) & Keyboard Navigation\n\n"
        "## Phase 2 — Focus, Habits & Spatial Research Canvas\n"
        "- Today View: Focus Timer & Daily Habit Tracker\n"
        "- Spatial Research Canvas & SVG Connections\n\n"
        "## Phase 3 — Synthesis Grid, Export & Verification\n"
        "- Synthesis Grid View & Markdown/JSON Export\n"
        "- Vitest Integration Suite & Production Build Gate\n"
    )
    prs_md = (
        "# PR Specifications: AtlasDesk\n\n"
        "### PR 1.0 — Unified Workspace Shell, Dual Theme & Local-First Storage\n"
        "- Scaffold Vite + React + TypeScript + Vitest workspace with Warm Paper Light and Deep Ink Dark CSS token themes.\n"
        "- Implement localStorage persistence for FocusSession, Habit, FieldNote, and NoteConnection.\n\n"
        "### PR 2.0 — Command Palette (Ctrl/Cmd+K) & Keyboard Navigation\n"
        "- Build global Ctrl/Cmd+K Command Palette for instant note creation, view switching, theme toggling, and export.\n\n"
        "### PR 3.0 — Today View: Focus Timer & Daily Habit Tracker\n"
        "- Implement 25m/50m/5m Focus Timer with SVG ring, Space shortcut, and Daily Habit Tracker with 7-day rhythm dots.\n\n"
        "### PR 4.0 — Spatial Research Canvas & SVG Connections\n"
        "- Build 2D drag-and-drop note board (Source, Insight, Question, Hypothesis) with live SVG Bezier connection lines.\n\n"
        "### PR 5.0 — Synthesis Grid View, Markdown/JSON Export & Verification\n"
        "- Build searchable Synthesis Grid, Markdown/JSON export modal, and full Vitest + production build verification.\n"
    )

    (roadmap_dir / "atlasdesk_top_discovery_roadmap.md").write_text(roadmap_md, encoding="utf-8")
    (prs_dir / "atlasdesk_top_discovery_prs.md").write_text(prs_md, encoding="utf-8")
    return {"status": "populated", "project": "AtlasDesk", "impact_score": 98}


@app.delete("/inbox/{folder}/{filename}")
def delete_inbox_file(folder: str, filename: str) -> dict[str, str]:
    if folder not in {"roadmap", "prs"}:
        raise HTTPException(status_code=422, detail="Invalid folder")
    dest = INBOX_ROOT / folder / Path(filename).name
    if dest.exists():
        dest.unlink()
    return {"status": "deleted", "filename": Path(filename).name}


_RUNNER_PROC: subprocess.Popen[str] | None = None
_RUNNER_STATUS = INBOX_ROOT / "runner_status.json"
_PYTHON_EXE = r"C:\Users\miles\ENVIOR\.venv\Scripts\python.exe"
_RUNNER_SCRIPT = r"C:\Users\miles\ENVIOR\scripts\envior_autonomous_runner.py"


@app.post("/inbox/go")
def start_autonomous_build() -> dict[str, object]:
    global _RUNNER_PROC
    if _RUNNER_PROC is not None and _RUNNER_PROC.poll() is None:
        return {"status": "already_running", "pid": _RUNNER_PROC.pid}
    _RUNNER_PROC = subprocess.Popen(
        [_PYTHON_EXE, _RUNNER_SCRIPT],
        cwd=r"C:\Users\miles\ENVIOR",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    subprocess.Popen(
        [
            "powershell",
            "-NoExit",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            r"C:\Users\miles\ENVIOR\scripts\envior_live_console.ps1",
        ],
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )
    return {"status": "started", "pid": _RUNNER_PROC.pid}


@app.post("/inbox/stop")
def stop_autonomous_build() -> dict[str, str]:
    global _RUNNER_PROC
    if _RUNNER_PROC is not None and _RUNNER_PROC.poll() is None:
        _RUNNER_PROC.terminate()
        _RUNNER_PROC = None
    if _RUNNER_STATUS.exists():
        import json

        data = json.loads(_RUNNER_STATUS.read_text(encoding="utf-8"))
        data["running"] = False
        _RUNNER_STATUS.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return {"status": "stopped"}


@app.get("/inbox/status")
def get_autonomous_status() -> dict[str, object]:
    alive = _RUNNER_PROC is not None and _RUNNER_PROC.poll() is None
    if _RUNNER_STATUS.exists():
        import json

        data = json.loads(_RUNNER_STATUS.read_text(encoding="utf-8"))
        data["process_alive"] = alive
        return data
    return {"running": alive, "total_prs": 0, "completed_prs": [], "current_pr": None, "logs": []}


AGY_EXE = r"C:\Users\miles\AppData\Local\agy\bin\agy.exe"
_SHELL_PREFIXES = (
    "git ",
    "pytest",
    "python",
    "dir",
    "ls",
    "cd ",
    "npm ",
    "aws ",
    "curl",
    "agy",
    "!",
)


class ExecRequest(BaseModel):
    command: str
    cwd: str = r"C:\Users\miles\ENVIOR"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


_PREVIEW_PROCS: dict[int, tuple[str, subprocess.Popen[str]]] = {}


class PreviewEnsureRequest(BaseModel):
    slug: str
    port: int = 8091


def _probe_local_http(port: int, timeout: float = 0.8) -> bool:
    for path in ("/health", "/"):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as resp:
                if resp.status < 500:
                    return True
        except Exception:
            continue
    return False


def _resolve_workspace(slug: str) -> Path | None:
    key = slug.strip().lower()
    if not key:
        return None
    if key == "dscvrysrch" or key.startswith("envior"):
        return Path(r"C:\Users\miles\ENVIOR")
    if not WORKSPACES_ROOT.exists():
        return None
    direct = WORKSPACES_ROOT / key
    if direct.is_dir():
        return direct
    for d in WORKSPACES_ROOT.iterdir():
        if d.is_dir() and d.name.lower() == key:
            return d
    return None


@app.delete("/projects/{slug}")
def delete_project(slug: str) -> dict[str, object]:
    """Stop any running preview for `slug` and delete its workspace and inbox specs."""
    safe_slug = Path(slug.strip()).name
    if not safe_slug or safe_slug in (".", ".."):
        raise HTTPException(status_code=422, detail="Invalid project slug")

    stopped_ports: list[int] = []
    for port, (running_slug, proc) in list(_PREVIEW_PROCS.items()):
        if running_slug.lower() == safe_slug.lower():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
            _PREVIEW_PROCS.pop(port, None)
            stopped_ports.append(port)

    removed: list[str] = []
    ws = _resolve_workspace(safe_slug)
    if ws is not None and ws.is_dir():
        shutil.rmtree(ws, ignore_errors=True)
        removed.append(str(ws))

    for folder in ("roadmap", "prs"):
        spec_file = INBOX_ROOT / folder / f"{safe_slug}.md"
        if spec_file.exists():
            spec_file.unlink(missing_ok=True)
            removed.append(str(spec_file))

    return {
        "status": "deleted",
        "slug": safe_slug,
        "stopped_ports": stopped_ports,
        "removed": removed,
    }


@app.get("/catalog/capabilities")
def list_ingested_capabilities() -> list[dict[str, object]]:
    """Return all reusable capabilities extracted across knowledge/ingestion/*."""
    import json

    ing_root = Path(r"C:\Users\miles\ENVIOR\knowledge\ingestion")
    items: list[dict[str, object]] = []
    if not ing_root.is_dir():
        return items

    for repo_dir in sorted(ing_root.iterdir()):
        if not repo_dir.is_dir():
            continue
        slug = repo_dir.name
        snap_file = repo_dir / "snapshot.json"
        snap: dict[str, object] = {}
        if snap_file.exists():
            try:
                snap = json.loads(snap_file.read_text(encoding="utf-8"))
            except Exception:
                snap = {}

        repo_url = str(snap.get("repo_url") or slug)
        commit_sha = str(snap.get("commit_sha") or "local")[:12]
        licenses = snap.get("licenses") or []
        lic = (
            str(licenses[0].get("spdx_id", "unknown"))
            if isinstance(licenses, list) and licenses and isinstance(licenses[0], dict)
            else "unknown"
        )
        quarantined = any(b in lic.upper() for b in ("AGPL", "GPL", "LGPL", "SSPL"))

        caps_file = repo_dir / "capabilities.json"
        if caps_file.exists():
            try:
                raw = json.loads(caps_file.read_text(encoding="utf-8"))
                cap_list = (
                    raw.get("capabilities", [])
                    if isinstance(raw, dict)
                    else (raw if isinstance(raw, list) else [])
                )
                for idx, c in enumerate(cap_list):
                    if not isinstance(c, dict):
                        continue
                    c_name = str(c.get("name") or c.get("id") or f"{slug}-cap-{idx}")
                    c_id = str(c.get("id") or f"{slug}:{c_name}")
                    c_level = str(c.get("level") or c.get("maturity") or "L3")
                    c_summary = str(
                        c.get("description")
                        or c.get("summary")
                        or f"Reusable capability from {slug}"
                    )
                    items.append(
                        {
                            "id": c_id,
                            "name": c_name,
                            "level": c_level,
                            "summary": c_summary,
                            "maturity": c_level if c_level in ("L1", "L2", "L3") else "L3",
                            "quarantined": quarantined,
                            "source": {
                                "repository": repo_url,
                                "license": lic,
                                "commit": commit_sha,
                            },
                            "scorecard": {
                                "overall_score": 90 if not quarantined else 50,
                                "reuse_allowed": not quarantined,
                            },
                        }
                    )
            except Exception:
                pass
    return items


@app.get("/preview/status")
def preview_status() -> dict[str, object]:
    active: list[dict[str, object]] = []
    for port, (slug, proc) in list(_PREVIEW_PROCS.items()):
        alive = proc.poll() is None
        active.append({"slug": slug, "port": port, "pid": proc.pid, "alive": alive})
    return {"active": active}


@app.post("/preview/ensure")
def ensure_preview_server(body: PreviewEnsureRequest) -> dict[str, object]:
    slug = body.slug.strip().lower()
    port = int(body.port)
    if port < 1024 or port > 65535:
        raise HTTPException(status_code=422, detail="port must be between 1024 and 65535")

    existing = _PREVIEW_PROCS.get(port)
    if existing is not None:
        existing_slug, existing_proc = existing
        if existing_slug == slug and existing_proc.poll() is None and _probe_local_http(port):
            return {
                "status": "running",
                "slug": slug,
                "port": port,
                "pid": existing_proc.pid,
                "url": f"http://localhost:{port}",
            }
        # Different project on this port or dead process -> stop it cleanly
        if existing_proc.poll() is None:
            existing_proc.terminate()
            try:
                existing_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                existing_proc.kill()
        _PREVIEW_PROCS.pop(port, None)

    ws = _resolve_workspace(slug)
    if ws is None:
        # If something else is already serving on this port (e.g. external app), allow it
        if _probe_local_http(port):
            return {
                "status": "external",
                "slug": slug,
                "port": port,
                "url": f"http://localhost:{port}",
            }
        raise HTTPException(status_code=404, detail=f"Workspace not found for slug '{slug}'")

    if (ws / "app" / "main.py").exists():
        asgi_target = "app.main:app"
    elif (ws / "main.py").exists():
        asgi_target = "main:app"
    else:
        raise HTTPException(status_code=404, detail=f"No FastAPI entrypoint (app/main.py) in {ws}")

    env = dict(os.environ)
    env["PYTHONPATH"] = str(ws)
    proc = subprocess.Popen(
        [_PYTHON_EXE, "-m", "uvicorn", asgi_target, "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ws),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    _PREVIEW_PROCS[port] = (slug, proc)

    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            _PREVIEW_PROCS.pop(port, None)
            raise HTTPException(
                status_code=500,
                detail=f"Preview server for '{slug}' exited immediately (rc={proc.returncode})",
            )
        if _probe_local_http(port):
            return {
                "status": "started",
                "slug": slug,
                "port": port,
                "pid": proc.pid,
                "url": f"http://localhost:{port}",
            }
        time.sleep(0.25)

    raise HTTPException(status_code=504, detail=f"Timed out waiting for '{slug}' on port {port}")


@app.post("/exec")
def exec_command(body: ExecRequest) -> dict[str, object]:
    cmd = body.command.strip()
    lower = cmd.lower()
    if cmd.startswith("!"):
        args = ["powershell", "-NoProfile", "-Command", cmd[1:].strip()]
    elif any(lower.startswith(p) for p in _SHELL_PREFIXES):
        args = ["powershell", "-NoProfile", "-Command", cmd]
    else:
        args = [AGY_EXE, "-p", cmd]
    proc = subprocess.run(
        args,
        cwd=body.cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return {
        "exit_code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


_DEFAULT_PRELOAD_PREVIEWS: list[tuple[str, int]] = [
    ("envior", 8088),
    ("vaultflow", 8089),
    ("pulsedesk", 8090),
    ("autonomous-supply-chain-disrupti", 8091),
    ("atlasdesk-top-discovery", 8092),
    ("autonomous-multi-repo-security-v", 8093),
]


def _preload_all_previews() -> None:
    """Automatically boot all workspace preview servers on their assigned ports at startup."""
    for slug, port in _DEFAULT_PRELOAD_PREVIEWS:
        try:
            ensure_preview_server(PreviewEnsureRequest(slug=slug, port=port))
        except Exception:
            continue


@app.on_event("startup")
def _startup_preload_previews() -> None:
    threading.Thread(target=_preload_all_previews, daemon=True).start()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8787)
