# Envior — Persona Story PRD

**Project:** Envior (Software Intelligence Foundry & Isolated POC Lab)  
**Primary Persona:** Miles — Solo Builder / Technical Founder & Systems Operator

---

## 1. Narrative Arc: From Idea to Verified Product

### Act 1 — The Trigger (The Old Way Hurts)
Miles has a new product idea: a **Field Dispatch & Operations Workspace** with document intake, shared customer inbox, task tracking, inventory, analytics, RBAC, and audit trails.  
In the old workflow, he would open a blank repo, burn hours prompting an LLM to scaffold boilerplate, discover half-broken auth and missing migrations, forget how he solved a Postgres/SQLite adapter bug two months ago on another project, and ship with no SBOM or license audit.

### Act 2 — Discovery & Planning in Envior
1. Miles opens **Envior** from his standalone Desktop shortcut (`POC Lab Overview` / `POC Lab Control Plane`) or runs `envior` in his terminal.
2. He submits his plain-English idea to `POST /api/v1/compositions/runs`.
3. **Without wasting frontier tokens**, Envior:
   - Searches its canonical persistent catalog (`GET /api/v1/capabilities/indexes`) across its 9 ingested OSS repos and 4 first-party projects.
   - Runs the 15-dimension Compatibility Engine v2: automatically blocks `AGPL-3.0` repos (`paperless-ngx`, `plane`, `erpnext`) from direct source copy while selecting permissive `MIT`/`Apache-2.0` and first-party modules (`envior-rbac`, `inventree`, `chatwoot`, `superset`).
   - Queries `DurableEngineeringMemory` for prior verified fixes matching Python/FastAPI/SQLite and surfaces known failed approaches to avoid.
   - Emits an explainable **Planner v2** plan (`gemini-neon-low` only when architectural reasoning is needed) and pauses at a **human approval checkpoint**.

### Act 3 — Safe Assembly, Isolated Verification & Deployment
4. Miles reviews the plan (what is reused, what is adapted, what is newly generated, and why) and approves it.
5. Envior resolves exact source files from immutable Git commits (`resolve_capability_source`), verifies every SHA-256 hash, preserves `LICENSE` notices, and writes `assembly.manifest.json`.
6. Envior wires the real workflows, migrations, and RBAC, then executes the full unit/integration/E2E test suite inside a **fail-closed isolated sandbox** (`IsolatedSandboxRunner`) with zero control-plane secrets and default network blocking, followed by `SecurityGate`.
7. Once verified, Envior generates the hardened `Dockerfile`, deploys the live preview, and runs smoke verification.

### Act 4 — Compounding Intelligence (The Flywheel)
8. `finalize_foundry_run` records the verified run, fixes, and environment conditions into `DurableEngineeringMemory` and updates the truthful 10-section **Envior Overview Dashboard** (`https://enviorlab.app/overview`).
9. Any newly built reusable module is queued as `pending_approval` for catalog promotion—never auto-promoted without tests, security evidence, license clarity, and human approval.
10. When Miles starts his next project, Envior already knows what worked, what failed, and which permissive building blocks are ready—making every subsequent product faster, safer, and cheaper to build.

---

## 2. Acceptance Criteria for the Persona Story
- [x] User can go from plain-English idea to approved plan without fabricating catalog or telemetry data.
- [x] Real source from ≥2 independent repositories is hash-verified and integrated into a runnable app.
- [x] Copyleft boundaries (`AGPL-3.0`) are enforced automatically with clear explanations.
- [x] All untrusted execution runs in an isolated sandbox with fail-closed security gates.
- [x] Verified lessons persist across restarts and advise future runs.

---

## 3. Persona Life Update (2026-12-12 — A Day in the Autonomous `DscvrySrch` → `ENVIOR` Factory)

### The New Daily Rhythm
Miles opens **`https://enviorlab.app`** and clicks **Product Viewer → `DscvrySrch`** (`http://localhost:8088`). Instead of spending days researching a market, drafting PRDs, and wiring boilerplate by hand:

1. **One Prompt, Live Signal Discovery:** Miles types a single industry or problem (e.g., `cold-chain logistics` or `healthcare billing`) and clicks **`Run Fully Autonomous`**. `DscvrySrch` immediately queries GitHub, arXiv, Hacker News, and ENVIOR's L3 Capability Catalog in parallel to surface real discrepancies and reusable `$0` modules.
2. **Deep Architecture Brainstorm (`$0` Local or ChatGPT):** Local **`qwen2.5:14b`** (or ChatGPT via the prefilled exhaustive prompt) evaluates 3 architecture iterations, selects the winner, and outputs an implementation-ready `roadmap.md` and dependency-ordered `prs.md`.
3. **Hands-Off Swarm Execution:** ENVIOR creates an isolated workspace (`workspaces/<slug>`), assigns a free port (`8091+`), registers the project on `https://enviorlab.app`, and dispatches **3 parallel `qwen2.5-coder:7b` subagents** + Bug-Fixer + Phase Stitcher to build and test every PR.
4. **3× Self-Healing POC Lab & UI Button Integrity Gate:** ENVIOR provisions a sandbox, runs all test suites, chaos/load simulations, security scans, and the **Mandatory UI Button & Link Integrity Gate** (verifying every `<button>`, `<a href>`, and `fetch()` endpoint is live and performs its intended action). If Readiness < 90, any Critical/High finding appears, or any dead button/broken link is detected, the Bug-Fixer subagent automatically repairs the code and re-validates (up to 3 loops).
5. **Instant Live Preview & Compounding Memory:** As soon as the batch finishes, ENVIOR auto-switches to **Product Viewer**, loads the newly built app's UI live, and indexes its verified modules back into the **L3 Catalog**—making Miles's next project even faster, smarter, and `$0.00` to run (tracked live on the **ENVIOR vs. Agents** dashboard graph).

