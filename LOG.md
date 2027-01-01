# ENVIOR + Discovery Network — Engineering Log (`LOG.md`)

Canonical root changelog reconciling all recent milestones on `main` (`https://github.com/OKAYMIMOT/envior`).

---

## 2026-12-31 — Real Command Intent Routing, Live GitHub Feature Harvester & Fast Surgical Local Ollama (`da9b1d3`..`f4461ed`)

- **Real Command Intent Router & Live GitHub Feature Harvester (`da9b1d3`)**:
  - Added `packages/network_orchestration/live_github_harvester.py` (`classify_user_intent`, `extract_github_queries`, `harvest_github_features`) routing plain-English directives (`github_harvest`, `investigate`, `scaffold_app`, `code_edit`) to real execution engines.
  - Added `POST /api/v1/inbox/harvest-github` and upgraded `POST /api/v1/inbox/self-build` + `POST /api/v1/inbox/command` (AGY Live Terminal) in `apps/control-plane/app/project_inbox_routes.py` so prompts like `"go online on github and get a bunch of features"` execute live GitHub Search API queries, enforce ENVIOR's clean-license gate (blocking GPL/AGPL/unknown), and persist real permissive capabilities directly into live RDS PostgreSQL Knowledge Library (`315` total capabilities).
  - Upgraded `SelfBuildObservatoryView.tsx`, `AgyTerminalView.tsx`, and `ProjectStudioView.tsx` with Live Harvested GitHub Feature cards, a **Harvest GitHub Online** button, live elapsed progress timer, and explicit error surfacing (preserving user input on failure).
- **Fast Structured-JSON Surgical Local Ollama & Zero-Noop Honesty (`3357a66`, `f4461ed`)**:
  - Tuned `scripts/envior_local_bridge.py`: disabled slow thinking tokens (`think: false`), enforced Ollama Structured Output JSON Schema (`_EDIT_JSON_SCHEMA`), added surgical `search`/`replace` patches + anti-truncation + zero-noop guardrails, deleted the fake `docs/refinements/` stub fallback, added `GET /catalog/capabilities` (fixing UI `404`) and `Access-Control-Allow-Private-Network: true`, and preserved the compact `ENVIOR IDENTITY CONSTITUTION` header + `identity_sha256` on all runs.
  - Verified live end-to-end: `https://enviorlab.app/api/v1/inbox/harvest-github` (`1.22s`, 8 permissive repos), local bridge GitHub harvest (`0.78s`), real `$0` local `qwen3:8b` code edit with verified Git diff passing `ruff` + `pytest` + Rule 001 on attempt 1 (`repairs=0`), CD `53058135824` GREEN, and CI `53072874752` 100% GREEN.

---

## 2026-12-31 — ENVIOR v3 Unified Intelligence & Autonomy Engine (`PR-V3-01`–`PR-V3-05`)

- **Repo-Aware Context Retrieval, Rule 001 Gate & 3× Self-Healing (`PR-V3-01`)**:
  - Added `workers/intelligence/repo_context_retriever.py` (`gather_repo_intelligence_context`, `search_l3_catalog_capabilities`, `load_relevant_engineering_memory`, `verify_rule001_html_files`).
  - Upgraded `scripts/envior_local_bridge.py` (`think_and_edit`) to ground Ollama prompts in target repo Software DNA, top-K existing files, permissive L3 capabilities (blocking copyleft AGPL/GPL), and Engineering Memory, plus a bounded 3× self-healing repair loop with duplicate-error loop-breaker and Rule 001 verification.
- **Tier-4 Allowlisted Gemini Escalation (`PR-V3-02`)**:
  - Added `workers/intelligence/tier4_escalation.py` enforcing `gemini-neon-low` / `gemini-hydrogen-low` allowlist, secret redaction (`redact_secrets`), and `RoutingBudget` as automatic fallback ONLY when `$0` local Ollama exhausts repair retries.
- **Unified Autonomous Brain (`PR-V3-03`)**:
  - Added `packages/network_orchestration/unified_autonomous_brain.py` connecting Local AI Bridge, Control Plane (`GET /api/v1/inbox/brain-status`), and Autonomous Runner on one SQLite WAL `CONTEXT -> BUILD_REPAIR -> VERIFY -> DECISION -> LEARN_PROMOTE` pipeline with automatic `PersistentLearningFlywheel` lesson & L3 capability promotion on approval.
