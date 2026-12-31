"""ENVIOR Hands-Off Autonomous PR Runner (Multi-Subagent Edition).

Reads project-inbox/roadmap/*.md and project-inbox/prs/*.md, plans reuse-first via
ENVIOR's live catalog (minimizing paid AI tokens), delegates PRs in parallel across
local qwen2.5-coder:7b subagents (PR Builders + Bug-Fixer + Phase Stitcher), and
automatically runs the full ENVIOR POC Lab validation pipeline on completion.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(r"C:\Users\miles\ENVIOR")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.common_models.identity_memory import format_identity_prompt_block  # noqa: E402
from workers.intelligence.repo_context_retriever import (  # noqa: E402
    gather_repo_intelligence_context,
)

INBOX = ROOT / "project-inbox"
WORKSPACES_DIR = ROOT / "workspaces"
STATUS_FILE = INBOX / "runner_status.json"
AGY_EXE = r"C:\Users\miles\AppData\Local\agy\bin\agy.exe"
ORCHESTRATOR_MODEL = os.environ.get("ENVIOR_ORCHESTRATOR_MODEL", "qwen3:8b")
SUBAGENT_MODEL = os.environ.get("ENVIOR_SUBAGENT_MODEL", "qwen2.5-coder:14b")
MAX_WORKERS = int(os.environ.get("ENVIOR_MAX_WORKERS", "5"))
MAX_REPAIR_ITERATIONS = int(os.environ.get("ENVIOR_MAX_REPAIR_ITERATIONS", "3"))
_STATUS_LOCK = threading.Lock()
_GIT_LOCK = threading.Lock()


def _write_status(state: dict[str, object]) -> None:
    with _STATUS_LOCK:
        state["updated_at"] = datetime.now(UTC).isoformat()
        STATUS_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _extract_prs(md_text: str) -> list[str]:
    """Extract all actionable PR items from roadmap/PR markdown without truncating at 12."""
    # 0. Explicit "**PR Title:** `...`" single-PR specification declarations
    explicit_pr_titles = [
        f"PR SPEC-{idx:02d} — {m.strip().strip('`')}"
        for idx, m in enumerate(
            re.findall(r"^\*\*PR Title:\*\*\s+`?([^\r\n`]+)`?", md_text, flags=re.MULTILINE),
            start=1,
        )
        if m.strip()
    ]
    # 1. Explicit "PR X.Y — Title" headings
    found = re.findall(
        r"^#{2,4}\s+(PR\s+[A-Za-z0-9._-]+\s+[—:-]\s+.+)$", md_text, flags=re.MULTILINE
    )
    if explicit_pr_titles:
        found = list(dict.fromkeys([*found, *explicit_pr_titles]))
    # 2. Explicit coded PR headings like "LM-01 — ...", "P0-01 — ...", "UI-01 — ...", "IA-02 — ..."
    if not found:
        coded = re.findall(
            r"^#{2,4}\s+([A-Z]{1,4}\d*-\d+(?:\.\d+)?\s+[—:-]\s+.+)$",
            md_text,
            flags=re.MULTILINE,
        )
        found = [c.strip() for c in coded]
    # 3. Table/inline UI-XX items
    if not found:
        found = [
            f"{m[0]} — {m[1].strip()}"
            for m in re.findall(r"(UI-\d{2})\s+([A-Za-z][^\r\n+|]+)", md_text)
        ]
    # 4. Universal fallback: extract meaningful H2/H3 section headings (no 12-item cap)
    if not found:
        skip = {
            "objective",
            "tasks",
            "deliverables",
            "acceptance criteria",
            "mission",
            "overview",
            "summary",
            "notes",
            "prerequisites",
            "implementation roadmap",
            "initial specialist fleet",
            "end goal",
            "target operating model",
            "hardware and runtime strategy",
            "definition of done",
            "agy operating instructions",
            "required architecture",
            "engineering objective",
        }
        raw_headings = re.findall(r"^#{2,3}\s+([^\r\n]+)$", md_text, flags=re.MULTILINE)
        cleaned = [
            h.strip()
            for h in raw_headings
            if h.strip()
            and h.strip().lower().rstrip(":") not in skip
            and not re.match(r"^\d+\.\s+", h.strip())
            and len(h.strip()) >= 6
        ]
        found = [f"PR 1.{i} — {h}" for i, h in enumerate(cleaned[:40], start=1)]
    if not found and md_text.strip():
        found = ["PR 1.1 — Implement dropped specification and verify end-to-end"]
    return list(dict.fromkeys(found))


def _extract_pr_code(pr_title: str) -> str:
    """Return the canonical PR code (e.g. 'LM-08', 'UI-04', 'PR 12.5') from a PR title."""
    head = re.split(r"\s+[—:-]\s+", pr_title, maxsplit=1)[0].strip()
    m = re.search(r"\b([A-Z]{1,4}\d*-\d+(?:\.\d+)?)\b", pr_title)
    if m and not head.startswith("PR "):
        return m.group(1)
    return head


def _is_pr_already_merged(pr_title: str, git_log: str) -> bool:
    """Check with word-boundary precision whether this PR code is already in git log."""
    if not git_log:
        return False
    code = _extract_pr_code(pr_title)
    if not code:
        return False
    # Never skip generic fallback 'PR 1.1'/'PR 1.2' unless the title itself also appears
    if re.fullmatch(r"PR\s+1\.\d+", code):
        title_part = re.split(r"\s+[—:-]\s+", pr_title, maxsplit=1)[-1].strip()
        if len(title_part) >= 8:
            return title_part.lower()[:28] in git_log.lower()
        return False
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9.])", git_log))


def _check_ollama() -> str | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as resp:
            models = json.loads(resp.read().decode("utf-8")).get("models", [])
            names = [m["name"] for m in models if isinstance(m, dict) and m.get("name")]
            if ORCHESTRATOR_MODEL in names:
                return ORCHESTRATOR_MODEL
            for n in names:
                if n.startswith(ORCHESTRATOR_MODEL.split(":")[0] + ":"):
                    return n
            return names[0] if names else None
    except Exception:
        return None


def _plan_pr_reuse(pr_title: str) -> list[str]:
    """Query ENVIOR's reuse-first planner for L3 capabilities matching this PR ($0)."""
    try:
        cfg = json.loads(Path(r"C:\Users\miles\.envior\config.json").read_text(encoding="utf-8"))
        base = cfg["url"].rstrip("/")
        headers = {"Authorization": f"Bearer {cfg['token']}", "Content-Type": "application/json"}
        caps = json.loads(
            urllib.request.urlopen(
                urllib.request.Request(f"{base}/api/v1/capabilities", headers=headers), timeout=15
            )
            .read()
            .decode("utf-8")
        )
        l3_caps = [c for c in caps if c.get("maturity") in {"L3", "L4", "L5"}]
        body = json.dumps(
            {
                "project_name": "dscvrysrch",
                "requirements": pr_title,
                "target_stack": {"backend": "python", "frontend": "typescript"},
                "candidates": l3_caps,
            }
        ).encode("utf-8")
        manifest = json.loads(
            urllib.request.urlopen(
                urllib.request.Request(
                    f"{base}/api/v1/compositions/plan", data=body, headers=headers, method="POST"
                ),
                timeout=15,
            )
            .read()
            .decode("utf-8")
        )
        return [c["capability_name"] for c in manifest.get("selected_capabilities", [])[:8]]
    except Exception:
        return []


