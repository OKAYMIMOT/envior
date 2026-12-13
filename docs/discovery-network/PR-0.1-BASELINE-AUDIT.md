# Project 0, PR 0.1 — Repository and Ecosystem Baseline Audit

- **Date:** 2026-12-13
- **Repository:** `https://github.com/OKAYMIMOT/envior` (`main` HEAD: `25e0fe0`)
- **Live Control Plane:** `https://enviorlab.app` (AWS ECS Fargate, `us-west-2`, IP-restricted ALB)
- **Specification Reference:** `project-inbox/prs/DISCOVERY_NETWORK_ENVIOR_PR_BACKLOG.md`, `project-inbox/roadmap/DISCOVERY_NETWORK_MASTER_ROADMAP.md`, `project-inbox/roadmap/lack-of-autonomy-in-social-media_roadmap.md`

---

## 1. Existing Inventory (Code, Services, Storage, Deployment)

### Applications (`apps/`)
- `apps/control-plane` — FastAPI Control Plane (`app/main.py`, `auth.py`, `intelligence_routes.py`, `capability_routes.py`, `foundry_routes.py`, `lab_routes.py`, `builder_routes.py`, `jobs_routes.py`, `memory_routes.py`, `fde_routes.py`, `catalog_routes.py`).
- `apps/dashboard` — React/Vite/TypeScript POC Lab Overview dashboard (`Overview`, `Projects`, `Environments`, `Previews`, `Product Viewer`, `AGY Terminal`, `Project Inbox`).

### Packages (`packages/` — 21 packages)
- **ENVIOR Core & UI:** `common_models` (RBAC, state machine), `envior_cli` (`envior` CLI entry point `packages.envior_cli.cli:main`), `envior_mcp` (MCP server), `cloud_adapters` (AWS adapters), `manifest_schema` (manifest validation), `envior_integration` (integration layer), `foundry_ui`, `discovery_ui`.
- **Discovery Network & Specialists:** `discovery_contracts`, `discovery_memory`, `dscvrysrch`, `frontier`, `evidence`, `ghost`, `pattern`, `aftermath`, `failure_lab`, `humanity_atlas`, `network_orchestration`, `agent_orchestration`, `benchmarks`.

### Workers (`workers/` — 9 worker domains)
- `workers/intelligence` — Repository fetcher (`staged_repo_clone`), Software DNA analyzer (`dna_analyzer.py`), capability extractor (`extractor.py`), capability catalog & scorecard (`capability_catalog.py`), compatibility engine (`compatibility.py`), model routing (`model_routing.py`).
- `workers/foundry` — Requirements intake (`intake.py`), reuse-first planner (`planner.py`), workspace assembler (`assembler.py`), evolution planner (`evolution.py`), run orchestrator (`run_orchestrator.py`).
- `workers/provisioning`, `workers/testing`, `workers/simulation`, `workers/reporting`, `workers/jobs`, `workers/deployment`, `workers/security` — POC Lab environment provisioning, integration harness, simulation, reporting, SQS job runners, deployment readiness, and security gates.

### Governance, Policies, Manifests & CI/CD
- **Manifests & Runtime:** `pyproject.toml` (Python `>=3.11`, FastAPI, Pydantic v2, SQLAlchemy, Alembic, Ruff, Mypy strict, Pytest), `Makefile`, `docker-compose.yml`, `.pre-commit-config.yaml`.
- **Policies:** `AGENTS.md` (CLI+API-first, three pillars, security boundaries, provenance/maturity `L0`–`L5`), `CONTRIBUTING.md`, `SECURITY.md`.
- **Model Policy (`AGENTS.md`, `workers/intelligence/model_routing.py`):** Planning (`gemini-neon-low`), Execution (`gemini-hydrogen-low`), Local Intelligence (Ollama). Enforced via `select_allowed_model` and `validate_remote_model`.
- **AWS ECS Fargate (`infrastructure/aws/ecs/main.tf`):** 3 services (`envior-prod-control-plane`, `envior-prod-dashboard`, `envior-prod-sqs-worker`), RDS PostgreSQL, S3 artifacts bucket, Secrets Manager, IP-restricted ALB.
- **GitHub Actions (`.github/workflows/`):** `ci.yml`, `cd-ecr.yml`, `build-base-images.yml`, `build-preview.yml`, `reap-previews.yml`.

---

## 2. Architecture Diagram & Dependency Map

```mermaid
flowchart LR
    CLI["envior CLI (packages/envior_cli)"] --> API["Control Plane API (apps/control-plane)"]
    UI["Dashboard & UI (apps/dashboard, foundry_ui, discovery_ui)"] --> API
    MCP["MCP Adapter (packages/envior_mcp)"] --> API

    API --> CORE["Core Models & Contracts (common_models, discovery_contracts, manifest_schema)"]
    API --> INTEL["Intelligence Workers (workers/intelligence)"]
    API --> FOUNDRY["Foundry Workers (workers/foundry)"]
    API --> LAB["POC Lab & Security Workers (provisioning, testing, simulation, deployment, security, jobs)"]

    DISC["Discovery Specialists (dscvrysrch, frontier, evidence, ghost, pattern, aftermath, failure_lab, humanity_atlas)"] --> CORE
    ORCH["Orchestration & Benchmarks (network_orchestration, agent_orchestration, discovery_memory, benchmarks)"] --> DISC
    ORCH --> API
```