- **L3-Catalog-Composed Domain Scaffolder (`PR-V3-04`)**:
  - Upgraded `packages/common_models/workspace_scaffolder.py` (`compose_l3_domain_app`) to compose domain-tailored FastAPI + SQLite WAL apps with RBAC (`app/auth.py`), hash-chained audit trail (`app/audit.py`), versioned migrations (`app/migrations.py`), SQL analytics (`app/analytics.py`), CycloneDX 1.5 `sbom.cyclonedx.json`, `PROVENANCE.md`, `DESIGN.md`, and built-in Rule 001 UI integrity tests.
- **Durable RDS Subsystem Persistence & Live 7-Specialist Discovery (`PR-V3-05`)**:
  - Added `apps/control-plane/app/durable_state.py` (`ControlPlaneSubsystemState` + `GET /api/v1/system/durability-status`) wired into `verification_center_routes.py`, `autonomy_approval_routes.py`, `discovery_routes.py`, and `main.py`.
  - Added `packages/network_orchestration/live_discovery_specialists.py` wiring all 7 Discovery specialists to live GitHub/arXiv/HN + local L3 Catalog + Ollama synthesis via `POST /api/v1/discovery/specialists/investigate`.

---

## 2026-12-31 — ENVIOR Identity Constitution (People, Process & Technology) & Runtime Memory Alignment (`PR-ID-01`–`PR-ID-04`)

- **Identity Constitution & `AGENTS.md` Memory (`PR-ID-01`)**:
  - Authored [docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md](docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md) plus canonical roadmap/PR specs ([ENVIOR_IDENTITY_MEMORY_ROADMAP.md](docs/plans/ENVIOR_IDENTITY_MEMORY_ROADMAP.md), [ENVIOR_IDENTITY_MEMORY_PRS.md](docs/plans/ENVIOR_IDENTITY_MEMORY_PRS.md)).
  - Added strict-typed loader `packages/common_models/identity_memory.py` (`load_envior_identity_context`, `format_identity_prompt_block`, `build_identity_memory_record`) and bundled the constitution into `apps/control-plane/Dockerfile`.
- **Live Identity Memory Injection (`PR-ID-02`)**:
  - Added idempotent `GET /api/v1/engineering-memory/identity` and `POST /api/v1/engineering-memory/seed-identity` in `apps/control-plane/app/memory_routes.py` plus automatic startup seeding in `apps/control-plane/app/main.py`.
  - Wired ENVIOR's Identity Constitution into Local AI Bridge (`scripts/envior_local_bridge.py`: `qwen3:8b` & `qwen2.5-coder:14b` prompts, `GET /identity`, `GET /health`) and Autonomous Runner (`scripts/envior_autonomous_runner.py`).
- **SQLite Bridge Durability, Surgical Git Hygiene & Cross-Language DNA (`PR-ID-03`)**:
  - Replaced volatile in-memory `RUNS` dict in `scripts/envior_local_bridge.py` with SQLite WAL `BridgeRunStore` (`GET /runs`, `GET /runs/{run_id}`), and scoped `approve_and_push` / `reject_and_revert` strictly to explicit run files without touching unrelated dirty files.
  - Extended `workers/intelligence/dna_analyzer.py` to extract Electron `ipcMain.handle`/`ipcMain.on` routes and Playwright/Vitest/Jest test frameworks.
- **Verification & Sync (`PR-ID-04`)**:
  - Added `tests/test_identity_memory_integration.py`, verified full `ruff`/`mypy`/`pytest` suites + independent verifier audit, deployed live to `https://enviorlab.app`, and synced the Identity Constitution to NotebookLM `"Envior"`.

---

## 2026-12-18 — Canonical 4-Project Registry Cleanup & Control-Plane Delete Fix

- **Control-Plane `delete_project` Fix (`d129fa5`)**:
  - Updated `DELETE /api/v1/projects/{project_id}` in `apps/control-plane/app/main.py` to flush dependent child records (`ProvisioningJob`, `TestRun`, `SimulationRun`, `SecurityFinding`, `ValidationReport`) before deleting `Environment`, resolving HTTP 500 foreign-key errors on PostgreSQL.
  - Deployed live via `CD - Build & Push to ECR` (`50399612244`, succeeded).
