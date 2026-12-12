# Project 0, PR 0.1 — Repository and Ecosystem Baseline Audit

- **Date:** 2026-12-12
- **Repository:** `https://github.com/OKAYMIMOT/envior` (`main` HEAD: `120eab4`)
- **Live Control Plane:** `https://enviorlab.app` (AWS ECS Fargate, `us-west-2`, IP-restricted ALB)
- **Specification Reference:** `project-inbox/prs/DISCOVERY_NETWORK_MASTER_SPECIFICATION.md` (v1.0)

---

## 1. Existing Inventory (Code, Services, Storage, Deployment)

### Applications (`apps/`)
- `apps/control-plane` — FastAPI Control Plane (`app/main.py`, `auth.py`, `intelligence_routes.py`, `capability_routes.py`, `foundry_routes.py`, `lab_routes.py`, `builder_routes.py`, `jobs_routes.py`, `memory_routes.py`, `fde_routes.py`, `catalog_routes.py`).
- `apps/dashboard` — React/Vite/TypeScript POC Lab Overview dashboard (`13` tabs including `Overview`, `Projects`, `Environments`, `Previews`, `Product Viewer`, `AGY Terminal`, `Project Inbox`).

### Packages (`packages/`)
- `packages/common_models` — Shared RBAC (`Permission`, `Role`), environment state machine, and common domain models.
- `packages/envior_cli` — CLI client (`envior`).
- `packages/envior_mcp` — MCP server (`packages.envior_mcp.server`).
- `packages/cloud_adapters` — AWS/cloud infrastructure adapters.
- `packages/manifest_schema` — Manifest validation schemas.

### Workers (`workers/`)
- `workers/intelligence` — Repository fetcher (`staged_repo_clone`), Software DNA analyzer (`dna_analyzer.py`), capability extractor (`extractor.py`), capability catalog & scorecard (`capability_catalog.py`), compatibility engine (`compatibility.py`).
- `workers/foundry` — Requirements intake (`intake.py`), reuse-first planner (`planner.py`), workspace assembler (`assembler.py`), evolution planner (`evolution.py`), run orchestrator (`run_orchestrator.py`).
- `workers/provisioning`, `workers/testing`, `workers/simulation`, `workers/reporting`, `workers/jobs` — POC Lab environment provisioning, integration harness, simulation, reporting, and SQS job runners.

### Infrastructure & CI/CD
- **AWS ECS Fargate (`infrastructure/aws/ecs/main.tf`):** 3 services (`envior-prod-control-plane`, `envior-prod-dashboard`, `envior-prod-sqs-worker`), RDS PostgreSQL, S3 artifacts bucket, Secrets Manager, ALB restricted to owner IP (`47.149.177.84/32`).
- **GitHub Actions (`.github/workflows/`):** `ci.yml`, `cd-ecr.yml`, `build-base-images.yml`, `build-preview.yml`, `reap-previews.yml`.

---

## 2. Capability Matrix (What Exists vs. What Must Be Built)

| Discovery Network Layer / Component | Status in ENVIOR | Evidence Path | Action for Discovery Network |
|---|---|---|---|
| **ENVIOR Software Foundry & POC Lab** | **Proven (Live)** | `apps/control-plane`, `workers/foundry`, `docs/benchmarks/vaultflow-run-02.md` | **Reuse as-is** via narrow versioned adapter (do NOT rebuild) |
| **RBAC & Token/JWT Auth** | **Proven (Live)** | `apps/control-plane/app/auth.py`, `packages/common_models/rbac.py` | Reuse pattern; extend for Discovery Core project tenancy & approval gates |
| **Software DNA & Capability Catalog** | **Proven (Live)** | `workers/intelligence/*` (46 repos, 48 capabilities live) | Keep owned by ENVIOR; expose via adapter |
| **Discovery Core (Schemas, Evidence Ledger, Knowledge Graph, Registries, Event Bus)** | **Must Be Built** | — | Build in **Project 1 (PR 1.1–PR 1.16)** as independent `services/discovery-core` |
| **Specialized Systems (FRONTIER, EVIDENCE, FAILURE LAB, PATTERN, AFTERMATH, HUMANITY ATLAS, GHOST)** | **Must Be Built** | — | Build sequentially after Project 0 & Project 1 exit gates |

---

## 3. Baseline Test Evidence (`pytest tests/ -q --tb=no`)
- **Result:** `155 passed, 1 failed, 2 skipped, 1 warning in 27.88s`
- **Known Baseline Failure:** `tests/unit/test_lab_operations.py::test_full_lab_operations_and_lifecycle` (recorded for triage; no code rewrite in PR 0.1 per spec).

## 4. Contradictions & Stale Docs Identified
1. **Duplicate architecture docs:** Both `docs/architecture/system-architecture.md` and `docs/architecture/SYSTEM_ARCHITECTURE.md` exist (case-only difference on Windows). Consolidate into a single canonical architecture doc.
2. **Deprecated catalog route:** `apps/control-plane/app/catalog_routes.py` is marked `(deprecated)` in favor of `/api/v1/capabilities`.
3. **Roadmap reconciliation:** `docs/product/ROADMAP.md` covers ENVIOR's standalone phases; Discovery Network's roadmap lives separately under `docs/discovery-network/` so ENVIOR remains independently usable.

---

## 4. Proposed Next PR
- **PR 0.2 — Discovery Network Architecture Decision Record (`docs/discovery-network/ADR-001-DISCOVERY-NETWORK-ARCHITECTURE.md`)**: Lock down ecosystem boundaries, independent deployability, ENVIOR adapter boundary, initial social/industrial research scope (resource recovery & redistribution), autonomy/approval gates, and explicit non-goals.
