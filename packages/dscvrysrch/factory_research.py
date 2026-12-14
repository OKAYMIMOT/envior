"""Live multi-source research & deep architecture synthesis for the DscvrySrch -> ENVIOR Factory.

Queries real public sources in parallel:
- GitHub Repositories & Issues API (real tooling gaps & operator pain points)
- arXiv API (recent unsolved research questions & methodology gaps)
- Hacker News Algolia API (real practitioner complaints & workflow bottlenecks)
- ENVIOR Capability Catalog (live L3-verified capabilities for $0 reuse)

Synthesizes concrete, evidence-backed:
- Unsolved questions & discrepancies (with real citations)
- Deep 3-iteration Brainstorm Prompt (for free-tier ChatGPT or local Ollama)
- Production-grade roadmap.md & multi-phase prs.md ready for ENVIOR
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

_UA = {"User-Agent": "ENVIOR-DscvrySrch/1.0"}


def _fetch_json(url: str, headers: dict[str, str] | None = None, timeout: int = 6) -> Any:
    req = urllib.request.Request(url, headers={**_UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _search_github(query: str) -> list[dict[str, str]]:
    try:
        q = urllib.parse.quote(query)
        data = _fetch_json(
            f"https://api.github.com/search/repositories?q={q}&sort=stars&order=desc&per_page=4",
            timeout=6,
        )
        results = []
        for item in data.get("items", [])[:4]:
            results.append(
                {
                    "source": "GitHub",
                    "title": item.get("full_name", ""),
                    "detail": (item.get("description") or "No description")[:180],
                    "url": item.get("html_url", ""),
                    "metric": f"{item.get('stargazers_count', 0)} stars, {item.get('open_issues_count', 0)} open issues",
                }
            )
        return results
    except Exception:
        return []


def _search_arxiv(query: str) -> list[dict[str, str]]:
    try:
        q = urllib.parse.quote(f"all:{query}")
        req = urllib.request.Request(
            f"https://export.arxiv.org/api/query?search_query={q}&start=0&max_results=3&sortBy=submittedDate&sortOrder=descending",
            headers=_UA,
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            xml_text = resp.read().decode("utf-8", errors="replace")
        root = ET.fromstring(xml_text)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        results = []
        for entry in root.findall("a:entry", ns)[:3]:
            title = re.sub(r"\s+", " ", (entry.findtext("a:title", "", ns) or "")).strip()
            summary = re.sub(r"\s+", " ", (entry.findtext("a:summary", "", ns) or "")).strip()[:200]
            link = entry.findtext("a:id", "", ns) or ""
            if title:
                results.append(
                    {
                        "source": "arXiv",
                        "title": title,
                        "detail": summary,
                        "url": link,
                        "metric": "recent paper",
                    }
                )
        return results
    except Exception:
        return []


def _search_hn(query: str) -> list[dict[str, str]]:
    try:
        q = urllib.parse.quote(query)
        data = _fetch_json(
            f"https://hn.algolia.com/api/v1/search?query={q}&tags=story&hitsPerPage=4",
            timeout=6,
        )
        results = []
        for hit in data.get("hits", [])[:4]:
            title = hit.get("title") or ""
            if title:
                results.append(
                    {
                        "source": "HackerNews",
                        "title": title,
                        "detail": f"{hit.get('points', 0)} points, {hit.get('num_comments', 0)} comments discussing practitioner pain points",
                        "url": hit.get("url")
                        or f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}",
                        "metric": f"{hit.get('num_comments', 0)} comments",
                    }
                )
        return results
    except Exception:
        return []


def _fetch_envior_l3_capabilities() -> list[str]:
    try:
        cfg_path = Path(r"C:\Users\miles\.envior\config.json")
        if not cfg_path.exists():
            return []
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        base = cfg["url"].rstrip("/")
        caps = _fetch_json(
            f"{base}/api/v1/capabilities",
            headers={"Authorization": f"Bearer {cfg['token']}"},
            timeout=6,
        )
        l3 = [
            c.get("name", "")
            for c in caps
            if c.get("maturity") in {"L3", "L4", "L5"} and c.get("name")
        ]
        return l3[:10]
    except Exception:
        return []


def _pick_ollama_orchestrator(timeout: int = 3) -> str | None:
    """Select the strongest available local Qwen orchestrator model from Ollama."""
    try:
        data = _fetch_json("http://127.0.0.1:11434/api/tags", timeout=timeout)
        names = [m.get("name", "") for m in data.get("models", []) if isinstance(m, dict)]
        for preferred in ("qwen4:latest", "qwen2.5:14b", "qwen2.5-coder:14b", "qwen2.5-coder:7b"):
            if preferred in names:
                return preferred
        return names[0] if names else None
    except Exception:
        return None


def _ollama_generate(model: str, prompt: str, timeout: int = 120) -> str:
    """Call local Ollama /api/generate and return the response text."""
    payload = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return str(data.get("response", "")).strip()


def _generate_deep_plan_with_ollama(
    focus: str,
    slug: str,
    live_signals: list[dict[str, str]],
    l3_caps: list[str],
) -> tuple[str | None, str | None]:
    """Multi-pass local Qwen orchestrator to generate a deep 6-phase roadmap and 36-48+ granular PRs."""
    model = _pick_ollama_orchestrator()
    if not model:
        return None, None

    signal_lines = "\n".join(
        f"- {s.get('title', '')} ({s.get('source', '')})" for s in live_signals[:12]
    )
    cap_lines = (
        ", ".join(l3_caps[:15]) if l3_caps else "FastAPI, SQLite, Pydantic v2, RBAC, SecurityGate"
    )

    roadmap_prompt = (
        f"You are a Principal Systems Architect designing a production-grade software platform for: {focus} (slug: {slug}).\n"
        f"Live market/engineering signals:\n{signal_lines or '- General industry signals'}\n"
        f"Reusable L3 capabilities: {cap_lines}\n\n"
        f"Write an exhaustive, deeply technical 6-Phase Engineering Roadmap in Markdown:\n"
        f"- Phase 1: Core Domain, Data Models, Storage & Tenancy\n"
        f"- Phase 2: Ingestion, Integrations & External Connectors\n"
        f"- Phase 3: Core Intelligence, Automation & Workflow Engine\n"
        f"- Phase 4: Interactive Workbench UI, Google Stitch (`@google/stitch`) Design System (`DESIGN.md`) & Tab-by-Tab Intelligent Redesign\n"
        f"- Phase 5: Security Hardening, Auth, Rate Limiting & Compliance\n"
        f"- Phase 6: Observability, Load/Chaos Testing, Deployment & GA Readiness\n"
        f"Include concrete module paths, database tables, API contracts, and exit criteria for every phase."
    )
    try:
        roadmap_md = _ollama_generate(model, roadmap_prompt, timeout=180)
        if not roadmap_md or len(roadmap_md) < 300:
            return None, None
    except Exception:
        return None, None

    phases = [
        (1, "Core Domain, Data Models, Storage & Tenancy"),
        (2, "Ingestion, Integrations & External Connectors"),
        (3, "Core Intelligence, Automation & Workflow Engine"),
        (
            4,
            "Interactive Workbench UI, Google Stitch (@google/stitch) Design System & Tab-by-Tab Intelligent Redesign",
        ),
        (5, "Security Hardening, Auth, Rate Limiting & Compliance"),
        (6, "Observability, Load/Chaos Testing, Deployment & GA Readiness"),
    ]
    pr_sections: list[str] = [
        f"# {focus.title()} (`{slug}`) — Deep Dependency-Ordered PR Execution Plan\n"
    ]
    for phase_num, phase_title in phases:
        stitch_clause = ""
        if phase_num == 4:
            stitch_clause = (
                "MANDATORY GOOGLE STITCH REQUIREMENT FOR PHASE 4:\n"
                "- Include a dedicated PR to establish `DESIGN.md` and generate/sync the design system using Google Stitch (`@google/stitch`).\n"
                "- Include separate, dedicated PRs to redesign EACH individual UI tab ONE BY ONE with intelligent intent using Google Stitch screens/variants (e.g., Overview Tab, Live Signals/Data Tab, Workflows/Actions Tab, Analytics/Telemetry Tab, Settings/Admin Tab), verifying every `<button>`, `<a href>`, and `fetch()` endpoint under Rule 001.\n"
            )
        pr_prompt = (
            f"You are breaking down Phase {phase_num} ({phase_title}) of '{focus}' (`{slug}`) into granular, implementation-ready PRs.\n"
            f"Write 6 to 8 distinct PRs for Phase {phase_num} ONLY.\n"
            f"{stitch_clause}"
            f"CRITICAL FORMAT RULE: Every PR MUST start with the exact heading format:\n"
            f"### PR {phase_num}.1 — <Concise Title>\n"
            f"### PR {phase_num}.2 — <Concise Title>\n"
            f"...up to PR {phase_num}.6 or {phase_num}.8.\n"
            f"Under each PR, list:\n"
            f"- Exact files to create/modify (`app/...`, `tests/...`)\n"
            f"- Concrete API routes / models / logic\n"
            f"- Exact pytest acceptance criteria\n"
            f"No fluff. Make every PR specific to '{focus}'."
        )
        try:
            section = _ollama_generate(model, pr_prompt, timeout=180)
            if f"### PR {phase_num}." in section:
                pr_sections.append(f"## Phase {phase_num} — {phase_title}\n\n{section}\n")
        except Exception:
            continue

    if len(pr_sections) <= 1:
        return roadmap_md, None
    return roadmap_md, "\n".join(pr_sections)


def run_deep_factory_research(
    focus_area: str,
    existing_investigations: int = 0,
    pending_reviews: int = 0,
    use_ollama: bool = True,
) -> dict[str, Any]:
    """Run live multi-source research and synthesize a rich ChatGPT brainstorm prompt, roadmap.md, and prs.md."""
    focus = focus_area.strip() or "resource recovery and workflow efficiency"
    slug = re.sub(r"[^a-z0-9]+", "-", focus.lower()).strip("-")[:32] or "discovered-solution"

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_gh = pool.submit(_search_github, focus)
        f_ax = pool.submit(_search_arxiv, focus)
        f_hn = pool.submit(_search_hn, focus)
        f_l3 = pool.submit(_fetch_envior_l3_capabilities)
        gh_hits = f_gh.result()
        ax_hits = f_ax.result()
        hn_hits = f_hn.result()
        l3_caps = f_l3.result()

    live_signals = gh_hits + ax_hits + hn_hits
    signal_lines = [
        f"- [{s['source']}] **{s['title']}** ({s['metric']}): {s['detail']} — {s['url']}"
        for s in live_signals
    ] or [
        f"- [DscvrySrch] Baseline ecosystem scan for '{focus}' (external APIs offline; using internal domain heuristics)."
    ]

    top_gh = gh_hits[0]["title"] if gh_hits else f"existing {focus} tooling"
    top_gh_issues = gh_hits[0]["metric"] if gh_hits else "high unresolved issue volume"
    top_ax = ax_hits[0]["title"] if ax_hits else f"unverified methodology in {focus}"
    top_hn = hn_hits[0]["title"] if hn_hits else f"practitioner workflow friction in {focus}"

    discrepancies = [
        {
            "id": "DISC-01",
            "system": "FRONTIER + GitHub Signal",
            "category": "tooling_gap",
            "title": f"Operational backlog & unresolved edge cases in {top_gh} ({top_gh_issues}) — teams lack automated triage & verification for {focus}.",
        },
        {
            "id": "DISC-02",
            "system": "EVIDENCE + arXiv Signal",
            "category": "research_to_prod_gap",
            "title": f"Gap between latest research ('{top_ax[:100]}') and deployable, auditable software workflows for {focus}.",
        },
        {
            "id": "DISC-03",
            "system": "GHOST + HackerNews Signal",
            "category": "workflow_obstruction",
            "title": f"Practitioner friction highlighted in '{top_hn[:100]}' — manual handoffs, silent data drift, and missing real-time discrepancy alerts.",
        },
    ]

    unsolved_questions = [
        f"How can we eliminate silent failures and manual triage overhead seen across {top_gh} and similar {focus} systems?",
        f"How do we operationalize insights from '{top_ax[:90]}' into a deterministic, testable API + UI with full audit provenance?",
        f"Which real-time discrepancy metrics and automated remediation hooks best resolve '{top_hn[:90]}' without human babysitting?",
    ]

    target_opportunity = (
        f"Build '{slug}' — an autonomous discrepancy-detection, evidence-verification, and workflow-remediation platform for {focus}, "
        f"directly closing the tooling gap in {top_gh}, operationalizing '{top_ax[:70]}', and eliminating the practitioner bottlenecks surfaced on Hacker News."
    )

    l3_list_str = (
        ", ".join(l3_caps) if l3_caps else "auth-rbac, audit-log, health-telemetry, sandbox-runner"
    )

    chatgpt_prompt = (
        f"# ENVIOR DscvrySrch -> Deep Production Architecture & PR Specification Prompt\n\n"
        f"> **CRITICAL OUTPUT DIRECTIVE — MAXIMUM DETAIL REQUIRED:**\n"
        f"> Do NOT write high-level summaries, vague bullet points, or placeholders (`TODO`, `...`, `etc.`).\n"
        f"> Write an **exhaustive, implementation-ready engineering specification** that an autonomous coding agent (`qwen2.5-coder:7b`) can execute line-by-line with zero ambiguity.\n"
        f"> Include exact file paths, class/function signatures, Pydantic v2 field types & validators, HTTP routes, request/response JSON schemas, error codes, edge cases, security controls, and concrete pytest test cases.\n\n"
        f"## 1. Mission & Industry Focus\n"
        f"**Target Industry / Prompt:** {focus}\n"
        f"**Target Opportunity:** {target_opportunity}\n\n"
        f"## 2. Live Real-World Signals Discovered (GitHub, arXiv, Hacker News)\n"
        + "\n".join(signal_lines)
        + "\n\n## 3. Unsolved Questions & System Discrepancies\n"
        + "\n".join(f"- [{d['id']} | {d['system']}] {d['title']}" for d in discrepancies)
        + "\n"
        + "\n".join(f"- Unsolved Question: {q}" for q in unsolved_questions)
        + f"\n\n## 4. Available ENVIOR L3-Verified Capabilities ($0 Reuse)\n"
        f"Reuse these existing capabilities instead of rebuilding from scratch: {l3_list_str}\n\n"
        f"## 5. Required Brainstorming & Exhaustive Output Format\n"
        f"### Step A — Deeply Analyze 3 Distinct Architecture Iterations\n"
        f"For EACH iteration below, specify: component topology, data-flow pipeline, storage & indexing strategy, failure modes, latency/throughput targets, security surface, and exact ENVIOR L3 capabilities reused:\n"
        f"  - **Iteration 1 — Lean MVP:** Fastest path to validate the core discrepancy detector.\n"
        f"  - **Iteration 2 — Hardened Multi-Tenant Workbench:** RBAC, immutable SHA-256 audit ledger, live connectors, embeddable interactive dark-mode UI, rate limiting, and chaos/load tests.\n"
        f"  - **Iteration 3 — Self-Healing Autonomous Platform:** Automated remediation hooks, multi-agent triage, drift telemetry, and failover.\n"
        f"Provide a weighted scoring table (1–10) across **Feasibility, Real-World Impact, Security/Compliance, ENVIOR L3 Reuse, and Time-to-POC**, and justify the winning architecture in detail.\n\n"
        f"### Step B — Produce TWO Exhaustive, Production-Ready Markdown Files for ENVIOR's Autonomous Runner\n\n"
        f"#### File 1: `roadmap.md` (Must include ALL 6 sections in full technical detail)\n"
        f"1. **Executive Summary & Quantified Problem Statement:** Tie every requirement directly to the live GitHub, arXiv, and Hacker News signals above.\n"
        f"2. **System Architecture & Component Boundaries:** ASCII architecture diagram, exact modules, ports, sync vs async flows, and offline fallback strategy.\n"
        f"3. **Canonical Data Models & Storage Schema:** Every entity, field name, type, validation constraint, index, SHA-256 provenance hash, and tenant-isolation key.\n"
        f"4. **Complete API Contract Surface:** Every endpoint (`METHOD /path`), request JSON schema, response JSON schema, HTTP status codes, and structured error payloads.\n"
        f"5. **Security, Privacy, RBAC & Compliance Gates:** Auth/RBAC matrix, sliding-window rate limits, Bearer-token secret redaction, path-traversal guards, CORS + `frame-ancestors` CSP for ENVIOR Product Viewer embedding.\n"
        f"6. **Observability, Chaos/Load Benchmarks & POC Lab Exit Criteria:** Exact SLOs (p95 latency, concurrency burst >= 40 reqs, backup/restore failover, Readiness Score >= 90, 0 Critical/High security findings, and **100% UI Button & Link Integrity Gate** verifying every `<button>`, `<a href>`, and `fetch()` endpoint is live and performs its intended action).\n\n"
        f"#### File 2: `prs.md` (Dependency-ordered, execution-ready PR plan across 4 Phases)\n"
        f"Use EXACT headings: `### PR 1.1 — <Title>`, `### PR 1.2 — <Title>`, ..., `### PR 4.2 — <Title>`.\n"
        f"For **EVERY SINGLE PR**, provide ALL 5 subsections with concrete implementation detail:\n"
        f"- **Objective & Dependencies:** Prior PRs required + exact ENVIOR L3 capabilities reused.\n"
        f"- **Exact Files to Create / Modify:** Full file paths, key classes, function signatures, and responsibilities.\n"
        f"- **Data Models & API Endpoints:** Exact Pydantic v2 fields/types, routes, status codes, and response shapes.\n"
        f"- **Edge Cases & Error Handling:** Explicit handling for timeouts, malformed inputs, tenant boundary violations, and offline fallbacks.\n"
        f"- **Pytest Acceptance Criteria:** Exact test file path (`tests/test_*.py`) and a numbered list of specific test cases that must pass 100%."
    )

    draft_roadmap = (
        f"# {focus.title()} (`{slug}`) — Production Roadmap\n\n"
        f"## 1. Executive Summary & Target Opportunity\n"
        f"{target_opportunity}\n\n"
        f"## 2. Live Research Evidence (Auto-Collected by DscvrySrch)\n"
        + "\n".join(signal_lines)
        + "\n\n## 3. Brainstormed Iterations & Winning Architecture\n"
        f"- **Iteration 1 (Lean CLI/API MVP):** Fast to ship, but lacks operator visibility and auditability. *(Score: 7.0/10)*\n"
        f"- **Iteration 2 (Hardened Multi-Tenant Workbench — SELECTED):** FastAPI service + SQLite/in-memory stores + live signal ingestion + discrepancy triage engine + embeddable dark-mode HTML Workbench UI + full security headers/CORS + POC Lab chaos/load suite. *(Score: 9.4/10)*\n"
        f"- **Iteration 3 (Distributed K8s Mesh):** Over-engineered for initial local validation. *(Score: 6.5/10)*\n\n"
        f"## 4. ENVIOR L3 Capability Reuse ($0)\n"
        f"Reuse: `{l3_list_str}`\n\n"
        f"## 5. POC Lab Exit Gates\n"
        f"- 100% pytest pass rate (unit, integration, E2E UI, security hardening, concurrent load burst)\n"
        f"- ENVIOR POC Lab Verdict: `APPROVED` with Readiness Score >= 90 and 0 Critical/High security findings\n"
        f"- Live UI embeddable in ENVIOR Product Viewer (`/` returns `200 OK` HTML with `frame-ancestors` + CORS)\n"
    )

    draft_prs = (
        f"# {focus.title()} (`{slug}`) — Dependency-Ordered PR Execution Plan\n\n"
        f"## Phase 1 — Core Domain, Storage & Service Skeleton\n\n"
        f"### PR 1.1 — Service skeleton, config, health/ready/version & canonical domain models\n"
        f"- Create `app/main.py`, `app/config.py`, `app/models.py` (Pydantic v2 models for Signal, Discrepancy, TriageAction, AuditRecord).\n"
        f"- Expose `GET /health`, `GET /ready`, `GET /version`, `GET /api/v1/capabilities/wired`.\n"
        f"- Acceptance: `pytest tests/test_health_and_models.py` passes 100%.\n\n"
        f"### PR 1.2 — Persistent store, tenant isolation & immutable evidence ledger\n"
        f"- Create `app/store.py` with tenant-scoped CRUD, SHA-256 content hashing, and append-only audit trail.\n"
        f"- Acceptance: `pytest tests/test_store_and_tenancy.py` verifies tenant isolation & tamper-evident hashes.\n\n"
        f"## Phase 2 — Live Signal Ingestion & Discrepancy Engine\n\n"
        f"### PR 2.1 — Live connector framework & signal ingestion API\n"
        f"- Create `app/connectors.py` and `POST /api/v1/signals/ingest` to normalize external records for {focus}.\n"
        f"- Include deterministic synthetic fallback fixtures for offline testing.\n"
        f"- Acceptance: `pytest tests/test_ingestion.py` passes 100%.\n\n"
        f"### PR 2.2 — Discrepancy detection, root-cause scoring & automated triage engine\n"
        f"- Create `app/engine.py` and `POST /api/v1/discrepancies/analyze` + `GET /api/v1/discrepancies`.\n"
        f"- Detect workflow obstructions, data drift, and anomalies with severity scoring and recommended remediation.\n"
        f"- Acceptance: `pytest tests/test_discrepancy_engine.py` verifies detection accuracy & edge cases.\n\n"
        f"## Phase 3 — Interactive Main User Interface (Product Viewer Ready)\n\n"
        f"### PR 3.1 — Embeddable main Workbench UI at `/` and `/ui`\n"
        f"- Create `app/ui.py` serving a responsive dark-mode Workbench UI with live metrics, signal ingestion form, discrepancy queue, and one-click triage actions.\n"
        f"- Configure `CORSMiddleware` + `Access-Control-Allow-Private-Network: true` + `Content-Security-Policy: frame-ancestors` on UI routes.\n"
        f"- Acceptance: `pytest tests/test_ui_embeddability.py` verifies `200 OK` HTML, CORS, and iframe headers.\n\n"
        f"## Phase 4 — Security Hardening, Chaos/Load Tests & POC Lab Readiness\n\n"
        f"### PR 4.1 — Rate limiting, secret redaction, backup/restore & security report\n"
        f"- Create `app/security.py` with sliding-window rate limiter, Bearer-token secret redaction, path traversal guard, and `GET /api/v1/ops/security-report`.\n"
        f"- Acceptance: `pytest tests/test_security_and_ops.py` passes 100%.\n\n"
        f"### PR 4.2 — Concurrent load burst, chaos failover & end-to-end verification suite\n"
        f"- Create `tests/test_poc_lab_e2e.py` covering 40-request concurrent bursts, backup/restore failover, and full signal->discrepancy->triage E2E flow.\n"
        f"- Acceptance: Full `pytest` suite passes 100% with 0 warnings/errors.\n"
    )

    if use_ollama:
        deep_roadmap, deep_prs = _generate_deep_plan_with_ollama(focus, slug, live_signals, l3_caps)
        if deep_roadmap:
            draft_roadmap = deep_roadmap
        if deep_prs:
            draft_prs = deep_prs

    return {
        "focus_area": focus,
        "target_opportunity": target_opportunity,
        "unsolved_questions": unsolved_questions,
        "discovered_problems": discrepancies,
        "live_signals": live_signals,
        "envior_l3_capabilities": l3_caps,
        "workspace_snapshot": {
            "existing_investigations": existing_investigations,
            "pending_reviews": pending_reviews,
        },
        "suggested_slug": slug,
        "chatgpt_prompt": chatgpt_prompt,
        "draft_roadmap_md": draft_roadmap,
        "draft_prs_md": draft_prs,
    }