- **Canonical Project Cleanup (Capabilities 100% Preserved)**:
  - Removed all 17 test/duplicate projects from live ENVIOR (`https://enviorlab.app`), local `workspaces/`, test inbox files, and `envior_app.db`.
  - Registered `movingon` and `filmbrain` so ENVIOR's project registry contains **only the 4 canonical projects**: `harborlight`, `movingon`, `envior`, and `filmbrain`.
  - Verified all **201 catalog capabilities** remain intact (`201` before -> `201` after).

---

## 2026-12-14 — Full Phase 0–7 (PR 0–17) Completion & 100% Green CI

- **CI Stabilization (`b836b14`, `5cee6f9`, `e570a73`)**:
  - Resolved 1,647 Ruff lint/format findings, 94 `mypy --strict` errors, 16 pytest `app`-shadowing collection errors (`tests/unit/conftest.py`), and Linux Docker sandbox host-Python interpreter mapping (`workers/testing/sandbox.py`).
  - GitHub Actions CI (`python-checks`, `builder-preview-e2e`, `trivy-scan`, `secret-scan`, `cd-ecr.yml`, `reap-previews.yml`) verified 100% GREEN.
- **Phase 0 (`7a9d372`)**: Reconciled repository, docs, open PRs #9–#18 (marked obsolete/superseded), duplicate implementations, and dependency graph in `docs/BASELINE_RECONCILIATION_PR0.md`.
- **Phase 1 (`bf33adc`, `45a956c`, `0c29e24`, `c10ad18`, `e389152`)**:
  - Added fail-closed Discovery auth, RBAC, tenant isolation, rate limits, and audit guard (`packages/dscvrysrch/auth_guard.py`).
  - Replaced unsafe `pickle` with allowlisted JSON + atomic SQLite WAL persistence with SHA-256 corruption checks across all 12 Discovery stores (`packages/dscvrysrch/persistence.py`), plus SQLite durability for `EnviorIntegrationAdapter` (`packages/envior_integration/adapter.py`).
  - Added formal versioned `DiscoveryHandoffContract` (`2.0.0`) & `DiscoveryEnviorHandoffBroker` (`packages/envior_integration/handoff_contract.py`).
- **Phase 2 (`ffa98e6`, `6786c7a`, `aefffbc`)**:
  - Built 7-specialist `IntegratedSpecialistOrchestrator` (`packages/network_orchestration/specialist_orchestrator.py`).
  - Built `OpportunityValidator` with multi-source triangulation and weak/duplicate/uneconomic rejection (`packages/frontier/opportunity_validation.py`).
  - Built 12-document `EngineeringSpecGenerator` (`workers/foundry/spec_generator.py`).
- **Phase 3 (`0f7f08b`)**: Implemented literal `MDS` CLI (`packages/envior_cli/mds.py`, registered in `pyproject.toml`, installed as `.venv\Scripts\MDS.exe`) with durable SQLite bootstrap and subcommands (`status`, `start`, `stop`, `pause`, `resume`, `history`, `project`, `doctor`).
- **Phase 4 (`80b9fb1`, `d3eea09`, `fb742b9`)**: Built 7-stage durable `UnifiedMDSWorkflowEngine`, `ProjectAwareEnviorBuilder` (provenance + copyleft enforcement), and bounded `AutonomousRepairLoop` with loop-breaker.
- **Phase 5 (`0d5554d`, `a267749`)**: Built 14-gate `IndependentProductVerifier` and `ProductCompletionPublisher` (`Load Built` preview payload + 9-question `PRODUCT_COMPLETION_REPORT.md`).
- **Phase 6 (`f6461dc`, `40908ca`)**: Built separated `PersistentLearningFlywheel` (with evidence+security promotion gate) and `PortfolioEvolutionEngine`.
- **Phase 7 (`cfc8673`, `55d2502`, `dcc5740`, `13fe66e`)**: Built `UnifiedCommandCenterView`, `ProductionControlPlane` (model allowlist, budgets, human approval gates, SHA-256 backup/restore, rollback), live Playwright 17-view Chromium audit (`0` uncaught page errors), 16-step 2-project acceptance pilot (`test_pr17_full_system_acceptance_pilot.py`), and `docs/RELEASE_SIGNOFF_PR0_PR17.md`.


## 2026-12-15 — Specialized Local Qwen System (`LM-01`–`LM-15`), Runner Intelligence, UI/UX Library & Harborlight Upgrade