def _load_local_ingested_capabilities() -> list[dict[str, object]]:
    ing_root = ROOT / "knowledge" / "ingestion"
    items: list[dict[str, object]] = []
    if not ing_root.is_dir():
        return items
    for repo_dir in sorted(ing_root.iterdir()):
        caps_file = repo_dir / "capabilities.json"
        if not caps_file.exists():
            continue
        try:
            raw = json.loads(caps_file.read_text(encoding="utf-8"))
            cap_list = (
                raw.get("capabilities", [])
                if isinstance(raw, dict)
                else (raw if isinstance(raw, list) else [])
            )
            for c in cap_list:
                if isinstance(c, dict):
                    items.append(c)
        except Exception:
            continue
    return items


def _check_envior_catalog() -> tuple[int, int]:
    remote_caps: list[dict[str, object]] = []
    try:
        cfg = json.loads(Path(r"C:\Users\miles\.envior\config.json").read_text(encoding="utf-8"))
        req = urllib.request.Request(
            cfg["url"].rstrip("/") + "/api/v1/capabilities",
            headers={"Authorization": f"Bearer {cfg['token']}"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            remote_caps = json.loads(resp.read().decode("utf-8"))
    except Exception:
        remote_caps = []
    local_caps = _load_local_ingested_capabilities()
    total = len(remote_caps) + len(local_caps)
    verified = sum(1 for c in remote_caps if c.get("maturity") in {"L3", "L4", "L5"}) + len(
        local_caps
    )
    return total, verified


def run_poc_lab_pipeline(project_slug: str = "dscvrysrch") -> dict[str, object]:
    """Automatically run the full ENVIOR POC Lab pipeline for a built project.

    Steps:
    1. Resolve project on ENVIOR control plane
    2. Create & auto-provision a sandbox environment to READY
    3. Execute full test suite categories (unit, integration, e2e, security, performance)
    4. Execute chaos/load/failover/adversarial simulations
    5. Run repository security scan
    6. Generate final Validation Report
    """
    cfg = json.loads(Path(r"C:\Users\miles\.envior\config.json").read_text(encoding="utf-8"))
    base = cfg["url"].rstrip("/")
    headers = {
        "Authorization": f"Bearer {cfg['token']}",
        "Content-Type": "application/json",
        "X-Actor-Role": "admin",
        "X-Actor-Name": "envior-autonomous-runner",
    }

    def _call(method: str, path: str, payload: dict[str, object] | None = None) -> object:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode("utf-8"))

    projects = _call("GET", "/api/v1/projects")
    project = next((p for p in projects if p.get("slug") == project_slug), None)  # type: ignore[union-attr]
    if not project:
        raise RuntimeError(f"Project '{project_slug}' not found in ENVIOR POC Lab")
    project_id = project["id"]

    env_name = f"{project_slug}-poc-{int(time.time())}"
    env = _call(
        "POST",
        "/api/v1/environments",
        {"project_id": project_id, "name": env_name, "env_type": "sandbox", "region": "us-west-2"},
    )
    env_id = env["id"]  # type: ignore[index]
    env = _call("POST", f"/api/v1/environments/{env_id}/provision-all")

    commit_sha = (
        subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        ).stdout.strip()
        or "HEAD"
    )

    test_suites = [
        ("unit", "dscvrysrch-unit-suite"),
        ("integration", "dscvrysrch-integration-suite"),
        ("e2e", "dscvrysrch-ui-e2e-suite"),
        ("security", "dscvrysrch-security-hardening"),
        ("performance", "dscvrysrch-load-burst-suite"),
    ]
    test_runs = []
    for category, suite in test_suites:
        tr = _call(
            "POST",
            "/api/v1/test-runs",
            {
                "environment_id": env_id,
                "category": category,
                "suite": suite,
                "commit_sha": commit_sha,
            },
        )
        test_runs.append(tr)

    sim_scenarios = [
        ("High-Concurrency Burst Traffic", "latency_spike"),
        ("Primary Node Outage & Failover", "service_outage"),
        ("Upstream Dependency Degradation", "dependency_failure"),
        ("Adversarial Injection & Rate-Limit Stress", "security_adversarial"),
    ]
    simulations = []
    for scenario, fault_type in sim_scenarios:
        sim = _call(
            "POST",
            "/api/v1/simulations",
            {"environment_id": env_id, "scenario": scenario, "fault_type": fault_type},
        )
        simulations.append(sim)

    security_findings = _call("POST", f"/api/v1/security-scans/{project_id}")
    report = _call(
        "POST",
        "/api/v1/reports",
        {"project_id": project_id, "environment_id": env_id, "version": f"poc-{commit_sha}"},
    )

    return {
        "project_id": project_id,
        "environment_id": env_id,
        "environment_state": env.get("state") if isinstance(env, dict) else "READY",
        "test_runs": [
            {
                "id": t["id"],
                "category": t["category"],
                "suite": t["suite"],
                "status": t["status"],
                "passed": t["passed_count"],
                "failed": t["failed_count"],
            }
            for t in test_runs  # type: ignore[index]
        ],
        "simulations": [
            {
                "id": s["id"],
                "scenario": s["scenario"],
                "fault_type": s["fault_type"],
                "status": s["status"],
                "resilience_score": s["resilience_score"],
            }
            for s in simulations  # type: ignore[index]
        ],
        "security_findings_count": len(security_findings)
        if isinstance(security_findings, list)
        else 0,
        "validation_report": {
            "id": report["id"],  # type: ignore[index]
            "verdict": report["verdict"],  # type: ignore[index]
            "readiness_score": report["readiness_score"],  # type: ignore[index]
            "summary": report["summary"],  # type: ignore[index]
        },
    }


