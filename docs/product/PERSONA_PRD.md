# Envior — Persona PRD

**Project:** Envior (Software Intelligence Foundry & Isolated POC Lab)  
**Repository:** `https://github.com/OKAYMIMOT/envior`  
**Live Platform:** `https://enviorlab.app/overview` | `https://enviorlab.app/docs`

---

## 1. Primary Persona: Miles — Solo Builder / Technical Founder & Systems Operator

### Profile
- **Role:** Independent founder, systems architect, and hands-on builder managing multiple software products simultaneously (`Harborlight`, `MovingOn`, `Filmbrain`, `Envior`).
- **Environment:** Windows 11 workstation (Ryzen AI 7 445, Radeon 840M, 32 GB RAM) + AWS ECS Fargate production cloud + CLI/API/MCP agent workflows (`agy` + NotebookLM).
- **Working Style:** High-velocity, evidence-driven, security-conscious, zero patience for fabricated claims, stub scaffolds, or wasted AI token spend.

### Core Problem Statements
1. **Repeated Rebuilding:** Every new project re-implements the same foundational subsystems (RBAC, auth, document intake, inbox/messaging, tasks, inventory, analytics, CI/CD, security gates) from scratch.
2. **Untrusted AI Code Generation:** Generating entire apps from scratch with LLMs produces fragile scaffolds, security holes (code injection, path traversal, leaked secrets), and unverified "it passes" claims.
3. **Opaque Licensing & Provenance:** Borrowing code from open-source repos without tracking immutable commits, nested SPDX licenses, and copyleft boundaries (`AGPL-3.0` vs `MIT`/`Apache-2.0`) creates legal and operational risk.
4. **Wasteful Inference Costs:** Using expensive frontier models for simple lookups, AST parsing, dependency checks, or repeated integration bugs wastes tokens and slows iteration.
5. **Amnesia Across Projects:** Fixes and integration lessons learned on Project #1 are lost by Project #5, forcing teams and agents to rediscover the same solutions.

### Jobs To Be Done (JTBD)
- **Ingest & Understand:** Point Envior at any GitHub repo (external OSS or first-party) and get an immutable, evidence-backed Software DNA, license map, and reusable capability inventory.
- **Plan Before Building:** Turn a plain-English product idea into a transparent reuse-vs-build plan with 15-dimension compatibility checks and human approval gates.
- **Compose & Verify Safely:** Assemble real, hash-verified source from multiple repositories inside a fail-closed isolated sandbox, run real E2E tests and security scans, and deploy a working preview.
- **Compound Intelligence:** Automatically store verified fixes in durable Engineering Memory so the 10th project takes a fraction of the effort of the 1st.

### Success Metrics
- Real source reused from ≥2 independent repositories with SHA-256 provenance.
- Zero unauthenticated/unauthorized execution or host-escape paths.
- Zero fabricated telemetry, zero unexecuted-scanner "clean" claims.
- Strict model routing: deterministic/indexed first, local Ollama for light tasks, `gemini-neon-low` for planning, `gemini-hydrogen-low` for task execution.

---

## 2. Persona PRD Update (2026-12-12 — `DscvrySrch` & `$0` Autonomous Factory Era)

### Expanded Portfolio & Role
- **Active Products:** `Envior`, `DscvrySrch` (formerly Discovery Core), `Harborlight`, `MovingOn`, `Filmbrain`.
- **New Operating Mode:** Miles no longer just submits pre-formed product specs—he operates an **autonomous problem-discovery-to-production factory** where `DscvrySrch` continuously mines real-world signals (GitHub, arXiv, Hacker News) alongside ENVIOR's L3 Capability Catalog to identify unsolved discrepancies and launch end-to-end builds with a single click.

### Updated Core Capabilities & Model Routing
- **Local `$0` Orchestrator:** `qwen2.5:14b` (Ollama) generates exhaustive, implementation-ready `roadmap.md` and `prs.md` specifications (with optional ChatGPT deep-brainstorm handoff).
- **Parallel Local Subagent Swarm:** 3 concurrent `qwen2.5-coder:7b` PR Builders + on-demand Bug-Fixer + Phase Stitcher.
- **Self-Healing POC Lab & Isolation:** Every autonomous build gets an isolated workspace (`workspaces/<slug>`), auto-allocated port (`8091+`), auto-registration on `https://enviorlab.app`, and a 3-iteration self-healing POC Lab loop (`APPROVED`, Readiness >= 90, `0` Critical/High findings).
- **Compounding Catalog Memory:** Verified modules are automatically indexed back into ENVIOR's L3 Catalog (`catalog_memory.json` + `/api/v1/catalog/scan`).
- **Transparent Benchmark Telemetry:** Overview dashboard tracks **ENVIOR vs. Single Agent & Subagents** (`4.8×` PR velocity at `$0.00` spend vs `~$68–$142` cloud token burn).
- **Mandatory UI Button & Link Integrity Gate (Rule 001):** Every ENVIOR project must pass automated UI button, link, and `fetch()` endpoint integrity verification inside the POC Lab before approval—eliminating the recurring "dead button / unwired link" failure mode across all Antigravity-built products.
