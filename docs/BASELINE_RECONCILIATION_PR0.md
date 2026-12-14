# Phase 0 — Repository, Documentation & Existing PR Reconciliation (PR 0)

**Baseline Commit:** `8d8bd8b` (December 14, 2026)  
**Repository:** `https://github.com/OKAYMIMOT/envior`  
**Latest Verified CI Run:** `#49358140693` (**100% GREEN** — `python-checks`, `builder-preview-e2e`, `trivy-scan`, `secret-scan`)

---

## 1. Real Baseline Audit

| Area | Verified Status | Evidence |
|---|---|---|
| Python Lint & Format | Passing (0 findings, 842 files) | `ruff check .` & `ruff format --check .` |
| Strict Type Checking | Passing (0 errors, 236 files) | `mypy packages` |
| Unit Tests | Passing (1,260+ passed, 0 failed) | `pytest` |
| Sandbox Isolation (Linux/Windows) | Passing (Docker interpreter mapping fixed) | `workers/testing/sandbox.py`, `tests/unit/test_isolated_build_env.py` |
| Builder Preview E2E | Passing in CI (Playwright dry-run) | `.github/workflows/ci.yml` (`builder-preview-e2e`) |
| Dashboard Playwright Audit | Verified locally (17/17 views + `/ui`, 0 page errors); not yet wired as a live multi-service CI job | Local Chromium audit + `tests/unit/test_dashboard_ui_audit.py` |
| CD / ECR & Preview Reaper | Passing | `.github/workflows/cd-ecr.yml`, `reap-previews.yml` |

---

## 2. Open PRs #9–#18 Triage

All 10 open PRs (`#9` through `#18`) were opened on **2026-12-07** during early Milestone 2–11 scaffolding and are **Obsolete / Superseded by `main`**:

| PR # | Branch | Title | Verdict |
|---|---|---|---|
| #9 | `feat/alembic-migrations` | Alembic Database Migrations (Milestone 2) | **Obsolete** — Alembic migrations already live under `apps/control-plane/alembic/` |
| #10 | `docs/cost-controls` | Cost & Operational Guardrails | **Obsolete** — Superseded by `docs/AWS_PAUSE_AND_DESTROY.md` and budget enforcement in `workers/intelligence/budget_enforcement.py` |
| #11 | `feat/testing-simulation-workers` | Testing & Simulation Worker Stubs | **Obsolete** — Real testing/chaos/repair workers implemented in `workers/testing/` |
| #12 | `feat/template-compose-stubs` | Local Runnable Template Stubs | **Obsolete** — Superseded by `docker-compose.local.yml` and `templates/` |
| #13 | `feat/reporting-worker` | Security & Reporting Worker Stubs | **Obsolete** — Real security gates & reporting live in `workers/security/` and `packages/failure_lab/` |
| #14 | `feat/policy-templates` | Baseline IAM, Network & Quota Policies | **Obsolete** — Superseded by `packages/common_models/permission_boundaries.py` and `packages/dscvrysrch/security_ops.py` |
| #15 | `feat/dashboard-forms` | Dashboard Project Creation Form | **Obsolete** — Full 17-view React dashboard live in `apps/dashboard/` |
| #16 | `feat/dev-smoke-script` | Local E2E Smoke Script | **Obsolete** — Superseded by `tests/` E2E suites and `tests/unit/test_pr3_discovery_envior_integration.py` |
| #17 | `feat/dockerize-apps` | Dockerize Control Plane & Dashboard | **Obsolete** — Superseded by production Dockerfiles & `cd-ecr.yml` |
| #18 | `infra/aws-hcl-modules` | Pre-written OpenTofu AWS HCL Modules | **Obsolete** — Superseded by `infrastructure/` |

---

## 3. Duplicate Implementation Inventory

1. **Root `app/` vs `apps/control-plane/app/`**:
   - Root `app/` is a standalone discrepancy/remediation prototype tested by top-level `tests/test_pr*.py`.
   - `apps/control-plane/app/` is the canonical ENVIOR Control Plane API tested by `tests/unit/*.py` (isolated via `tests/unit/conftest.py`).
2. **Discovery Service (`packages/dscvrysrch/`) vs Specialist Packages (`packages/frontier/`, `packages/evidence/`, `packages/failure_lab/`, `packages/pattern/`, `packages/aftermath/`, `packages/humanity_atlas/`, `packages/ghost/`)**:
   - `packages/dscvrysrch/` is the HTTP API & persistent store boundary.
   - The 7 specialist packages hold domain logic and are unified under `packages/network_orchestration/` (PR 4).

---

## 4. Remaining Work Dependency Graph (PR 1 → PR 6)

```mermaid
flowchart LR
    PR0["PR 0: Baseline Reconciliation"] --> PR1["PR 1: Discovery Auth & Tenant Isolation"]
    PR0 --> PR2["PR 2: Canonical Persistence & Integrity"]
    PR1 --> PR3["PR 3: Discovery-to-ENVIOR Handoff Contract"]
    PR2 --> PR3
    PR2 --> PR4["PR 4: 7-Specialist Discovery Orchestrator"]
    PR4 --> PR5["PR 5: Real-World Opportunity Validation"]
    PR5 --> PR6["PR 6: 12-Doc Engineering Spec Generator"]
    PR3 --> PR6
```

Every PR has explicit acceptance criteria and automated test coverage in `tests/unit/test_pr*.py`.