### Dependency Summary
- **Thin clients (`envior_cli`, `envior_mcp`, `apps/dashboard`)** depend on `apps/control-plane` (`/api/v1`) and shared schemas (`common_models`, `manifest_schema`).
- **Discovery Network packages (`dscvrysrch`, specialists, `discovery_memory`)** depend on `discovery_contracts` and connect to ENVIOR through `envior_integration`.
- **Foundry & Intelligence (`workers/intelligence`, `workers/foundry`)** provide reuse-first assembly using L3-verified catalog capabilities and enforce model routing via `workers/intelligence/model_routing.py`.

---

## 3. Capability Matrix (Roadmap Mapping & L3 Reuse)

| Discovery Network Layer / Project | Status in ENVIOR | Evidence Path | Action / Reuse |
|---|---|---|---|
| **Project 0: Baseline & Architecture** | **Verified (In Progress)** | `docs/discovery-network/PR-0.1-BASELINE-AUDIT.md`, `ADR-001`..`ADR-003` | Keep baseline audit synced with `HEAD` |
| **Project 1: Discovery Core (`dscvrysrch`)** | **Implemented** | `packages/dscvrysrch`, `packages/discovery_contracts`, `packages/discovery_memory` | Reuse canonical models, registry, ledger |
| **Projects 2–9: Specialists** | **Implemented** | `packages/frontier`, `evidence`, `ghost`, `pattern`, `aftermath`, `failure_lab`, `humanity_atlas`, `network_orchestration` | Reuse specialist contracts & pipelines |
| **Project 10: Discovery-to-ENVIOR Handoff** | **Implemented** | `packages/envior_integration`, `tests/test_engineering_handoff.py` | Reuse versioned `EngineeringRequest` handoff |
| **Projects 11–17: ENVIOR Foundry, POC Lab & Orchestration** | **Proven (Live)** | `apps/control-plane`, `workers/foundry`, `workers/intelligence`, `packages/agent_orchestration`, `docs/benchmarks/vaultflow-run-02.md` | **Reuse as-is**; enforce L3 reuse-first assembly |
| **Projects 18–19: Foundry & Observatory UI** | **Implemented** | `apps/dashboard`, `packages/foundry_ui`, `packages/discovery_ui` | Extend existing UI modules without duplicating logic |
| **Projects 20–22: Model Governance, Security & Benchmarks** | **Implemented** | `workers/intelligence/model_routing.py`, `workers/security`, `packages/benchmarks`, `apps/control-plane/app/auth.py` | Maintain allowlist, RBAC, and benchmark gates |

### L3-Verified Reusable ENVIOR Capabilities (Do Not Rebuild)
1. `instructor-container-blueprint`
2. `instructor-data-models`
3. `instructor-api-subsystem`
4. `resend-python-container-blueprint`
5. `openai-swarm-data-models`
6. `qdrant-client-data-models`
7. `unleash-client-python-container-blueprint`
8. `stripe-python-api-subsystem`

---

## 4. Baseline Test Commands & Evidence
- **Test Runner:** `.\.venv\Scripts\python.exe -m pytest` (`tests/` contains 269 `test_*.py` files)
- **Linter:** `.\.venv\Scripts\python.exe -m ruff check`
- **Type Checker:** `.\.venv\Scripts\python.exe -m mypy`
- **Audit Verification:** `.\.venv\Scripts\python.exe -m pytest tests/unit/test_pr01_baseline_audit.py`

---

## 5. Contradictions, Risk Register & Recommended Sequence

### Risk Register & Contradictions
| ID | Finding / Risk | Severity | Evidence | Mitigation |
|---|---|---|---|---|
| **R-01** | Case-colliding architecture docs on Windows (`system-architecture.md` vs `SYSTEM_ARCHITECTURE.md`) | Medium | `docs/architecture/` | Consolidate into one canonical architecture doc |
| **R-02** | Deprecated catalog route still mounted | Low | `apps/control-plane/app/catalog_routes.py` | Route all callers to `/api/v1/capabilities` and retire deprecated shim |
| **R-03** | Untracked runtime/workspace artifacts in repo root (`local.db`, `catalog_memory.json`, `workspaces/`) | Medium | `git status` | Keep runtime state gitignored or isolated per workspace |
| **R-04** | Multi-roadmap inbox overlap (`DISCOVERY_NETWORK_*` and `lack-of-autonomy-in-social-media_*`) | Low | `project-inbox/` | Scope PR commits strictly to target files and reuse L3 capabilities |

### Recommended Sequence
1. **PR 0.1 (Baseline Audit)** — Reconcile inventory, capability matrix, dependency map, and risk register (this PR).
2. **PR 0.2 (CI & Test Baseline)** — Verify test suite health and deterministic baseline commands.
3. **PR 0.3 (Architecture & Contract Reconciliation)** — Confirm domain boundaries and ADRs.
4. **Target Product Vertical Slices** — Build on L3-verified ENVIOR capabilities without rebuilding existing modules.
