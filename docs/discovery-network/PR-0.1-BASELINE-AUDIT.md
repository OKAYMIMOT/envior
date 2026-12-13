# Project 0, PR 0.1 — Repository and Ecosystem Baseline Audit

- **Date:** 2026-12-13
- **Repository:** `https://github.com/OKAYMIMOT/envior` (`main` HEAD: `0a3dd27`)
- **Live Control Plane:** `https://enviorlab.app` (AWS ECS Fargate, `us-west-2`, IP-restricted ALB)
- **Specification Reference:** `project-inbox/prs/DISCOVERY_NETWORK_ENVIOR_PR_BACKLOG.md` & `project-inbox/roadmap/DISCOVERY_NETWORK_MASTER_ROADMAP.md`

---

## 1. Existing Inventory (Code, Services, Storage, Deployment)

### Applications (`apps/`)
- `apps/control-plane` — FastAPI Control Plane (`app/main.py`, `auth.py`, `intelligence_routes.py`, `capability_routes.py`, `foundry_routes.py`, `lab_routes.py`, `builder_routes.py`, `jobs_routes.py`, `memory_routes.py`, `fde_routes.py`, `catalog_routes.py`).
- `apps/dashboard` — React/Vite/TypeScript POC Lab Overview dashboard (`Overview`, `Projects`, `Environments`, `Previews`, `Product Viewer`, `AGY Terminal`, `Project Inbox`).

### Packages (`packages/`)
- **ENVIOR Core:** `common_models` (RBAC, state machine), `envior_cli` (`envior` CLI), `envior_mcp` (MCP server), `cloud_adapters` (AWS adapters), `manifest_schema` (manifest validation), `envior_integration` (integration layer).
- **Discovery Network:** `discovery_contracts`, `dscvrysrch`, `frontier`, `evidence`, `ghost`, `pattern`, `aftermath`, `failure_lab`, `humanity_atlas`, `network_orchestration`.

### Workers (`workers/`)
- `workers/intelligence` — Repository fetcher (`staged_repo_clone`), Software DNA analyzer (`dna_analyzer.py`), capability extractor (`extractor.py`), capability catalog & scorecard (`capability_catalog.py`), compatibility engine (`compatibility.py`), model routing (`model_routing.py`).
- `workers/foundry` — Requirements intake (`intake.py`), reuse-first planner (`planner.py`), workspace assembler (`assembler.py`), evolution planner (`evolution.py`), run orchestrator (`run_orchestrator.py`).
- `workers/provisioning`, `workers/testing`, `workers/simulation`, `workers/reporting`, `workers/jobs` — POC Lab environment provisioning, integration harness, simulation, reporting, and SQS job runners.

### Infrastructure, Policies & CI/CD
- **Model Policy (`AGENTS.md`, `workers/intelligence/model_routing.py`):** Planning (`gemini-neon-low`), Execution (`gemini-hydrogen-low`), Local Intelligence (Ollama).
- **AWS ECS Fargate (`infrastructure/aws/ecs/main.tf`):** 3 services (`envior-prod-control-plane`, `envior-prod-dashboard`, `envior-prod-sqs-worker`), RDS PostgreSQL, S3 artifacts bucket, Secrets Manager, IP-restricted ALB.
- **GitHub Actions (`.github/workflows/`):** `ci.yml`, `cd-ecr.yml`, `build-base-images.yml`, `build-preview.yml`, `reap-previews.yml`.

---

## 2. Capability Matrix (Roadmap Mapping & L3 Reuse)

| Discovery Network Layer / Project | Status in ENVIOR | Evidence Path | Action / Reuse |
|---|---|---|---|
| **Project 0: Baseline & Architecture** | **In Progress** | `docs/discovery-network/PR-0.1-BASELINE-AUDIT.md`, `ADR-001` | Complete PR 0.1–0.5 |
| **Project 1: Discovery Core (`dscvrysrch`)** | **Present (Packages)** | `packages/dscvrysrch`, `packages/discovery_contracts` | Verify & wire end-to-end |
| **Projects 2–9: Specialists** | **Present (Packages)** | `packages/frontier`, `evidence`, `ghost`, `pattern`, `aftermath`, `failure_lab`, `humanity_atlas`, `network_orchestration` | Verify contracts & integration |
| **Projects 11–17: ENVIOR Foundry & POC Lab** | **Proven (Live)** | `apps/control-plane`, `workers/foundry`, `docs/benchmarks/vaultflow-run-02.md` | **Reuse as-is**; leverage L3-verified capabilities (`instructor-*`, `resend-python-*`, `openai-swarm-*`, `qdrant-client-*`, `unleash-client-python-*`, `stripe-python-*`) |
| **Projects 18–19: Foundry & Observatory UI** | **Partial** | `apps/dashboard` | Extend existing React/Vite dashboard |
| **Projects 20–22: Model, Trust & Proof** | **Partial** | `workers/intelligence/model_routing.py`, `apps/control-plane/app/auth.py` | Enforce model allowlist & RBAC |

---

## 3. Baseline Test Commands & Evidence
- **Test Runner:** `.\.venv\Scripts\python.exe -m pytest` (`tests/` contains 160 `test_*.py` files)
- **Linter:** `.\.venv\Scripts\python.exe -m ruff check`
- **Audit Verification:** `.\.venv\Scripts\python.exe -m pytest tests/unit/test_pr01_baseline_audit.py`

---

## 4. Contradictions, Risks & Recommended Sequence
1. **Duplicate architecture docs:** Both `docs/architecture/system-architecture.md` and `docs/architecture/SYSTEM_ARCHITECTURE.md` exist (case-only difference on Windows). Consolidate into a single canonical architecture doc.
2. **Deprecated catalog route:** `apps/control-plane/app/catalog_routes.py` is marked `(deprecated)` in favor of `/api/v1/capabilities`.
3. **Recommended Sequence:** Complete PR 0.1 (audit) → PR 0.2 (CI/test baseline) → PR 0.3 (architecture/ADR reconciliation) → Discovery Core vertical slice.
