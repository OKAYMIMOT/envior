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


class ExecRequest(BaseModel):
    command: str
    cwd: str = r"C:\Users\miles\ENVIOR"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/exec")
def exec_command(body: ExecRequest) -> dict[str, object]:
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", body.command],
        cwd=body.cwd,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return {
        "exit_code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8787)
