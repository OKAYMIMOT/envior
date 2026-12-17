"""Control-plane Project Inbox API routes (/api/v1/inbox/*).

Provides a durable backend for Project Inbox file uploads, listing, deletion,
and status so dropping files into Project Inbox always works — even when the
local AGY terminal bridge (localhost:8787) is offline or on live deployments.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1/inbox", tags=["project-inbox"])

_DEFAULT_INBOX_ROOT = Path(__file__).resolve().parents[3] / "project-inbox"


def _get_inbox_root() -> Path:
    root = Path(os.environ.get("ENVIOR_INBOX_ROOT", str(_DEFAULT_INBOX_ROOT)))
    (root / "roadmap").mkdir(parents=True, exist_ok=True)
    (root / "prs").mkdir(parents=True, exist_ok=True)
    return root


class InboxUploadRequest(BaseModel):
    folder: str  # "roadmap" | "prs"
    filename: str
    content: str


@router.get("/list")
def list_inbox_files() -> dict[str, list[dict[str, object]]]:
    root = _get_inbox_root()
    result: dict[str, list[dict[str, object]]] = {"roadmap": [], "prs": []}
    for folder in ("roadmap", "prs"):
        target = root / folder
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


@router.post("/upload")
def upload_inbox_file(body: InboxUploadRequest) -> dict[str, str]:
    if body.folder not in {"roadmap", "prs"}:
        raise HTTPException(status_code=422, detail="folder must be 'roadmap' or 'prs'")
    safe_name = Path(body.filename).name.strip()
    if not safe_name:
        raise HTTPException(status_code=422, detail="filename must not be empty")
    if not safe_name.lower().endswith(".md"):
        safe_name += ".md"
    dest = _get_inbox_root() / body.folder / safe_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(body.content, encoding="utf-8")
    return {"status": "saved", "folder": body.folder, "filename": safe_name, "path": str(dest)}


@router.delete("/{folder}/{filename}")
def delete_inbox_file(folder: str, filename: str) -> dict[str, str]:
    if folder not in {"roadmap", "prs"}:
        raise HTTPException(status_code=422, detail="Invalid folder")
    safe_name = Path(filename).name
    dest = _get_inbox_root() / folder / safe_name
    if dest.exists():
        dest.unlink()
    return {"status": "deleted", "filename": safe_name}


@router.get("/status")
def get_inbox_status() -> dict[str, object]:
    status_file = _get_inbox_root() / "runner_status.json"
    if status_file.exists():
        try:
            data = json.loads(status_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {
        "running": False,
        "total_prs": 0,
        "completed_prs": [],
        "current_pr": None,
        "logs": [],
    }