- **Autonomous Runner Intelligence (`975773f`, `7b71be2`)**:
  - Upgraded `scripts/envior_autonomous_runner.py` with full `LM-XX`/`UI-XX`/`P0-XX`/`PR X.Y` PR extraction (removing the 12-PR truncation cap), phase-ordered execution (`Phase 0 -> 5`), smart target detection (`self_upgrade` vs `workspace_project`), existing external repo detection (`C:\Users\miles\<slug>` with explicit protection for `filmbrain` and `movingon`), mandatory live-wiring instructions, and git-commit verification (rejecting zero-diff no-ops).
- **Specialized Local Qwen Model System (`LM-01`–`LM-15`, `2811163`..`dc57b25`)**:
  - Completed Phases 3–5 (`LM-08` Agent-to-Specialist Binding, `LM-09` Task-Specific Context Engineering, `LM-10` Dynamic Subagent Coordination, `LM-11` Independent Evaluation, `LM-12` Evidence-Based Routing & Learning, `LM-13` Tool Permissions & Isolation, `LM-14` Model Observatory UI + snapshot API, `LM-15` E2E Acceptance Hardening) at `$0.00` local inference cost.
- **Local Model Fleet Optimization (`8abb07d`)**:
  - Replaced slow `qwen4:latest` with `qwen3:8b` (`5.2 GB`) as ENVIOR's default local orchestrator; deleted `qwen4:latest`. Subagents run on `qwen2.5-coder:14b` (`9.0 GB`).
- **Cloud CD Unblocked (`bf22399`)**:
  - Fixed Trivy false-positive (`CRITICAL: Stripe`) in `workers/intelligence/e2e_acceptance_hardening.py`; `CD - Build & Push to ECR` (`49619173209`) succeeded.
- **Intelligence Library UI/UX Assets (`fab28cf`, `209385b`)**:
  - Saved all 24 ENVIOR UI/UX capabilities (`UI-01`–`UI-24`) as `L3` reusable assets in `knowledge/ingestion/envior-uiux-system/capabilities.json` (`242` total local L3 capabilities) and synced `DESIGN.md` across all 12 created `workspaces/*` projects.
- **Harborlight Existing-Repo Upgrade (`89c1b2d`)**:
  - Removed obsolete `C:\Users\miles\harborlight-nonprofit-ops`, ran all 17 Harborlight roadmap PRs + Phase Stitcher + POC Lab (`APPROVED`, readiness `99.0`) + Stitch Canvas sync directly in `C:\Users\miles\harborlight`, and pushed to `OKAYMIMOT/harborlight`.


## 2026-12-18 — Dashboard 404 Sweep (20 Views), Bridge-Free Project Inbox & Harborlight Production Launch

- **Dashboard API_BASE Sweep (`5ee6097`)**:
  - Audited all 34 ENVIOR dashboard views against the control-plane OpenAPI schema (`1,004` registered routes); found 20 frontend views bypassing `API_BASE` with hardcoded relative `/api/v1/...` paths (causing `HTTP 404` on separate origins / Vite dev).
  - Routed all 20 views (`EvidenceOverOptimismView`, `AiSafetyReliabilityView`, `AssemblyFloorView`, `DatabaseChangesView`, `DonationInventoryRulesView`, `HomePortfolioWorkspace`, `IntegrationDesignView`, `IntelligenceCommandCenterView`, `IntelligenceLibraryView`, `ModularMonolithView`, `PlatformArchitectureView`, `ProductionCertificationView`, `ProjectInboxView`, `ProjectPreviewWorkspace`, `RepoTruthView`, `ResourceNetworkView`, `SecurityCorrectnessView`, `SoftwareGalaxyView`, `StabilizationCenterView`, `TenantOwnershipView`) through `API_BASE` and added `apps/dashboard/vite.config.ts` with `/api` and `/health` dev proxies.
- **Bridge-Free Project Inbox (`ea8107f`)**:
  - Added `/api/v1/inbox/go`, `/api/v1/inbox/stop`, and `/api/v1/inbox/auto-populate` to `apps/control-plane/app/project_inbox_routes.py`.
  - Removed all `http://localhost:8787` local bridge dependencies from `ProjectInboxView`, `AgentObservatoryView`, and `BentoOverview` so drag-and-drop roadmap/PR uploads and runner actions work directly against the control-plane API.
- **Live CD Verification**: Both commits pushed to `origin/main` and deployed via `CD - Build & Push to ECR`.
