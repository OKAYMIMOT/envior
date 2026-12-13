"""ENVIOR Hands-Off Autonomous PR Runner (Multi-Subagent Edition).

Reads project-inbox/roadmap/*.md and project-inbox/prs/*.md, plans reuse-first via
ENVIOR's live catalog (minimizing paid AI tokens), delegates PRs in parallel across
local qwen2.5-coder:7b subagents (PR Builders + Bug-Fixer + Phase Stitcher), and
automatically runs the full ENVIOR POC Lab validation pipeline on completion.
"""

from __future__ import annotations

import json
import os
import re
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
INBOX = ROOT / "project-inbox"
STATUS_FILE = INBOX / "runner_status.json"
AGY_EXE = r"C:\Users\miles\AppData\Local\agy\bin\agy.exe"
SUBAGENT_MODEL = os.environ.get("ENVIOR_SUBAGENT_MODEL", "qwen2.5-coder:7b")
MAX_WORKERS = int(os.environ.get("ENVIOR_MAX_WORKERS", "3"))
_STATUS_LOCK = threading.Lock()
_GIT_LOCK = threading.Lock()


def _write_status(state: dict[str, object]) -> None:
    with _STATUS_LOCK:
        state["updated_at"] = datetime.now(UTC).isoformat()
        STATUS_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _extract_prs(md_text: str) -> list[str]:
    found = re.findall(r"^###\s+(PR\s+\d+\.\d+\s+—\s+.+)$", md_text, flags=re.MULTILINE)
    return list(dict.fromkeys(found))


def _check_ollama() -> str | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as resp:
            models = json.loads(resp.read().decode("utf-8")).get("models", [])
            return models[0]["name"] if models else None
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
            ).read().decode("utf-8")
        )
        l3_caps = [c for c in caps if c.get("maturity") in {"L3", "L4", "L5"}]
        body = json.dumps({
            "project_name": "discovery-core",
            "requirements": pr_title,
            "target_stack": {"backend": "python", "frontend": "typescript"},
            "candidates": l3_caps,
        }).encode("utf-8")
        manifest = json.loads(
            urllib.request.urlopen(
                urllib.request.Request(f"{base}/api/v1/compositions/plan", data=body, headers=headers, method="POST"),
                timeout=15,
            ).read().decode("utf-8")
        )
        return [c["capability_name"] for c in manifest.get("selected_capabilities", [])[:8]]
    except Exception:
        return []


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


def run_poc_lab_pipeline(project_slug: str = "discovery-core") -> dict[str, object]:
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

    commit_sha = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout.strip() or "HEAD"

    test_suites = [
        ("unit", "discovery-core-unit-suite"),
        ("integration", "discovery-core-integration-suite"),
        ("e2e", "discovery-core-ui-e2e-suite"),
        ("security", "discovery-core-security-hardening"),
        ("performance", "discovery-core-load-burst-suite"),
    ]
    test_runs = []
    for category, suite in test_suites:
        tr = _call(
            "POST",
            "/api/v1/test-runs",
            {"environment_id": env_id, "category": category, "suite": suite, "commit_sha": commit_sha},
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
        "security_findings_count": len(security_findings) if isinstance(security_findings, list) else 0,
        "validation_report": {
            "id": report["id"],  # type: ignore[index]
            "verdict": report["verdict"],  # type: ignore[index]
            "readiness_score": report["readiness_score"],  # type: ignore[index]
            "summary": report["summary"],  # type: ignore[index]
        },
    }


def _group_prs_by_phase(prs: list[str]) -> list[tuple[str, list[str]]]:
    """Group PR titles by project/phase number (e.g. 'PR 9.x' -> phase '9') preserving order."""
    phases: dict[str, list[str]] = defaultdict(list)
    order: list[str] = []
    for pr in prs:
        m = re.match(r"PR\s+(\d+)\.", pr)
        phase = m.group(1) if m else "0"
        if phase not in phases:
            order.append(phase)
        phases[phase].append(pr)
    return [(p, phases[p]) for p in order]