## Update — 2026-12-13
- **End-to-End Autonomous Factory Verified:** Miles ran the full 164-PR Discovery Network build (`qwen2.5:14b` + 3× `qwen2.5-coder:7b` workers) at `$0.00` API spend, passing all 5 POC Lab suites, 4 chaos simulations, and the Rule 001 UI integrity gate, with `1,042` pytest tests passing.
- **Zero-Cost Local Option:** Added `docker-compose.local.yml` and `docs/AWS_PAUSE_AND_DESTROY.md` so the entire stack can run locally at `$0/mo` whenever cloud previews are paused.
- **Automated Stitch Canvas Design Loop:** Every ENVIOR project now automatically authors `DESIGN.md` during UI PR builds and syncs `DESIGN.md` + rendered UI screens (`screens/workbench.html`) to a dedicated Google Stitch Canvas project (`autonomous-software-factory` + all 5 other existing workspaces synced live).

## Update — 2026-12-14
- **Production-Grade CI & Durable Discovery Flywheel:** Miles's ENVIOR + DscvrySrch platform achieved 100% green GitHub Actions CI (`e570a73`) across Ruff, strict mypy, 1,260+ unit tests, Docker sandbox isolation, Playwright E2E, Trivy, and secret scanning. Every Discovery source, problem, experiment, and ENVIOR integration audit/idempotency record now persists atomically in SQLite using safe allowlisted JSON (zero `pickle`) and survives service restarts seamlessly, while all 17 ENVIOR dashboard views are verified live in headless Chromium with zero uncaught errors.
- **One-Command `MDS` Autonomous Experience (PR 0 – PR 17 Complete):** Miles now types literal `MDS` in his terminal to bootstrap and supervise the entire 7-stage autonomous cycle (`BOOTSTRAP → DISCOVERY → INTAKE → BUILD_REPAIR → VERIFY → PREVIEW → LEARN`). Discovery's 7 specialists validate real-world opportunities (rejecting weak/duplicate/uneconomic ideas), generate all 12 engineering specs, hand off via versioned contract to ENVIOR's project-aware builder and bounded repair loop, pass all 14 independent verification gates, automatically launch the finished runnable app in `Load Built` with a 9-question `PRODUCT_COMPLETION_REPORT.md`, and compound validated lessons across his portfolio.
- **Live `MDS` Launch & Stitch Design Skills in Foundry Memory (`92ba337`):** Miles ran `MDS` live (`mds-ce720972`, `doctor.ready=true`), with Google Stitch CLI/MCP Design Skills permanently stored in ENVIOR's Foundry Catalog and Learning Flywheel so every generated workspace automatically ships with a Stitch-compliant `DESIGN.md` and passes real subprocess `pytest` + live HTTP `/health` verification.


## Update — 2026-12-18 (Zero-Dead-Pages ENVIOR & Live Real-World Food Pantry Production Launch)
- **Every Page Alive, No Local Bridge Required:** Miles opens ENVIOR's dashboard without needing to remember any local terminal bridge—every one of the 34 views (including Evidence Over Optimism, Repo Truth, Stabilization Gate, and Project Inbox) talks cleanly to the control-plane API with zero `HTTP 404` errors, and dropping roadmap or PR `.md` files into Project Inbox works immediately on both local and live deployments.
- **From Factory to Real-World Community Impact (`https://harborlightpantry.com`):** Miles ships **Harborlight** live for a real-life food pantry director on its own HTTPS domain (`https://harborlightpantry.com`), backed by RDS PostgreSQL 16 with forced Row-Level Security, least-privilege runtime DB roles, encrypted S3/KMS backups, Gmail SMTP password recovery, and mandatory TOTP MFA—proving the end-to-end journey from ENVIOR-built software to a real, hardened production nonprofit deployment.

## Update — 2026-12-31 (ENVIOR v3: From Passive Scaffolder to Command-Obeying Unified Foundry)
- **Living Identity Constitution & Unified Brain:** ENVIOR now boots with its own People, Process & Technology Identity Constitution loaded into Control Plane memory, Local AI Bridge, and Autonomous Runner, all coordinated through one durable `UnifiedAutonomousBrain` and RDS-backed Control Plane subsystems (surviving restarts with SHA-256 verification).
- **Commands That Actually Execute:** When Miles opens `https://enviorlab.app` and types plain English like `"go online on github and get a bunch of features"`, ENVIOR routes the directive directly to its live GitHub Feature Harvester, filters out copyleft repos, persists real permissive OSS capabilities into the live Knowledge Library in ~1.2s, and displays clickable repo cards with star counts and licenses. When he asks for a targeted code change, his local `$0` Ollama (`qwen3:8b`, `think: false`, structured JSON schema) applies surgical `search`/`replace` diffs with anti-truncation and zero-noop honesty guardrails, verifies with `ruff` + `pytest` + Rule 001 (escalating to `gemini-hydrogen-low` only if local retries exhaust), and hands him a real Approve & Push / Reject & Revert gate.
