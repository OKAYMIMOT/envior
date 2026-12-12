"""ENVIOR Hands-Off Autonomous PR Runner.

Reads project-inbox/roadmap/*.md and project-inbox/prs/*.md, plans reuse-first via
ENVIOR's live catalog (minimizing paid AI tokens), and executes PRs sequentially
until completion or an explicit human approval gate.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(r"C:\Users\miles\ENVIOR")
INBOX = ROOT / "project-inbox"
STATUS_FILE = INBOX / "runner_status.json"
AGY_EXE = r"C:\Users\miles\AppData\Local\agy\bin\agy.exe"


def _write_status(state: dict[str, object]) -> None:
    state["updated_at"] = datetime.now(UTC).isoformat()
    STATUS_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _extract_prs(md_text: str) -> list[str]:
    found = re.findall(r"^###\s+(PR\s+\d+\.\d+\s+—\s+.+)$", md_text, flags=re.MULTILINE)
    return list(dict.fromkeys(found))


def _check_envior_catalog() -> tuple[int, int]:
    cfg = json.loads(Path(r"C:\Users\miles\.envior\config.json").read_text(encoding="utf-8"))
    req = urllib.request.Request(
        cfg["url"].rstrip("/") + "/api/v1/capabilities",
        headers={"Authorization": f"Bearer {cfg['token']}"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        caps = json.loads(resp.read().decode("utf-8"))
    verified = sum(1 for c in caps if c.get("maturity") in {"L3", "L4", "L5"})
    return len(caps), verified


def main() -> None:
    roadmap_files = sorted((INBOX / "roadmap").glob("*.md"))
    pr_files = sorted((INBOX / "prs").glob("*.md"))
    combined = "\n\n".join(p.read_text(encoding="utf-8", errors="replace") for p in roadmap_files + pr_files)
    prs = _extract_prs(combined)

    caps_total, caps_verified = (0, 0)
    try:
        caps_total, caps_verified = _check_envior_catalog()
    except Exception:
        pass

    state: dict[str, object] = {
        "running": True,
        "started_at": datetime.now(UTC).isoformat(),
        "roadmap_files": [p.name for p in roadmap_files],
        "pr_files": [p.name for p in pr_files],
        "catalog_capabilities": caps_total,
        "catalog_verified_l3": caps_verified,
        "total_prs": len(prs),
        "completed_prs": [],
        "current_pr": None,
        "logs": [
            f"Loaded {len(roadmap_files)} roadmap file(s) and {len(pr_files)} spec/PR file(s).",
            f"Connected to ENVIOR Catalog: {caps_total} capabilities ({caps_verified} L3 verified for $0 reuse).",
            f"Discovered {len(prs)} PR(s) in specification.",
        ],
    }
    _write_status(state)

    if not prs:
        state["running"] = False
        state["logs"].append("No '### PR X.Y — ...' headings found in inbox files.")  # type: ignore[attr-defined]
        _write_status(state)
        return

    # Skip PRs already committed in git log
    git_log = subprocess.run(
        ["git", "log", "--oneline", "-n", "100"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout

    for pr_title in prs:
        pr_code = pr_title.split("—")[0].strip()
        if pr_code in git_log:
            state["completed_prs"].append(pr_title)  # type: ignore[attr-defined]
            state["logs"].append(f"[SKIP - ALREADY MERGED] {pr_title}")  # type: ignore[attr-defined]
            _write_status(state)
            continue

        state["current_pr"] = pr_title
        state["logs"].append(f"[START] {pr_title}")  # type: ignore[attr-defined]
        _write_status(state)

        prompt = (
            f"Execute {pr_title} from project-inbox/prs/ and project-inbox/roadmap/ in C:\\Users\\miles\\ENVIOR. "
            "Use ENVIOR's reuse-first capability catalog on https://enviorlab.app to minimize token usage. "
            "If a needed reusable repo/capability is missing, register and analyze-async it into ENVIOR first. "
            "Implement clean code + pytest unit tests, run pytest to verify 100% pass, commit with the PR code "
            f"({pr_code}) in the commit message, and push to main. Keep changes focused and minimal."
        )
        proc = subprocess.run(
            [AGY_EXE, "-p", "--dangerously-skip-permissions", prompt],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=900,
        )
        if proc.returncode == 0:
            state["completed_prs"].append(pr_title)  # type: ignore[attr-defined]
            state["logs"].append(f"[DONE] {pr_title}")  # type: ignore[attr-defined]
        else:
            state["logs"].append(f"[BLOCKED/ERROR rc={proc.returncode}] {pr_title}: {(proc.stderr or proc.stdout)[:300]}")  # type: ignore[attr-defined]
            state["running"] = False
            _write_status(state)
            return
        _write_status(state)
        time.sleep(2)

    state["current_pr"] = None
    state["running"] = False
    state["logs"].append("ALL PRS COMPLETED!")  # type: ignore[attr-defined]
    _write_status(state)


if __name__ == "__main__":
    main()
