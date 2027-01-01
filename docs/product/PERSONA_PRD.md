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

## Update — 2026-12-13
- **Unified Branding:** Standardized Envior's dashboard, favicon, and Windows Desktop shortcuts (`EnviorDash`, `EnviorControl`) on the sage-green (`#315c4b`) & warm-cream (`#f7f5f0`) emblem.
- **164/164 Discovery Network Build:** Completed all 164 PRs at `$0.00` spend (`6,935,602` local Ollama tokens) with `APPROVED` POC Lab validation (`readiness_score: 99`, `0` critical/high findings, and Rule 001 UI Button & Link Integrity Gate passing).
- **$0/mo Local Workstation Option:** Added `docker-compose.local.yml` and `docs/AWS_PAUSE_AND_DESTROY.md` for non-destructive AWS scale-to-zero.


---

## Update (2026-12-13 — Autonomous Discovery Loop, Autonomy Studio & Lead-Gen Pipeline)
- **Continuous Autonomous Discovery & Q&A Loop (`scripts/continuous_discovery_loop.py`):** Runs continuously (`--interval 900`), ingests live signals via `run_deep_factory_research`, tracks `questions_found` / `answers_verified`, auto-generates `.md` PR specs in `project-inbox/prs/`, and exposes `GET /api/v1/discovery/loop/status` on DscvrySrch (`http://127.0.0.1:8088`).
- **Product Viewer Auto-Popup (`apps/dashboard/src/App.tsx`, `origin/main` @ `6eda959`):** Automatically switches to Product Viewer and opens `preview_url` in a new browser window when a PR batch finishes.
- **Autonomy Studio (`workspaces/lack-of-autonomy-in-social-media/app/main.py` @ `http://127.0.0.1:8091`):** Full Social Media Autonomy & Content Control app with REST APIs (`/api/v1/posts`, `/api/v1/rules`, `/api/v1/analytics`, `/api/v1/pipeline/run`, `/api/v1/pipeline/logs`), CORS, and live audit log (`autonomy_rate_pct: 100.0%` verified E2E).
- **Lead Generation & Product Sales Pipeline:** Queued `project-inbox/roadmap/lead-gen-sales-pipeline_roadmap.md` and `project-inbox/prs/lead-gen-sales-pipeline_prs.md` for Envior autonomous build.
- **Stitch CLI & MCP (`@google/stitch 0.14.1`):** Installed globally, `design` skills installed in `C:\Users\miles\.agents\skills`, and MCP server registered in `C:\Users\miles\.gemini\config\mcp_config.json`.
- **Automatic Stitch Canvas & `DESIGN.md` Integration (All ENVIOR Projects):**
  - Updated `scripts/envior_autonomous_runner.py` with `_sync_workspace_to_stitch(...)` and UI PR Builder prompt rules so every future ENVIOR build automatically generates/updates `<workspace>/DESIGN.md`, creates a Stitch Canvas project, uploads `DESIGN.md` + `screens/workbench.html`, and places the desktop screen node on the Canvas board.
  - Backfilled all 6 existing ENVIOR workspaces (`autonomous-software-factory`, `lack-of-autonomy-in-social-media`, `lead-gen-sales-pipeline`, `pulsedesk`, `resource-recovery-and-workflow-e`, `vaultflow`) with `DESIGN.md` and live Stitch Canvas projects.
  - Completed `autonomous-software-factory` (7/7 PRs, 41/41 pytest, POC Lab `APPROVED` readiness `99.0`, Rule 001 UI gate `PASSED`, preview at `http://localhost:8091`).

---

## Update — 2026-12-14 (100% Green CI, Safe JSON Atomic Discovery Persistence & Playwright Audit)
- **GitHub Actions CI 100% Green (`e570a73`, Run `49358140693`):** Resolved all 1,647 Ruff findings, 94 `mypy --strict` errors, 16 pytest collection shadowing errors, and Linux Docker sandbox interpreter mapping (`workers/testing/sandbox.py`). All CI jobs (`python-checks`, `builder-preview-e2e`, `trivy-scan`, `secret-scan`, `CD - Build & Push to ECR`, `Preview Reaper`) now pass.
- **Full Safe-JSON Atomic Discovery Persistence (`packages/dscvrysrch/persistence.py`):** Replaced in-memory-only defaults and unsafe `pickle` with allowlisted JSON serialization + atomic SQLite WAL transactions across all 11 DscvrySrch stores (including `registries_store` and `experiment_store`), plus SQLite durability for `EnviorIntegrationAdapter` audit and idempotency cache (`packages/envior_integration/adapter.py`).
- **End-to-End Discovery → ENVIOR → Discovery Round Trip (`tests/unit/test_pr3_discovery_envior_integration.py`):** Verified correlated request/response, retries, duplicate idempotency, tenant isolation, and full restarts of both services.
- **Live Playwright Browser Audit & `DESIGN.md`:** Authored root `DESIGN.md`, added automated dashboard UI/UX contract gate (`tests/unit/test_dashboard_ui_audit.py`), and verified 17/17 ENVIOR dashboard views + DscvrySrch `/ui` in headless Chromium (`0` uncaught page errors).
- **Complete Phase 0–7 (PR 0–17) Autonomous `MDS` Delivery (`ee92038`):**
  - **Literal `MDS` CLI (`packages/envior_cli/mds.py`):** Installed `.venv\Scripts\MDS.exe` with durable SQLite bootstrap and subcommands (`status`, `start`, `stop`, `pause`, `resume`, `history`, `project`, `doctor`).
  - **Fail-Closed Security & Canonical Persistence:** Server-side bearer auth, RBAC, tenant isolation (`packages/dscvrysrch/auth_guard.py`), and SHA-256-verified safe JSON atomic SQLite persistence across all 12 Discovery stores.
  - **7-Specialist Research → 12-Doc Spec → Project-Aware Builder → Bounded Repair → 14-Gate Independent Verifier → Load Built:** Full 16-step autonomous pipeline verified across two distinct projects (`coldchain-telemetry-hub`, `grid-feeder-outage-monitor`) in `tests/unit/test_pr17_full_system_acceptance_pilot.py`, with separated `PersistentLearningFlywheel`, `PortfolioEvolutionEngine`, `ProductionControlPlane`, root `LOG.md`, and `docs/RELEASE_SIGNOFF_PR0_PR17.md`.

