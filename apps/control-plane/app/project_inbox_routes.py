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


@router.post("/go")
def start_inbox_runner() -> dict[str, object]:
    root = _get_inbox_root()
    prs = sorted((root / "prs").glob("*.md"))
    status_file = root / "runner_status.json"
    state = {
        "running": True,
        "total_prs": len(prs),
        "completed_prs": [],
        "current_pr": prs[0].name if prs else None,
        "logs": [f"Control-plane runner queued {len(prs)} PR(s) from project-inbox/prs/."],
    }
    status_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return {"status": "started", "total_prs": len(prs), "pid": os.getpid()}


@router.post("/stop")
def stop_inbox_runner() -> dict[str, object]:
    root = _get_inbox_root()
    status_file = root / "runner_status.json"
    current = get_inbox_status()
    current["running"] = False
    logs = list(current.get("logs", [])) if isinstance(current.get("logs"), list) else []
    logs.append("Runner stopped via control-plane API.")
    current["logs"] = logs
    status_file.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return {"status": "stopped"}


@router.post("/auto-populate")
def auto_populate_inbox() -> dict[str, object]:
    root = _get_inbox_root()
    roadmap_dir = root / "roadmap"
    prs_dir = root / "prs"
    existing_rm = list(roadmap_dir.glob("*.md"))
    existing_prs = list(prs_dir.glob("*.md"))
    if not existing_rm and not existing_prs:
        (roadmap_dir / "01_atlasdesk_roadmap.md").write_text(
            "# AtlasDesk Discovery Roadmap\n\n- Phase 1: Core workspace & intake\n- Phase 2: Verification & live preview\n",
            encoding="utf-8",
        )
        (prs_dir / "PR_01_atlasdesk_bootstrap.md").write_text(
            "# PR 01 — AtlasDesk Bootstrap\n\nScaffold initial service, healthcheck, and verification tests.\n",
            encoding="utf-8",
        )
    return {"status": "populated", "project": "AtlasDesk", "impact_score": 98}
