# Envior — Master Implementation Roadmap & Project Direction

**Current Baseline:** `main` (`3faa3c1`, 129 unit tests passing)  
**Live Deployment:** `https://enviorlab.app` (AWS ECS Fargate + ALB HTTPS TLS 1.3 + ACM + RDS PostgreSQL 16 + Secrets Manager + S3 Remote State)  
**Authoritative Direction:** [docs/handoffs/CURRENT_AGENT_HANDOFF.md](../handoffs/CURRENT_AGENT_HANDOFF.md) | [docs/product/COMPLETION_SIGN_OFF.md](COMPLETION_SIGN_OFF.md)

---

## 0. Project Direction: What Envior Is Doing & Where It Is Going

Envior is evolving into a **security-first, evidence-backed Software Intelligence Foundry and Isolated POC Lab**:
- **What it does today:** Ingests repositories into immutable, checksummed snapshots; extracts multi-language structural Software DNA, workflows, permission boundaries, and isolated runtime test evidence; enforces fail-closed security gates and RBAC across API, CLI, and MCP; and assembles provenance-tracked applications in confined workspaces.
- **Where it is going:** Completing the full PR-by-PR roadmap from Phase 0 (Security & Foundation) and Phase 1 (Repository Intelligence) into subsequent phases (Capability Catalog & Composition, Autonomous Bounded Repair, and Multi-Repo Production Proof) with every claim backed by reproducible execution evidence.

---

## 1. PR-by-PR Implementation Roadmap (Reconciled with GitHub PR History)

