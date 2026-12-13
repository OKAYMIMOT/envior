"""Local-only AGY Terminal Bridge for the POC Lab Overview dashboard (127.0.0.1:8787)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

INBOX_ROOT = Path(r"C:\Users\miles\ENVIOR\project-inbox")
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
                result[folder].append({"name": p.name, "size": p.stat().st_size, "content": p.read_text(encoding="utf-8", errors="replace")})
    return result


@app.post("/inbox/upload")
def upload_inbox_file(body: InboxUpload) -> dict[str, str]:
    if body.folder not in {"roadmap", "prs"}:
        raise HTTPException(status_code=422, detail="folder must be 'roadmap' or 'prs'")
    safe_name = Path(body.filename).name
    if not safe_name.lower().endswith(".md"):
        safe_name += ".md"
    dest = INBOX_ROOT / body.folder / safe_name
    dest.write_text(body.content, encoding="utf-8")
    return {"status": "saved", "folder": body.folder, "filename": safe_name, "path": str(dest)}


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
_SHELL_PREFIXES = ("git ", "pytest", "python", "dir", "ls", "cd ", "npm ", "aws ", "curl", "agy", "!")


class ExecRequest(BaseModel):
    command: str
    cwd: str = r"C:\Users\miles\ENVIOR"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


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


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8787)