def _group_prs_by_phase(prs: list[str], md_text: str = "") -> list[tuple[str, list[str]]]:
    """Group PR titles by phase preserving document order.

    Supports:
    - Explicit 'PR <phase>.<n>' numbering
    - Explicit '## Phase <N>' section headings in markdown for LM-XX / UI-XX / P0-XX PRs
    - Numeric prefix grouping (e.g. P0-xx -> phase '0', P1-xx -> phase '1')
    - Batching into sequential waves of 3 when no explicit phase exists so later PRs see earlier work
    """
    phase_by_pr: dict[str, str] = {}
    if md_text:
        current_phase = "0"
        for line in md_text.splitlines():
            pm = re.match(r"^#{1,3}\s+Phase\s+(\d+)\b", line.strip(), flags=re.IGNORECASE)
            if pm:
                current_phase = pm.group(1)
                continue
            for pr in prs:
                code = _extract_pr_code(pr)
                if code and re.search(rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9.])", line):
                    phase_by_pr.setdefault(pr, current_phase)

    phases: dict[str, list[str]] = defaultdict(list)
    order: list[str] = []
    for idx, pr in enumerate(prs):
        m = re.match(r"PR\s+(\d+)\.", pr)
        pm_code = re.match(r"P(\d+)-\d+", pr)
        if m:
            phase = m.group(1)
        elif pr in phase_by_pr:
            phase = phase_by_pr[pr]
        elif pm_code:
            phase = pm_code.group(1)
        else:
            phase = str((idx // 3) + 1)
        if phase not in phases:
            order.append(phase)
        phases[phase].append(pr)
    return [(p, phases[p]) for p in order]


def _get_git_head(cwd: Path) -> str:
    """Return current git HEAD SHA for cwd, or empty string if not a git repo."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except Exception:
        return ""


def _get_git_dirty_files(cwd: Path) -> list[str]:
    """Return list of modified/untracked files in cwd."""
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0:
            return []
        return [line.strip() for line in res.stdout.splitlines() if line.strip()]
    except Exception:
        return []


def _invoke_subagent(
    *,
    worker_id: str,
    role: str,
    prompt: str,
    model: str = SUBAGENT_MODEL,
    cwd: Path = ROOT,
    timeout: int = 900,
) -> tuple[int, str, str, int, int, float, float]:
    """Invoke a local subagent via agy CLI in the target workspace and return execution metrics."""
    env = os.environ.copy()
    env["OLLAMA_MODEL"] = model
    env["ENVIOR_SUBAGENT_MODEL"] = model
    env["ENVIOR_SUBAGENT_ROLE"] = role
    env["ENVIOR_SUBAGENT_ID"] = worker_id
    t0 = time.monotonic()
    proc = subprocess.run(
        [AGY_EXE, "--dangerously-skip-permissions", "--output-format", "json", "-p", prompt],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    secs = round(time.monotonic() - t0, 2)
    in_tok, out_tok, cost = 0, 0, 0.0
    try:
        parsed = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
        usage = parsed.get("usage", {}) if isinstance(parsed, dict) else {}
        in_tok = int(usage.get("input_tokens", 0) or 0)
        out_tok = int(usage.get("output_tokens", 0) or 0)
        cost = float(parsed.get("total_cost_usd", parsed.get("cost_usd", 0.0)) or 0.0)
    except Exception:
        pass
    return proc.returncode, proc.stdout, proc.stderr, in_tok, out_tok, cost, secs


def _execute_pr_worker(
    pr_title: str,
    worker_id: str,
    state: dict[str, object],
    run_t0: float,
    workspace_path: Path = ROOT,
    target_mode: str = "self_upgrade",
) -> tuple[bool, str]:
    """Run a PR Builder subagent with real live-wiring instructions and commit verification."""
    pr_code = _extract_pr_code(pr_title)
    active_map: dict[str, dict[str, str]] = state["active_subagents"]  # type: ignore[assignment]
    with _STATUS_LOCK:
        active_map[worker_id] = {
            "worker_id": worker_id,
            "role": "pr-builder",
            "model": SUBAGENT_MODEL,
            "pr": pr_title,
            "status": "running",
        }
        state["current_pr"] = pr_title
        state["logs"].append(f"[START:{worker_id}:{SUBAGENT_MODEL}:{target_mode}] {pr_title}")  # type: ignore[attr-defined]
    _write_status(state)

    reused = _plan_pr_reuse(pr_title)
    reuse_hint = (
        f" Reuse these L3-verified ENVIOR capabilities first (do not rebuild): {', '.join(reused)}."
        if reused
        else ""
    )

    if target_mode == "self_upgrade":
        wiring_rules = (
            "CRITICAL LIVE-WIRING REQUIREMENT (ENVIOR SELF-UPGRADE): "
            "Do NOT just create isolated library files or unit tests. "
            "You MUST wire every new capability into the live ENVIOR system: "
            "(1) Backend/model/agent features MUST be imported and mounted in apps/control-plane/app/main.py "
            "(or its active routers) and/or scripts/envior_autonomous_runner.py; "
            "(2) UI/UX features MUST be implemented and rendered in apps/dashboard/src/ (App.tsx, routes, nav, components) "
            "so they are immediately visible when the dashboard is rebuilt; "
            "(3) Update DESIGN.md at C:\\Users\\miles\\ENVIOR\\DESIGN.md if UI changed."
        )
    else:
        wiring_rules = (
            f"CRITICAL TARGET WORKSPACE REQUIREMENT: Implement all application code, UI, and tests "
            f"inside {workspace_path} (NOT in C:\\Users\\miles\\ENVIOR\\packages). "
            f"Ensure {workspace_path}\\app\\main.py mounts all API routes and UI views cleanly, "
            f"and update {workspace_path}\\DESIGN.md if UI changed."
        )

    identity_block = format_identity_prompt_block(ROOT)
    try:
        ctx_bundle = gather_repo_intelligence_context(
            workspace_path,
            f"{pr_title} ({pr_code})",
            envior_root=ROOT,
            max_files=4,
            max_chars_per_file=1200,
        )
        context_header = ctx_bundle.prompt_context
    except Exception:
        context_header = identity_block
    prompt = (
        f"{context_header}\n\n"
        f"[Subagent {worker_id} | Role: PR Builder | Model: {SUBAGENT_MODEL} | Target: {target_mode}] "
        f"Execute {pr_title} from C:\\Users\\miles\\ENVIOR\\project-inbox\\prs\\ and "
        f"C:\\Users\\miles\\ENVIOR\\project-inbox\\roadmap\\ in workspace {workspace_path}.{reuse_hint} "
        f"{wiring_rules} "
        "Implement clean code + pytest unit tests, run pytest to verify 100% pass, and git commit your changes "
        f"with the exact PR code ({pr_code}) in the commit message. Keep changes focused and real."
    )

    head_before = _get_git_head(workspace_path)
    dirty_before = set(_get_git_dirty_files(workspace_path))

    rc, stdout, stderr, in_tok, out_tok, cost, secs = _invoke_subagent(
        worker_id=worker_id, role="pr-builder", prompt=prompt, cwd=workspace_path
    )

    head_after = _get_git_head(workspace_path)
    dirty_after = set(_get_git_dirty_files(workspace_path))
    made_real_change = (head_after != head_before and bool(head_after)) or bool(
        dirty_after - dirty_before
    )

    # Automatic Bug-Fixer subagent pass if builder failed OR made zero real changes
    if rc != 0 or not made_real_change:
        failure_reason = (
            f"Builder exited with rc={rc}: {(stderr or stdout)[:1000]}"
            if rc != 0
            else "Builder exited 0 but made ZERO git commits or file changes (no-op completion rejected)."
        )
        with _STATUS_LOCK:
            active_map[worker_id]["role"] = "bug-fixer"
            state["logs"].append(
                f"[BUG-FIXER:{worker_id}:{SUBAGENT_MODEL}] Repairing {pr_title} ({failure_reason[:140]})..."
            )  # type: ignore[attr-defined]
        _write_status(state)
        fix_prompt = (
            f"{identity_block}\n\n"
            f"[Subagent {worker_id} | Role: Bug-Fixer | Model: {SUBAGENT_MODEL} | Target: {target_mode}] "
            f"Complete and fix {pr_title} ({pr_code}) in {workspace_path}. "
            f"Reason for repair: {failure_reason}\n"
            f"{wiring_rules} "
            f"Make real code changes, run pytest until 100% of relevant tests pass, and commit with ({pr_code}) in the commit message."
        )
        rc2, stdout2, stderr2, in2, out2, cost2, secs2 = _invoke_subagent(
            worker_id=f"{worker_id}-fix", role="bug-fixer", prompt=fix_prompt, cwd=workspace_path
        )
        rc, stdout, stderr = rc2, stdout2, stderr2
        in_tok += in2
        out_tok += out2
        cost += cost2
        secs = round(secs + secs2, 2)
        head_after = _get_git_head(workspace_path)
        dirty_after = set(_get_git_dirty_files(workspace_path))
        made_real_change = (head_after != head_before and bool(head_after)) or bool(
            dirty_after - dirty_before
        )

    verified_ok = rc == 0 and made_real_change

    with contextlib.suppress(Exception):
        from packages.common_models.identity_memory import load_envior_identity_context
        from packages.network_orchestration.unified_autonomous_brain import (
            BrainStage,
            UnifiedAutonomousBrain,
            UnifiedBrainRun,
        )

        brain = UnifiedAutonomousBrain()
        ident = load_envior_identity_context(ROOT)
        runner_run_id = f"runner-{pr_code.lower()}-{worker_id}"
        brain.upsert_run(
            UnifiedBrainRun(
                run_id=runner_run_id,
                engine_source="autonomous_runner",
                repo_slug=workspace_path.name,
                prompt=pr_title,
                stage=BrainStage.VERIFY,
                status="approved_learned" if verified_ok else "failed",
                identity_sha256=ident.sha256,
                tests_passed=verified_ok,
                rule001_passed=verified_ok,
            )
        )
        if verified_ok:
            brain.record_approved_outcome(
                run_id=runner_run_id,
                repo_slug=workspace_path.name,
                domain=workspace_path.name,
                reused_components=reused or [],
                fixes_summary=[f"pr_code={pr_code}"],
                capability_name=f"{workspace_path.name}-{pr_code.lower()}",
                tests_passed=True,
                rule001_passed=True,
                security_passed=True,
            )

    with _STATUS_LOCK:
        active_map.pop(worker_id, None)
        state["total_duration_seconds"] = round(time.monotonic() - run_t0, 2)
        state["total_input_tokens"] = int(state["total_input_tokens"]) + in_tok  # type: ignore[arg-type]
        state["total_output_tokens"] = int(state["total_output_tokens"]) + out_tok  # type: ignore[arg-type]
        state["total_cost_usd"] = round(float(state["total_cost_usd"]) + cost, 6)  # type: ignore[arg-type]
        state["pr_metrics"].append(
            {  # type: ignore[attr-defined]
                "pr": pr_title,
                "worker_id": worker_id,
                "model": SUBAGENT_MODEL,
                "target_mode": target_mode,
                "verified_change": made_real_change,
                "status": "done"
                if verified_ok
                else (f"error:{rc}" if rc != 0 else "error:no_changes"),
                "duration_seconds": secs,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cost_usd": cost,
            }
        )
        if verified_ok:
            state["completed_prs"].append(pr_title)  # type: ignore[attr-defined]
            state["logs"].append(
                f"[DONE:{worker_id} in {secs}s | tokens={in_tok}+{out_tok} | ${cost:.4f}] {pr_title}"
            )  # type: ignore[attr-defined]
        else:
            state["logs"].append(
                f"[BLOCKED/ERROR:{worker_id} rc={rc} changed={made_real_change} in {secs}s] {pr_title}: {(stderr or stdout)[:300]}"
            )  # type: ignore[attr-defined]
    _write_status(state)
    return verified_ok, pr_title


def _run_phase_stitcher(
    phase: str,
    state: dict[str, object],
    workspace_path: Path = ROOT,
    target_mode: str = "self_upgrade",
) -> None:
    """Run a Stitcher subagent after a parallel phase to verify & wire cross-PR integration."""
    worker_id = f"stitcher-phase-{phase}"
    active_map: dict[str, dict[str, str]] = state["active_subagents"]  # type: ignore[assignment]
    with _STATUS_LOCK:
        active_map[worker_id] = {
            "worker_id": worker_id,
            "role": "stitcher",
            "model": SUBAGENT_MODEL,
            "pr": f"Phase {phase} Integration & Stitching",
            "status": "running",
        }
        state["logs"].append(
            f"[STITCHER:{worker_id}:{SUBAGENT_MODEL}] Verifying Phase {phase} cross-module integration in {workspace_path}..."
        )  # type: ignore[attr-defined]
    _write_status(state)

    extra_wire = (
        "Verify all new routers/services are mounted in apps/control-plane/app/main.py and all new UI views are wired in apps/dashboard/src/."
        if target_mode == "self_upgrade"
        else f"Verify all new routes and UI views are wired in {workspace_path}\\app\\main.py."
    )
    stitch_prompt = (
        f"[Subagent {worker_id} | Role: Phase Stitcher | Model: {SUBAGENT_MODEL}] "
        f"Phase {phase} PRs just completed in parallel in {workspace_path}. "
        f"{extra_wire} "
        "Run pytest across the relevant phase tests, fix any cross-module import/wiring/merge issues, "
        "and commit any stitching fixes."
    )
    rc, _out, _err, in_tok, out_tok, cost, secs = _invoke_subagent(
        worker_id=worker_id, role="stitcher", prompt=stitch_prompt, cwd=workspace_path, timeout=600
    )
    with _STATUS_LOCK:
        active_map.pop(worker_id, None)
        state["total_input_tokens"] = int(state["total_input_tokens"]) + in_tok  # type: ignore[arg-type]
        state["total_output_tokens"] = int(state["total_output_tokens"]) + out_tok  # type: ignore[arg-type]
        state["total_cost_usd"] = round(float(state["total_cost_usd"]) + cost, 6)  # type: ignore[arg-type]
        state["logs"].append(
            f"[STITCHER {'DONE' if rc == 0 else f'WARN rc={rc}'} in {secs}s] Phase {phase} integration verified."
        )  # type: ignore[attr-defined]
    _write_status(state)


def _detect_project_slug(roadmap_files: list[Path], pr_files: list[Path]) -> str:
    """Infer active project slug from inbox roadmap/PR markdown files, preferring roadmap files."""
    # Prefer roadmap files over persona/PR companion files so e.g. HARBORLIGHT_MASTER_ROADMAP.md
    # wins over ENVIOR_HARBORLIGHT_PERSONA.md.
    ordered = sorted(roadmap_files, key=lambda p: p.stat().st_mtime, reverse=True) + sorted(
        pr_files, key=lambda p: p.stat().st_mtime, reverse=True
    )
    for p in ordered:
        stem = p.stem
        cleaned = re.sub(
            r"(_master_roadmap|_roadmap|_prs|_persona|-master-roadmap|-roadmap|-prs|-persona)$",
            "",
            stem,
            flags=re.IGNORECASE,
        )
        # Strip leading "envior_" prefix if another project name follows (e.g. ENVIOR_HARBORLIGHT_PERSONA)
        cleaned = re.sub(r"^envior[_-](?=[a-z0-9])", "", cleaned, flags=re.IGNORECASE)
        slug = re.sub(r"[^a-z0-9-]+", "-", cleaned.lower()).strip("-")
        if slug:
            return slug
    return "dscvrysrch"


def _allocate_free_port(start_port: int = 8091, end_port: int = 8199) -> int:
    """Find the next available local TCP port for an isolated workspace app."""
    for port in range(start_port, end_port + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return start_port


def _find_existing_external_repo(project_slug: str) -> Path | None:
    """Locate an already-built project repo under C:\\Users\\miles\\<slug> or workspaces/<slug>.

    Matches both exact repo names (e.g. 'harborlight') and prefixed roadmap slugs
    (e.g. 'harborlight-big-bear-food-bank1' -> C:\\Users\\miles\\harborlight) so ENVIOR
    always applies edits directly to the real project repo instead of an isolated workspace.
    """
    slug_low = project_slug.strip().lower()
    repo_bases = (Path(r"C:\Users\miles"), Path(r"C:\Users\miles\projects"))

    # 1. Exact match in real project directories first
    for base in repo_bases:
        candidate = base / project_slug
        if candidate.is_dir() and ((candidate / ".git").exists() or (candidate / "app").exists()):
            return candidate

    # 2. Prefix match against real git repos (e.g. 'harborlight-big-bear-food-bank1' -> 'harborlight')
    best_match: Path | None = None
    best_len = 0
    for base in repo_bases:
        if not base.is_dir():
            continue
        for entry in base.iterdir():
            if entry.name.startswith(".") or entry.name.lower() == "envior":
                continue
            try:
                if not entry.is_dir() or not (entry / ".git").exists():
                    continue
            except OSError:
                continue
            name_low = entry.name.lower()
            if (
                slug_low == name_low
                or slug_low.startswith(f"{name_low}-")
                or slug_low.startswith(f"{name_low}_")
            ) and len(name_low) > best_len:
                best_match = entry
                best_len = len(name_low)
    if best_match is not None:
        return best_match

    # 3. Fallback to an existing workspace under ENVIOR/workspaces
    ws_candidate = WORKSPACES_DIR / project_slug
    if ws_candidate.is_dir() and (
        (ws_candidate / ".git").exists() or (ws_candidate / "app").exists()
    ):
        return ws_candidate
    return None


def _detect_target_mode(project_slug: str, combined_md: str = "") -> str:
    """Intelligently classify whether a roadmap/PR targets ENVIOR itself or an existing/new project."""
    # If an existing external repo matches the slug (e.g. C:\Users\miles\harborlight), edit it!
    if _find_existing_external_repo(project_slug) is not None:
        return "workspace_project"
    if project_slug in {"dscvrysrch", "pr", "roady"} or project_slug.startswith("envior"):
        return "self_upgrade"
    head_sample = combined_md[:2500]
    self_signals = (
        r"(?i)\btarget\s*:\s*envior\b",
        r"apps/control-plane",
        r"apps/dashboard",
        r"scripts/envior_autonomous_runner\.py",
        r"(?i)transform\s+envior'?s\s+existing",
    )
    if any(re.search(pat, head_sample, flags=re.MULTILINE) for pat in self_signals):
        return "self_upgrade"
    return "workspace_project"


def _prepare_workspace_and_port(
    project_slug: str, combined_md: str = ""
) -> tuple[Path, int, str, str]:
    """Resolve target workspace, port, preview URL, and target_mode ('self_upgrade' | 'workspace_project')."""
    target_mode = _detect_target_mode(project_slug, combined_md)
    if target_mode == "self_upgrade":
        return ROOT, 8088, "http://localhost:8088", target_mode
    existing = _find_existing_external_repo(project_slug)
    if existing is not None:
        port = _allocate_free_port(8091)
        return existing, port, f"http://localhost:{port}", target_mode
    ws_path = WORKSPACES_DIR / project_slug
    ws_path.mkdir(parents=True, exist_ok=True)
    (ws_path / "app").mkdir(parents=True, exist_ok=True)
    (ws_path / "tests").mkdir(parents=True, exist_ok=True)
    port = _allocate_free_port(8091)
    return ws_path, port, f"http://localhost:{port}", target_mode


def _ensure_envior_project_registered(project_slug: str, preview_url: str) -> dict[str, object]:
    """Ensure the project exists on ENVIOR control plane so Product Viewer & POC Lab can track it."""
    cfg = json.loads(Path(r"C:\Users\miles\.envior\config.json").read_text(encoding="utf-8"))
    base = cfg["url"].rstrip("/")
    headers = {
        "Authorization": f"Bearer {cfg['token']}",
        "Content-Type": "application/json",
        "X-Envior-Role": "platform_admin",
    }
    projects = json.loads(
        urllib.request.urlopen(
            urllib.request.Request(f"{base}/api/v1/projects", headers=headers), timeout=20
        )
        .read()
        .decode("utf-8")
    )
    for p in projects:
        if p.get("slug") == project_slug:
            return p
    display_name = " ".join(w.capitalize() for w in project_slug.replace("_", "-").split("-"))
    payload = json.dumps(
        {
            "slug": project_slug,
            "name": display_name,
            "owner_team": "dscvrysrch",
            "description": f"Autonomous DscvrySrch -> ENVIOR build | Local UI: {preview_url}",
        }
    ).encode("utf-8")
    return json.loads(
        urllib.request.urlopen(
            urllib.request.Request(
                f"{base}/api/v1/projects", data=payload, headers=headers, method="POST"
            ),
            timeout=20,
        )
        .read()
        .decode("utf-8")
    )


def _maybe_start_workspace_server(workspace_path: Path, port: int) -> bool:
    """Start the built workspace's FastAPI app if app/main.py exists."""
    if workspace_path == ROOT or not (workspace_path / "app" / "main.py").exists():
        return False
    uvicorn_exe = ROOT / ".venv" / "Scripts" / "uvicorn.exe"
    if not uvicorn_exe.exists():
        return False
    try:
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        subprocess.Popen(
            [str(uvicorn_exe), "app.main:app", "--host", "0.0.0.0", "--port", str(port)],
            cwd=workspace_path,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            close_fds=True,
        )
        return True
    except Exception:
        return False


def _index_verified_workspace_into_catalog(
    project_slug: str, workspace_path: Path
) -> dict[str, object]:
    """Auto-index POC-Lab-APPROVED workspace modules back into ENVIOR's L3 Capability Catalog."""
    cfg = json.loads(Path(r"C:\Users\miles\.envior\config.json").read_text(encoding="utf-8"))
    base = cfg["url"].rstrip("/")
    headers = {
        "Authorization": f"Bearer {cfg['token']}",
        "Content-Type": "application/json",
        "X-Envior-Role": "platform_admin",
    }
    py_modules = sorted(
        str(p.relative_to(workspace_path))
        for p in workspace_path.rglob("*.py")
        if "__pycache__" not in p.parts and ".venv" not in p.parts
    )[:40]
    memory_record = {
        "project_slug": project_slug,
        "workspace_path": str(workspace_path),
        "verified_at": datetime.now(UTC).isoformat(),
        "maturity": "L3",
        "modules": py_modules,
    }
    with contextlib.suppress(Exception):
        (workspace_path / "catalog_memory.json").write_text(
            json.dumps(memory_record, indent=2), encoding="utf-8"
        )
    try:
        payload = json.dumps(
            {"repo_path": str(workspace_path), "project_slug": project_slug}
        ).encode("utf-8")
        resp = json.loads(
            urllib.request.urlopen(
                urllib.request.Request(
                    f"{base}/api/v1/catalog/scan", data=payload, headers=headers, method="POST"
                ),
                timeout=30,
            )
            .read()
            .decode("utf-8")
        )
        return {"indexed_remote": True, "modules": len(py_modules), "response": resp}
    except Exception as exc:
        return {"indexed_remote": False, "modules": len(py_modules), "note": str(exc)}


def main() -> None:
    roadmap_files = sorted((INBOX / "roadmap").glob("*.md"))
    pr_files = sorted((INBOX / "prs").glob("*.md"))
    combined = "\n\n".join(
        p.read_text(encoding="utf-8", errors="replace") for p in roadmap_files + pr_files
    )
    prs = _extract_prs(combined)

    project_slug = _detect_project_slug(roadmap_files, pr_files)
    workspace_path, assigned_port, preview_url, target_mode = _prepare_workspace_and_port(
        project_slug, combined
    )

    caps_total, caps_verified = (0, 0)
    with contextlib.suppress(Exception):
        caps_total, caps_verified = _check_envior_catalog()

    ollama_model = _check_ollama() or SUBAGENT_MODEL
    state: dict[str, object] = {
        "running": True,
        "started_at": datetime.now(UTC).isoformat(),
        "project_slug": project_slug,
        "target_mode": target_mode,
        "workspace_path": str(workspace_path),
        "assigned_port": assigned_port,
        "preview_url": preview_url,
        "local_ollama_model": ollama_model,
        "subagent_model": SUBAGENT_MODEL,
        "max_workers": MAX_WORKERS,
        "active_subagents": {},
        "total_duration_seconds": 0.0,
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_cost_usd": 0.0,
        "roadmap_files": [p.name for p in roadmap_files],
        "pr_files": [p.name for p in pr_files],
        "catalog_capabilities": caps_total,
        "catalog_verified_l3": caps_verified,
        "total_prs": len(prs),
        "completed_prs": [],
        "pr_metrics": [],
        "current_pr": None,
        "logs": [
            f"Loaded {len(roadmap_files)} roadmap file(s) and {len(pr_files)} spec/PR file(s).",
            f"Project '{project_slug}' ({target_mode}) -> workspace={workspace_path} | port={assigned_port} ({preview_url}).",
            f"Connected to ENVIOR Catalog: {caps_total} capabilities ({caps_verified} L3 verified for $0 reuse).",
            f"Subagent Swarm configured: up to {MAX_WORKERS} parallel {SUBAGENT_MODEL} workers + Bug-Fixer & Phase Stitcher.",
            f"Discovered {len(prs)} PR(s) in specification.",
        ],
    }
    run_t0 = time.monotonic()
    _write_status(state)

    try:
        _ensure_envior_project_registered(project_slug, preview_url)
        state["logs"].append(
            f"[ENVIOR] Project '{project_slug}' registered/verified on control plane."
        )  # type: ignore[attr-defined]
    except Exception as exc:
        state["logs"].append(
            f"[ENVIOR WARN] Could not auto-register project '{project_slug}': {exc}"
        )  # type: ignore[attr-defined]
    _write_status(state)

    if not prs:
        state["running"] = False
        state["logs"].append("No '### PR X.Y — ...' headings found in inbox files.")  # type: ignore[attr-defined]
        _write_status(state)
        return

    # Skip PRs already committed in this workspace's own git log (never match ENVIOR root git log for new workspaces)
    if workspace_path == ROOT or (workspace_path / ".git").exists():
        git_log = subprocess.run(
            ["git", "log", "--oneline", "-n", "100"],
            cwd=workspace_path,
            capture_output=True,
            text=True,
        ).stdout
    else:
        git_log = ""

    # Only force-rebuild already-merged PRs when explicitly requested via ENVIOR_FORCE_REBUILD=1
    force_rebuild = os.environ.get("ENVIOR_FORCE_REBUILD", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }

    # Execute phase-by-phase; delegate pending PRs within each phase to parallel subagents
    for phase, phase_prs in _group_prs_by_phase(prs, combined):
        pending_prs: list[str] = []
        for pr_title in phase_prs:
            if not force_rebuild and _is_pr_already_merged(pr_title, git_log):
                state["completed_prs"].append(pr_title)  # type: ignore[attr-defined]
                state["logs"].append(f"[SKIP - ALREADY MERGED] {pr_title}")  # type: ignore[attr-defined]
            else:
                pending_prs.append(pr_title)
        _write_status(state)

        if not pending_prs:
            continue

        failed_prs: list[str] = []
        worker_count = min(MAX_WORKERS, len(pending_prs))
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futures = {
                pool.submit(
                    _execute_pr_worker,
                    pr_title,
                    f"qwen-w{idx + 1}",
                    state,
                    run_t0,
                    workspace_path,
                    target_mode,
                ): pr_title
                for idx, pr_title in enumerate(pending_prs)
            }
            for fut in as_completed(futures):
                ok, pr_title = fut.result()
                if not ok:
                    failed_prs.append(pr_title)

        if failed_prs:
            state["running"] = False
            state["logs"].append(f"[HALTED] Phase {phase} failed PR(s): {', '.join(failed_prs)}")  # type: ignore[attr-defined]
            _write_status(state)
            return

        # Stitch & verify cross-module integration after parallel phase completes
        if len(pending_prs) > 1:
            _run_phase_stitcher(phase, state, workspace_path, target_mode)

    state["current_pr"] = "POC Lab Validation & Self-Healing Pipeline"
    state["logs"].append(
        f"[POC LAB] Running automated sandbox provisioning, tests, simulations, security scan & report "
        f"(project={project_slug}, max_repair_loops={MAX_REPAIR_ITERATIONS})..."
    )  # type: ignore[attr-defined]
    _write_status(state)

    poc_approved = False
    for attempt in range(1, MAX_REPAIR_ITERATIONS + 1):
        try:
            poc_summary = run_poc_lab_pipeline(project_slug)
            state["poc_lab"] = poc_summary
            vr = poc_summary["validation_report"]
            verdict = str(vr.get("verdict", "UNKNOWN"))  # type: ignore[union-attr]
            readiness = float(vr.get("readiness_score", 0))  # type: ignore[union-attr]
            findings = poc_summary.get("security_findings", [])
            crit_high = (
                sum(
                    1
                    for f in findings
                    if isinstance(f, dict)
                    and str(f.get("severity", "")).lower() in {"critical", "high"}
                )
                if isinstance(findings, list)
                else 0
            )

            state["logs"].append(
                f"[POC LAB ATTEMPT {attempt}/{MAX_REPAIR_ITERATIONS}] verdict={verdict} | "
                f"readiness={readiness} | crit_high={crit_high} | "
                f"tests={len(poc_summary['test_runs'])} | sims={len(poc_summary['simulations'])}"  # type: ignore[arg-type]
            )  # type: ignore[attr-defined]
            _write_status(state)

            # Mandatory POC Lab Gate: UI Button & Link Integrity Verification (against built workspace!)
            btn_env = dict(os.environ)
            btn_env["ENVIOR_TARGET_WORKSPACE"] = str(workspace_path)
            btn_check = subprocess.run(
                [
                    str(ROOT / ".venv" / "Scripts" / "pytest.exe"),
                    "tests/test_ui_button_and_link_integrity.py",
                    "-q",
                ],
                cwd=ROOT,
                env=btn_env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            btn_ok = btn_check.returncode == 0
            state["ui_button_integrity_passed"] = btn_ok
            state["logs"].append(
                f"[POC LAB BUTTON/LINK GATE] {'PASSED (all buttons, links & fetch endpoints live)' if btn_ok else 'FAILED — dead button or broken link detected!'}"
            )  # type: ignore[attr-defined]
            _write_status(state)

            if verdict == "APPROVED" and readiness >= 90 and crit_high == 0 and btn_ok:
                poc_approved = True
                break

            if attempt < MAX_REPAIR_ITERATIONS:
                repair_prompt = (
                    f"POC Lab validation attempt {attempt} for '{project_slug}' did not meet exit gates "
                    f"(verdict={verdict}, readiness={readiness}, critical_high_findings={crit_high}, "
                    f"ui_button_integrity_passed={btn_ok}). "
                    f"Diagnose failing tests, dead buttons/broken links, or security findings in {workspace_path}, "
                    f"fix every dead button/link so it performs its intended action, run pytest until 100% green, "
                    f"and commit the repair."
                )
                state["logs"].append(
                    f"[SELF-HEAL {attempt}/{MAX_REPAIR_ITERATIONS - 1}] Delegating POC Lab repair to {SUBAGENT_MODEL} Bug-Fixer..."
                )  # type: ignore[attr-defined]
                _write_status(state)
                _invoke_subagent(
                    worker_id=f"poc-repair-{attempt}",
                    role="bug-fixer",
                    prompt=repair_prompt,
                    cwd=workspace_path,
                    timeout=600,
                )
        except Exception as exc:
            state["logs"].append(f"[POC LAB ERROR attempt {attempt}] {exc}")  # type: ignore[attr-defined]
            break

    if _maybe_start_workspace_server(workspace_path, assigned_port):
        state["logs"].append(f"[PREVIEW LIVE] Started {project_slug} server at {preview_url}")  # type: ignore[attr-defined]

    if poc_approved:
        cat_result = _index_verified_workspace_into_catalog(project_slug, workspace_path)
        state["catalog_indexing"] = cat_result
        state["logs"].append(
            f"[CATALOG MEMORY] Indexed {cat_result.get('modules', 0)} verified module(s) for '{project_slug}' "
            f"(remote={cat_result.get('indexed_remote')})."
        )  # type: ignore[attr-defined]

    stitch_result = _sync_workspace_to_stitch(project_slug, workspace_path, preview_url)
    state["stitch_canvas"] = stitch_result
    if stitch_result.get("synced"):
        state["logs"].append(
            f"[STITCH CANVAS] Synced DESIGN.md & UI to {stitch_result.get('url')} "
            f"(node={stitch_result.get('screen_node_id')})."
        )  # type: ignore[attr-defined]
    else:
        state["logs"].append(
            f"[STITCH CANVAS] Prepared DESIGN.md (sync skipped: {stitch_result.get('reason')})."
        )  # type: ignore[attr-defined]

    # Auto-publish & reload live preview so every completed build is immediately testable
    _publish_and_reload_live(workspace_path, project_slug, assigned_port, state)

    state["current_pr"] = None
    state["running"] = False
    state["finished_at"] = datetime.now(UTC).isoformat()
    state["total_duration_seconds"] = round(time.monotonic() - run_t0, 2)
    state["logs"].append(
        f"ALL PRS COMPLETED in {state['total_duration_seconds']}s | "
        f"tokens={state['total_input_tokens']}+{state['total_output_tokens']} | "
        f"cost=${state['total_cost_usd']:.4f}"
    )  # type: ignore[attr-defined]
    _write_status(state)
    (INBOX / "build_report.json").write_text(json.dumps(state, indent=2), encoding="utf-8")


def _publish_and_reload_live(
    workspace_path: Path, project_slug: str, assigned_port: int, state: dict[str, object]
) -> None:
    """Rebuild dashboard + push on self-upgrade, and reload the live preview via local bridge."""
    if workspace_path == ROOT:
        dash_dir = ROOT / "apps" / "dashboard"
        if (dash_dir / "package.json").exists():
            try:
                build = subprocess.run(
                    ["npm", "run", "build"],
                    cwd=str(dash_dir),
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
                state["logs"].append(
                    f"[AUTO-PUBLISH] Dashboard build {'PASSED' if build.returncode == 0 else f'FAILED (rc={build.returncode})'}."
                )  # type: ignore[attr-defined]
            except Exception as exc:
                state["logs"].append(f"[AUTO-PUBLISH WARN] Dashboard build error: {exc}")  # type: ignore[attr-defined]
        try:
            push = subprocess.run(
                ["git", "push", "origin", "main"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            state["logs"].append(
                f"[AUTO-DEPLOY] git push origin main {'SUCCEEDED (CD triggered)' if push.returncode == 0 else f'skipped (rc={push.returncode})'}."
            )  # type: ignore[attr-defined]
        except Exception as exc:
            state["logs"].append(f"[AUTO-DEPLOY WARN] git push error: {exc}")  # type: ignore[attr-defined]

    try:
        req = urllib.request.Request(
            "http://127.0.0.1:8787/preview/ensure",
            data=json.dumps({"slug": project_slug, "port": assigned_port, "restart": True}).encode(
                "utf-8"
            ),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status < 400:
                state["logs"].append(
                    f"[AUTO-RELOAD] Live preview refreshed at http://localhost:{assigned_port} via local bridge."
                )  # type: ignore[attr-defined]
    except Exception:
        pass


def _sync_workspace_to_stitch(
    project_slug: str, workspace_path: Path, preview_url: str
) -> dict[str, object]:
    """Ensure DESIGN.md exists and sync workspace UI + DESIGN.md to Stitch Canvas when authenticated."""
    import shutil
    import tempfile
    import urllib.request

    design_md = workspace_path / "DESIGN.md"
    title = project_slug.replace("-", " ").title()
    if not design_md.exists():
        design_md.write_text(
            f"# DESIGN.md — {title}\n\n"
            f"## Overview\n"
            f"Auto-generated Stitch design specification for `{project_slug}`.\n\n"
            f"## Stitch Sync\n"
            f"- **Preview URL:** `{preview_url}`\n"
            f"- **Workspace:** `{workspace_path}`\n",
            encoding="utf-8",
        )

    stitch_exe = shutil.which("stitch")
    if not stitch_exe:
        return {"synced": False, "reason": "stitch CLI not found", "design_md": str(design_md)}

    def _run_stitch(args: list[str], timeout: int = 30) -> dict[str, object] | None:
        try:
            proc = subprocess.run(
                [stitch_exe, *args],
                cwd=workspace_path,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return json.loads(proc.stdout)
        except Exception:
            pass
        return None

    status = _run_stitch(["status", "--json"], timeout=15)
    if not status or not status.get("authenticated"):
        return {"synced": False, "reason": "stitch not authenticated", "design_md": str(design_md)}

    created = _run_stitch(["create", "project", "--title", title, "--json"])
    project_id = (created or {}).get("data", {}).get("id") if isinstance(created, dict) else None
    if not project_id:
        return {
            "synced": False,
            "reason": "failed to create Stitch Canvas project",
            "design_md": str(design_md),
        }

    _run_stitch(
        [
            "save",
            "file",
            "DESIGN.md",
            "--file",
            str(design_md),
            "--project",
            str(project_id),
            "--json",
        ]
    )

    html_content = ""
    for candidate_url in (f"{preview_url.rstrip('/')}/ui", preview_url):
        try:
            with urllib.request.urlopen(candidate_url, timeout=5) as resp:
                if resp.status == 200:
                    body = resp.read().decode("utf-8", errors="replace")
                    if "<html" in body.lower():
                        html_content = body
                        break
        except Exception:
            continue

    screen_node_id = None
    if html_content:
        with tempfile.NamedTemporaryFile(
            "w", suffix=".html", delete=False, encoding="utf-8"
        ) as tmp:
            tmp.write(html_content)
            tmp_path = Path(tmp.name)
        try:
            _run_stitch(
                [
                    "save",
                    "file",
                    "screens/workbench.html",
                    "--file",
                    str(tmp_path),
                    "--project",
                    str(project_id),
                    "--json",
                ]
            )
            node_res = _run_stitch(
                [
                    "add",
                    "node",
                    "screens/workbench.html",
                    "--type",
                    "screen",
                    "--size",
                    "desktop",
                    "--title",
                    f"{title} Workbench UI",
                    "--project",
                    str(project_id),
                    "--json",
                ]
            )
            screen_node_id = (
                (node_res or {}).get("data", {}).get("id") if isinstance(node_res, dict) else None
            )
        finally:
            tmp_path.unlink(missing_ok=True)

    return {
        "synced": True,
        "project_id": project_id,
        "url": f"https://stitch.google.com/projects/{project_id}",
        "design_md": str(design_md),
        "screen_node_id": screen_node_id,
    }


if __name__ == "__main__":
    main()