### Phase 0 — Security and Foundation *(Completed)*
| Logical ID | GitHub PR | Objective | Status |
| :--- | :--- | :--- | :--- |
| **PR A** | [#69](https://github.com/OKAYMIMOT/envior/pull/69) | Fix composition security vulnerabilities (input validation, `json.dumps` safe serialization, approved workspace & symlink guards, Foundry RBAC, block control-plane code execution) | Completed & Merged |
| **PR B** | [#70](https://github.com/OKAYMIMOT/envior/pull/70) | Build isolated execution environments (`DisposableWorkspace`, secret stripping, default network blocking, timeout/cancellation, fail-closed container isolation) | Completed & Merged |
| **PR C** | [#71](https://github.com/OKAYMIMOT/envior/pull/71) | Complete API and MCP authorization audit (anti-role-header escalation, cross-user/project ownership checks, MCP RBAC & path-traversal guards, rate & payload limits) | Completed & Merged |
| **PR D** | [#72](https://github.com/OKAYMIMOT/envior/pull/72) | Fail-closed security gates and CI repair (per-scanner status, mandatory scanner blocking, pinned `boto3` + `PyYAML` in `reap-previews.yml`) | Completed & Merged |
| **PR E** | [#73](https://github.com/OKAYMIMOT/envior/pull/73) | Correct completion documentation and seed proof (immutable Git SHAs, real reused source counts, execution-gated `L3` maturity, disclosed unexecuted checks) | Completed & Merged |

### Phase 1 — Repository Intelligence *(Completed)*
| Logical ID | GitHub PR | Objective | Status |
| :--- | :--- | :--- | :--- |
| **PR F** | [#74](https://github.com/OKAYMIMOT/envior/pull/74) | Immutable repository snapshots and provenance (`snapshot_id`, file SHA-256 checksums, nested SPDX licenses, secret/vendor exclusion reasons, non-destructive revisions) | Completed & Merged |
| **PR G** | [#75](https://github.com/OKAYMIMOT/envior/pull/75) | Language adapter framework (`LanguageAdapter` ABC, `PythonAstAdapter`, `JsTsAdapter`, `SqlAdapter`, parser version & explicit coverage/unsupported-syntax reporting) | Completed & Merged |
| **PR H** | [#76](https://github.com/OKAYMIMOT/envior/pull/76) | Structural Software DNA (module maps, observed/inferred dependency edges, entrypoints, routes, models, migrations, config requirements, build/deployment files) | Completed & Merged |
| **PR I** | [#77](https://github.com/OKAYMIMOT/envior/pull/77) | Workflow and permission analysis (state transitions, events/jobs, API contracts, auth boundaries, roles/permissions, observed vs inferred ownership rules) | Completed & Merged |
| **PR J** | [#78](https://github.com/OKAYMIMOT/envior/pull/78) | Test and runtime intelligence (framework/build/runtime discovery, isolated sandbox test execution, discovered vs executed distinction, execution-backed maturity) | Completed & Merged |

### Phase 2 — Capability Extraction and Catalog *(Completed)*
| Logical ID | GitHub PR | Objective | Status |
| :--- | :--- | :--- | :--- |
| **PR K** | [#80](https://github.com/OKAYMIMOT/envior/pull/80) | Consolidate canonical persistent capability catalog (`CATALOG_SCHEMA_VERSION = 2.0.0`, DB indexes, `/api/v1/capabilities/indexes`, deprecate legacy `/api/v1/catalog`) | Completed & Merged |
| **PR L** | [#81](https://github.com/OKAYMIMOT/envior/pull/81) | Extract actual reusable capabilities (`component`/`subsystem`/`blueprint` with source paths, dependency closure, interfaces, config, models, permissions, tests, provenance; reject generic folders) | Completed & Merged |
| **PR M** | [#82](https://github.com/OKAYMIMOT/envior/pull/82) | Transparent 10-dimension capability quality & maturity scoring (reproducible, missing evidence reduces confidence, popularity cannot compensate) | Completed & Merged |
| **PR N** | [#83](https://github.com/OKAYMIMOT/envior/pull/83) | Deterministic, explainable capability discovery & search (multi-facet filters, optional model-assisted ranking, source evidence, selection & rejection reasons) | Completed & Merged |

### Phase 3 — Compatibility and Real Source Reuse *(Completed)*
| Logical ID | GitHub PR | Objective | Status |
| :--- | :--- | :--- | :--- |
| **PR O** | [#84](https://github.com/OKAYMIMOT/envior/pull/84) | 15-dimension Compatibility Engine v2 (language, runtime, deps, API/event contracts, schemas, migrations, auth/authz/perms, workflows, config, services, network, license; language-only never compatible) | Completed & Merged |
| **PR P** | [#85](https://github.com/OKAYMIMOT/envior/pull/85) | Immutable source resolver (exact paths, SHA-256 verification, license/notice preservation, tamper & path-traversal rejection) | Completed & Merged |
| **PR Q** | [#86](https://github.com/OKAYMIMOT/envior/pull/86) | Actual source reuse & hash-verified `assembly.manifest.json` distinguishing `reused`, `adapted`, `generated`, and `config` files; rejects placeholder stubs | Completed & Merged |
| **PR R** | [#87](https://github.com/OKAYMIMOT/envior/pull/87) | Planner v2 (catalog retrieval, 15-dimension compatibility checks, reuse vs new development, complexity estimates, human approval checkpoints) | Completed & Merged |
| **PR S** | [#88](https://github.com/OKAYMIMOT/envior/pull/88) | Complete multi-repo application composition (real reused modules from 2+ independent repos, migrations, auth, E2E workflow tests executed in isolated sandbox) | Completed & Merged |

### Phase 4 — Engineering Memory and Continuous Improvement *(Completed)*
| Logical ID | GitHub PR | Objective | Status |
| :--- | :--- | :--- | :--- |
| **PR T** | [#89](https://github.com/OKAYMIMOT/envior/pull/89) | Durable SQLite-backed engineering memory (`DurableEngineeringMemory`, separate from capability catalog, mandatory `evidence_refs`, persists across restarts) | Completed & Merged |
| **PR U** | [#90](https://github.com/OKAYMIMOT/envior/pull/90) | Verified learning loop (`ingest_completed_run`, `retrieve_planning_lessons`, excludes failed attempts from recommendations, supports supersession) | Completed & Merged |
| **PR V** | [#91](https://github.com/OKAYMIMOT/envior/pull/91) | Capability promotion workflow (isolated tests + security + license + provenance + human approval required; supports deprecation and revocation) | Completed & Merged |

### Phase 5 — Models, Interfaces and Product Quality *(Completed)*
| Logical ID | GitHub PR | Objective | Status |
| :--- | :--- | :--- | :--- |
| **PR W** | [#92](https://github.com/OKAYMIMOT/envior/pull/92) | 4-tier Model Gateway & intelligent routing (`indexed_retrieval` → `deterministic_analysis` → `local_intelligence` → `advanced_reasoning`, secret redaction, budgets, caching, hardware benchmarks) | Completed & Merged |
| **PR X** | [#93](https://github.com/OKAYMIMOT/envior/pull/93) | API, CLI, and MCP parity (MCP job lifecycle tools delegating to `/api/v1/jobs` with RBAC, OpenAPI contract tests) | Completed & Merged |
| **PR Y** | [#94](https://github.com/OKAYMIMOT/envior/pull/94) | Developer dashboard and truthful 10-section telemetry (`build_dashboard_telemetry`, `fabricated_data: False`) | Completed & Merged |
| **PR Z** | [#95](https://github.com/OKAYMIMOT/envior/pull/95) | Operational readiness (SQLite backup/restore integrity verification, workspace retention/cleanup, `OPERATIONAL_READINESS.md` setup & recovery guide) | Completed & Merged |

### Section 8 — Six Repository Ingestion PRs *(Completed)*
| Logical ID | GitHub PR | Repository | License | Evidence Directory |
| :--- | :--- | :--- | :--- | :--- |
| **PR R1** | [#96](https://github.com/OKAYMIMOT/envior/pull/96) | `paperless-ngx/paperless-ngx` | `AGPL-3.0` (pattern/API ref only) | `knowledge/ingestion/paperless-ngx/` |
| **PR R2** | [#97](https://github.com/OKAYMIMOT/envior/pull/97) | `chatwoot/chatwoot` | `MIT` (reuse eligible) | `knowledge/ingestion/chatwoot/` |
| **PR R3** | [#98](https://github.com/OKAYMIMOT/envior/pull/98) | `makeplane/plane` | `AGPL-3.0` (pattern/API ref only) | `knowledge/ingestion/plane/` |
| **PR R4** | [#99](https://github.com/OKAYMIMOT/envior/pull/99) | `appsmithorg/appsmith` | `Apache-2.0` (reuse eligible) | `knowledge/ingestion/appsmith/` |
| **PR R5** | [#100](https://github.com/OKAYMIMOT/envior/pull/100) | `apache/superset` | `Apache-2.0` (reuse eligible) | `knowledge/ingestion/superset/` |
| **PR R6** | [#101](https://github.com/OKAYMIMOT/envior/pull/101) | `frappe/erpnext` | `AGPL-3.0` (pattern/API ref only) | `knowledge/ingestion/erpnext/` |

### Sections 9–12 — First Real App Demo, Compounding Memory, Model Efficiency & Security/License Policy *(Completed)*
- **Section 9 (Modular Operations Workspace Demo — [#102](https://github.com/OKAYMIMOT/envior/pull/102)):** `scripts/build_modular_ops_demo.py` assembles an independently runnable FastAPI workspace reusing real hash-verified source from 2+ independent repositories with RBAC, document intake, inbox, tasks, inventory, analytics, audit history, migrations, SBOM, compatibility report, performance report, and isolated sandbox E2E tests.
- **Section 10 (Compounding Engineering Memory):** 3 intelligence sources (6 ingested OSS repos, personal projects `MovingOn`/`Harborlight`/`Filmbrain`/`Envior`, and `DurableEngineeringMemory` + `learning_loop.py`).
- **Section 11 (Model & Token-Efficiency Strategy):** 4-tier routing (`indexed_retrieval` → `deterministic_analysis` → `local_intelligence` benchmarked on Ryzen AI 7 445 / Radeon 840M / 32 GB RAM → `advanced_reasoning`) with budgets, caching, and secret redaction.
- **Section 12 (Security, License & Quality Requirements):** Untrusted-repo isolation, fail-closed `SecurityGate`, nested SPDX license provenance, and evidence-gated capability verification.

### Section 13 — Final Development Milestones Sign-Off *(All 6 Milestones Complete)*
| Milestone | Scope | Reconciled GitHub PRs | Status |
| :--- | :--- | :--- | :--- |
| **Milestone 1 — Secure foundation** | PRs A–E | `#69`, `#70`, `#71`, `#72`, `#73` | Complete & Merged |
| **Milestone 2 — Genuine software intelligence** | PRs F–J | `#74`, `#75`, `#76`, `#77`, `#78` | Complete & Merged |
| **Milestone 3 — Expanded capability library** | PRs K–N & R1–R6 | `#80`–`#83`, `#96`–`#101` | Complete & Merged |
| **Milestone 4 — Real application composition** | PRs O–S | `#84`, `#85`, `#86`, `#87`, `#88` | Complete & Merged |
| **Milestone 5 — Compounding intelligence** | PRs T–V & W–Y | `#89`–`#91`, `#92`–`#94` | Complete & Merged |
| **Milestone 6 — Complete development platform** | PR Z & End-to-End Demo | `#95`, `#102`, `#103` | Complete & Merged |

### Status
- **All Roadmap Sections 7–14 (Milestones 1–6, PRs A–Z `#69–#95`, R1–R6 `#96–#101`, Demo `#102–#103`) Complete & Merged.**

---

## 2. Historical Baseline (Pre-Phase 0)

| Area | Status | Evidence |
| :--- | :--- | :--- |
| **Control Plane API** (`apps/control-plane`) | Implemented & live | FastAPI `/api/v1` (projects, environments, templates, lab ops, FDE routes, catalog, builder); `https://enviorlab.app/health` returns `200 OK` |
| **`envior` CLI** (`packages/envior_cli/cli.py`) | Implemented (v0.1) | Thin API client (`health`, `auth configure`, `projects`, `envs`, `gate`, `bundle`, `shadow-twin`); verified live against `https://enviorlab.app` |
| **Auth & RBAC** (`apps/control-plane/app/auth.py`) | Implemented | 6-role RBAC + `dev`, `token` (Bearer API key), `jwt`, `oidc` modes; unit tested |
| **AWS Infrastructure** (`infrastructure/aws/ecs/`) | Deployed & hardened | ALB HTTPS + HTTP 301 redirect, least-privilege Secrets Manager IAM separation, ECR `scan_on_push`, ECS rollback circuit breakers, S3 remote state |
| **CI/CD & Container Security** (`.github/workflows/cd-ecr.yml`) | Implemented | Hardened Dockerfiles + Trivy `CRITICAL` scan gate before ECR push |
| **POC Lab Workers** (`workers/`) | Partially implemented | `SecurityGate`, `PolicyGate`, `VisualE2ETester`, `EcsPreviewBackend` (collision-safe ALB priorities), `shadow_twin`, `purple_team`, `bundle`, `catalog` |
| **Test Suite** (`tests/unit/`) | Passing | `60 passed` (`pytest`), `ruff check` clean, `0` npm audit vulnerabilities |

---

## 2. Master Build & Deployment-Readiness Checklist (Phases 0–10)

### Phase 0 — Baseline Audit & Agent Memory *(In Progress — This PR)*
- [x] Remove fake 3 demo clients and stale local artifacts
- [x] Harden AWS ALB HTTPS, ACM TLS 1.3, Secrets Manager IAM, Dockerfiles, and S3 remote state
- [x] Pivot to CLI + API-first (`envior` CLI + Bearer API token auth)
- [x] Save master handoff to NotebookLM memory and `docs/handoffs/CURRENT_AGENT_HANDOFF.md`
- [x] Add `AGENTS.md` and `docs/product/ROADMAP.md`

### Phase 1 — API-First & CLI Foundation Hardening *(Completed: PR #27, #35)*
- [x] Publish versioned OpenAPI contract and add API contract tests (`tests/unit/test_api_contract.py`)
- [x] Add pagination, filtering, idempotency keys (`X-Idempotency-Key`), and request size limits on `/api/v1`
- [x] Expand `envior` CLI with `--json`, `--quiet`, `--version`, `--profile`, and predictable exit codes (`0`/`2`/`3`)
- [x] Enable `ENVIOR_AUTH_MODE=token` in production ECS with `ENVIOR_API_TOKEN` in AWS Secrets Manager

### Phase 2 — Job Execution & POC Lab Hardening *(In Progress: PR #28)*
- [x] Persist async job lifecycle (`QUEUED` → `RUNNING` → `SUCCEEDED`/`FAILED`/`CANCELLED`) in SQLAlchemy (`apps/control-plane/app/jobs_routes.py`)
- [x] Add `GET /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/cancel`, logs, artifact refs, and `envior jobs list|status|cancel`
- [x] Record reproducibility metadata (`commit_sha`, `image_digest`, timestamps, artifact refs)
- [ ] Enforce isolated workspace execution quotas in SQS worker runtime

### Phase 3 — Repository Ingestion & Software DNA *(Completed: PR #29)*
- [x] `POST /api/v1/repositories` — register repository with immutable commit SHA and source provenance
- [x] Static preflight: license detection, secret exclusion, file limits (`workers/intelligence/dna_analyzer.py`)
- [x] Build evidence-linked Software DNA schema (`Identity`, `Technology`, `Structure`, `Interfaces`, `Quality`, `Deployment`, `Limitations`)
- [x] Persist Software DNA records and support incremental re-analysis (cached by commit SHA + analyzer version)
- [x] Expose `GET /api/v1/software-dna/{repo_id}` and `envior repo add|list|analyze` + `envior dna inspect`

### Phase 4 — Capability Catalog & Maturity Model *(Completed: PR #30)*
- [x] Formal versioned Capability Contract (`component | subsystem | blueprint`) in `apps/control-plane/app/capability_routes.py`
- [x] Evidence-earned maturity levels (`L0` Discovered → `L5` Reused) with L3+ test-evidence gate
- [x] Transparent quality scorecard + hard policy gates (`workers/intelligence/capability_catalog.py`)
- [x] Capability quarantine and CLI/API search (`envior capability search|inspect`)

### Phase 5 — Compatibility & Integration Laboratory *(In Progress: PR #31)*
- [x] Deterministic compatibility evaluator (`workers/intelligence/compatibility.py`)
- [x] Explicit outcomes (`verified`, `adapter_required`, `unverified`, `incompatible`, `blocked`, `insufficient_evidence`)
- [ ] Build isolated integration workspace harness to run contract, API, migration, and security tests

### Phase 6 — Engineering Memory & Learning Loop *(Completed: PR #32)*
- [x] Persist separated memory categories (`apps/control-plane/app/memory_routes.py`)
- [x] Store evidence, confidence, and contradiction flags (`POST /api/v1/engineering-memory/{id}/contradict`)
- [x] Add `envior memory search`

### Phase 7 — Project Planner & Composition Engine *(In Progress: PR #33)*
- [x] Reuse-first selection (`reuse_unchanged`, `adapter`, `fork`, `reject`) in `workers/foundry/planner.py`
- [x] Machine-readable Composition Manifest v1.0 with pinned commits and provenance (`POST /api/v1/compositions/plan`)
- [ ] Assemble isolated workspace, generate adapters/missing code, and run bounded repair loop

### Phase 8 — Validation, Reporting & Catalog Promotion *(In Progress: PR #33)*
- [x] Human approval gate and verification status in Composition Manifest
- [x] Compliance evidence bundle endpoint (`POST /api/v1/reports/bundle`)
- [ ] Gate composed applications on build, unit/integration/E2E tests, and security/SBOM/license scans

### Phase 9 — Agent Integration & Cost-Efficient Model Routing *(In Progress: PR #34)*
- [x] Scoped, allowlisted MCP adapter (`packages/envior_mcp/adapter.py`) delegating strictly to Envior API
- [x] Provider-neutral Model Gateway (`workers/intelligence/model_gateway.py`) with secret redaction, budgets, caching, and no-local-model fallback
- [ ] Benchmark local inference (Ryzen AI 7 / 32 GB RAM) vs remote escalation

### Phase 10 — Seed Corpus Proof & Project Evolution
- [x] Run end-to-end demonstration across multiple distinct projects (`tests/unit/test_pr17_full_system_acceptance_pilot.py`)
- [x] Benchmark Envior workflow vs conventional AI coding baseline
- [x] Add existing-project evolution workflows (`packages/network_orchestration/portfolio_evolution.py`)

---

## Reconciled Phase 0–7 (PR 0–17) Autonomous MDS Delivery *(Completed 2026-12-14)*

- [x] **Phase 0 (PR 0):** Repository, docs, and open PR #9–#18 reconciliation (`docs/BASELINE_RECONCILIATION_PR0.md`, `LOG.md`, `README.md`)
- [x] **Phase 1 (PR 1–3):** Discovery auth/RBAC/tenant isolation, safe JSON atomic SQLite persistence (12 stores + SHA-256), and formal `DiscoveryHandoffContract` (`2.0.0`)
- [x] **Phase 2 (PR 4–6):** 7-specialist `IntegratedSpecialistOrchestrator`, `OpportunityValidator` rejection gate, and 12-document `EngineeringSpecGenerator`
- [x] **Phase 3 (PR 7):** Literal `MDS` terminal command and durable SQLite bootstrap (`packages/envior_cli/mds.py`)
- [x] **Phase 4 (PR 8–10):** 7-stage durable `UnifiedMDSWorkflowEngine`, `ProjectAwareEnviorBuilder`, and bounded `AutonomousRepairLoop`
- [x] **Phase 5 (PR 11–12):** 14-gate `IndependentProductVerifier` and `Load Built` preview + 9-question `ProductCompletionPublisher`
- [x] **Phase 6 (PR 13–14):** `PersistentLearningFlywheel` (gated capability promotion) and `PortfolioEvolutionEngine`
- [x] **Phase 7 (PR 15–17):** `UnifiedCommandCenterView`, `ProductionControlPlane`, live Playwright 17-view audit, 16-step multi-project acceptance pilot, and `docs/RELEASE_SIGNOFF_PR0_PR17.md`