---

## Update — 2026-12-31 (Identity Constitution, ENVIOR v3 Unified Brain & Live Command Obedience)
- **People · Process · Technology Identity Constitution (`9f5d33e`, `PR-ID-01`–`PR-ID-04`):** Permanently embedded ENVIOR's operating constitution ([docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md](ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md)) into `AGENTS.md`, RDS PostgreSQL Engineering Memory (`GET /api/v1/engineering-memory/identity`), Local AI Bridge SQLite WAL `BridgeRunStore` + HS256 JWT auth, Autonomous Runner, and Electron/Playwright/Vitest Software DNA extraction.
- **ENVIOR v3 Unified Intelligence & Autonomy (`b5f0a7b`, `PR-V3-01`–`PR-V3-05`):** Unified Control Plane, Local AI Bridge, and Autonomous Runner on one `UnifiedAutonomousBrain`; added repo-aware context retrieval + 3× self-healing repair loop + Rule 001 UI gate; automatic Tier-4 allowlisted Gemini fallback (`gemini-neon-low` / `gemini-hydrogen-low` with secret redaction & USD budgets); L3-catalog-composed domain scaffolder with CycloneDX 1.5 SBOMs; durable RDS PostgreSQL persistence across Verification Center, Autonomy Approval, Agent Observatory, and Discovery (`GET /api/v1/system/durability-status`); and live 7-specialist GitHub/arXiv/HN Discovery adapters (`POST /api/v1/discovery/specialists/investigate`).
- **Real Command Intent Routing & Honest Local Ollama Execution (`da9b1d3`..`f4461ed`):** Replaced hardcoded dummy self-build tracks and silent Ollama stub fallbacks with a live Command Intent Router + GitHub Feature Harvester (`POST /api/v1/inbox/harvest-github`, plain-English AGY Terminal), fast structured-JSON surgical `search`/`replace` patches on `qwen3:8b` (`think: false`), anti-truncation & zero-noop guardrails, live Harvested GitHub Feature cards in the Dashboard, and 100% GREEN CI (`53072874752`) & CD (`53058135824`).
  - **Real 3-Project Live-Server E2E & Google Stitch Foundry Catalog (`53fc1c1`, `92ba337`):** Closed obsolete PRs #9–#18, wired real 7-stage execution + subprocess `pytest` + live HTTP `/health` verification (`test_real_e2e_mds_execution.py` green in CI `49374787104`), registered Google Stitch CLI/MCP Design Skills in ENVIOR's Foundry Catalog & Learning Flywheel (`workers/foundry/stitch_skills_catalog.py`), and executed live `MDS` bootstrap (`mds-ce720972`).


---

## Update — 2026-12-18 (Zero-404 Dashboard Integrity, Bridge-Free Inbox & First Real-World Nonprofit Production Launch)
- **Zero-404 Dashboard Across All 34 Views (`5ee6097`):** Audited all 34 ENVIOR dashboard views against the 1,004-route control-plane OpenAPI schema, routed all 20 views that had hardcoded relative `/api/v1/...` paths through `API_BASE`, and added `apps/dashboard/vite.config.ts` dev proxies—eliminating dead/404 pages (including Evidence Over Optimism, AI Safety, Repo Truth, Stabilization Gate, and Integration Design).
- **Bridge-Free Project Inbox (`ea8107f`):** Migrated all Project Inbox actions (`/list`, `/upload`, `/status`, `/go`, `/stop`, `/auto-populate`, `DELETE`) to the durable control-plane API (`/api/v1/inbox/*`) and removed all `localhost:8787` bridge dependencies from `ProjectInboxView`, `AgentObservatoryView`, and `BentoOverview`.
- **First Real-World Production Handoff — Harborlight (`https://harborlightpantry.com`):** Took portfolio flagship **Harborlight** from local prototype to strict `APP_ENV=production` live on AWS ECS Fargate + RDS PostgreSQL 16 (forced RLS + least-privilege `harborlight_runtime`), AWS ACM HTTPS TLS (`harborlightpantry.com`), Gmail SMTP, private versioned S3 + KMS + Fernet encrypted backups, mandatory TOTP MFA, and automated GitHub Actions OIDC CD (`cd-ecr.yml`).