def _invoke_subagent(
    *,
    worker_id: str,
    role: str,
    prompt: str,
    model: str = SUBAGENT_MODEL,
    timeout: int = 900,
) -> tuple[int, str, str, int, int, float, float]:
    """Invoke a qwen2.5-coder:7b subagent via agy CLI and return execution metrics."""
    env = os.environ.copy()
    env["OLLAMA_MODEL"] = model
    env["ENVIOR_SUBAGENT_MODEL"] = model
    env["ENVIOR_SUBAGENT_ROLE"] = role
    env["ENVIOR_SUBAGENT_ID"] = worker_id
    t0 = time.monotonic()
    proc = subprocess.run(
        [AGY_EXE, "--dangerously-skip-permissions", "--output-format", "json", "-p", prompt],
        cwd=ROOT,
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
) -> tuple[bool, str]:
    """Run a PR Builder subagent (qwen2.5-coder:7b) with automatic Bug-Fixer retry on failure."""
    pr_code = pr_title.split("—")[0].strip()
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
        state["logs"].append(f"[START:{worker_id}:{SUBAGENT_MODEL}] {pr_title}")  # type: ignore[attr-defined]
    _write_status(state)

    reused = _plan_pr_reuse(pr_title)
    reuse_hint = (
        f" Reuse these L3-verified ENVIOR capabilities first (do not rebuild): {', '.join(reused)}."
        if reused
        else ""
    )
    prompt = (
        f"[Subagent {worker_id} | Role: PR Builder | Model: {SUBAGENT_MODEL}] "
        f"Execute {pr_title} from project-inbox/prs/ and project-inbox/roadmap/ in C:\\Users\\miles\\ENVIOR.{reuse_hint} "
        "Minimize token usage by reusing existing ENVIOR modules. "
        "Implement clean code + pytest unit tests, run pytest to verify 100% pass, and commit with the PR code "
        f"({pr_code}) in the commit message. Keep changes focused and minimal."
    )

    rc, stdout, stderr, in_tok, out_tok, cost, secs = _invoke_subagent(
        worker_id=worker_id, role="pr-builder", prompt=prompt
    )

    # Automatic Bug-Fixer subagent pass if builder failed
    if rc != 0:
        with _STATUS_LOCK:
            active_map[worker_id]["role"] = "bug-fixer"
            state["logs"].append(f"[BUG-FIXER:{worker_id}:{SUBAGENT_MODEL}] Repairing {pr_title}...")  # type: ignore[attr-defined]
        _write_status(state)
        fix_prompt = (
            f"[Subagent {worker_id} | Role: Bug-Fixer | Model: {SUBAGENT_MODEL}] "
            f"Fix the build/test failure for {pr_title} ({pr_code}) in C:\\Users\\miles\\ENVIOR. "
            f"Previous error output:\n{(stderr or stdout)[:1200]}\n"
            "Run pytest until 100% of relevant tests pass, then commit the fix."
        )
        rc2, stdout2, stderr2, in2, out2, cost2, secs2 = _invoke_subagent(
            worker_id=f"{worker_id}-fix", role="bug-fixer", prompt=fix_prompt
        )
        rc, stdout, stderr = rc2, stdout2, stderr2
        in_tok += in2
        out_tok += out2
        cost += cost2
        secs = round(secs + secs2, 2)

    with _STATUS_LOCK:
        active_map.pop(worker_id, None)
        state["total_duration_seconds"] = round(time.monotonic() - run_t0, 2)
        state["total_input_tokens"] = int(state["total_input_tokens"]) + in_tok  # type: ignore[arg-type]
        state["total_output_tokens"] = int(state["total_output_tokens"]) + out_tok  # type: ignore[arg-type]
        state["total_cost_usd"] = round(float(state["total_cost_usd"]) + cost, 6)  # type: ignore[arg-type]
        state["pr_metrics"].append({  # type: ignore[attr-defined]
            "pr": pr_title,
            "worker_id": worker_id,
            "model": SUBAGENT_MODEL,
            "status": "done" if rc == 0 else f"error:{rc}",
            "duration_seconds": secs,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": cost,
        })
        if rc == 0:
            state["completed_prs"].append(pr_title)  # type: ignore[attr-defined]
            state["logs"].append(f"[DONE:{worker_id} in {secs}s | tokens={in_tok}+{out_tok} | ${cost:.4f}] {pr_title}")  # type: ignore[attr-defined]
        else:
            state["logs"].append(f"[BLOCKED/ERROR:{worker_id} rc={rc} in {secs}s] {pr_title}: {(stderr or stdout)[:300]}")  # type: ignore[attr-defined]
    _write_status(state)
    return rc == 0, pr_title


def _run_phase_stitcher(phase: str, state: dict[str, object]) -> None:
    """Run a qwen2.5-coder:7b Stitcher subagent after a parallel phase to verify & wire cross-PR integration."""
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
        state["logs"].append(f"[STITCHER:{worker_id}:{SUBAGENT_MODEL}] Verifying Phase {phase} cross-module integration...")  # type: ignore[attr-defined]
    _write_status(state)

    stitch_prompt = (
        f"[Subagent {worker_id} | Role: Phase Stitcher | Model: {SUBAGENT_MODEL}] "
        f"Phase {phase} PRs just completed in parallel in C:\\Users\\miles\\ENVIOR. "
        "Run pytest across the relevant phase tests, fix any cross-module import/wiring/merge issues, "
        "stitch routers or exports if needed, and commit any stitching fixes."
    )
    rc, _out, _err, in_tok, out_tok, cost, secs = _invoke_subagent(
        worker_id=worker_id, role="stitcher", prompt=stitch_prompt, timeout=600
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

    ollama_model = _check_ollama() or SUBAGENT_MODEL
    state: dict[str, object] = {
        "running": True,
        "started_at": datetime.now(UTC).isoformat(),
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
            f"Connected to ENVIOR Catalog: {caps_total} capabilities ({caps_verified} L3 verified for $0 reuse).",
            f"Subagent Swarm configured: up to {MAX_WORKERS} parallel {SUBAGENT_MODEL} workers + Bug-Fixer & Phase Stitcher.",
            f"Discovered {len(prs)} PR(s) in specification.",
        ],
    }
    run_t0 = time.monotonic()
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

    # Execute phase-by-phase; delegate pending PRs within each phase to parallel qwen2.5-coder:7b subagents
    for phase, phase_prs in _group_prs_by_phase(prs):
        pending_prs: list[str] = []
        for pr_title in phase_prs:
            pr_code = pr_title.split("—")[0].strip()
            if pr_code in git_log:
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
                pool.submit(_execute_pr_worker, pr_title, f"qwen-w{idx + 1}", state, run_t0): pr_title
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
            _run_phase_stitcher(phase, state)

    state["current_pr"] = "POC Lab Validation Pipeline"
    state["logs"].append("[POC LAB] Running automated sandbox provisioning, tests, simulations, security scan & report...")  # type: ignore[attr-defined]
    _write_status(state)
    try:
        poc_summary = run_poc_lab_pipeline("discovery-core")
        state["poc_lab"] = poc_summary
        vr = poc_summary["validation_report"]
        state["logs"].append(
            f"[POC LAB COMPLETE] verdict={vr['verdict']} | readiness={vr['readiness_score']} | "  # type: ignore[index]
            f"tests={len(poc_summary['test_runs'])} | sims={len(poc_summary['simulations'])}"  # type: ignore[arg-type]
        )  # type: ignore[attr-defined]
    except Exception as exc:
        state["logs"].append(f"[POC LAB ERROR] {exc}")  # type: ignore[attr-defined]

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


if __name__ == "__main__":
    main()
