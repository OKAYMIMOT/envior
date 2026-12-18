# ADR-002 (PR 0.3): Architecture and Contract Reconciliation

- **Status:** Accepted
- **Date:** 2026-12-13
- **PR:** PR 0.3 — Architecture and contract reconciliation
- **Related:** `docs/discovery-network/ADR-001-DISCOVERY-NETWORK-ARCHITECTURE.md`, `docs/discovery-network/PR-0.1-BASELINE-AUDIT.md`

---

## 1. Context & Purpose
`ADR-001` defined the target Discovery Network ecosystem boundaries, while `PR-0.1-BASELINE-AUDIT.md` inventoried the ENVIOR baseline. Since then, the Discovery Network packages (`packages/discovery_contracts`, `packages/dscvrysrch`, `packages/envior_integration`, `packages/frontier`, `packages/evidence`, `packages/failure_lab`, `packages/pattern`, `packages/aftermath`, `packages/humanity_atlas`, `packages/ghost`, `packages/network_orchestration`) have been implemented alongside ENVIOR (`apps/control-plane`, `apps/dashboard`, `workers/*`).

This ADR reconciles the **actual implemented codebase** with the roadmap target, documents domain boundaries with explicit owners and migration paths, and records incremental-only changes.

---

## 2. Actual Architecture vs. Roadmap Target

| Roadmap Target | Actual Implementation in Code | Status & Reconciliation |
|---|---|---|
| `services/dscvrysrch` | `packages/dscvrysrch/` (`app.py`, `auth.py`, `evidence_ledger.py`, `knowledge_graph.py`, `registries.py`, `routes_*.py`) | **Implemented as `packages/dscvrysrch`**. Keep `packages/dscvrysrch` as the canonical package; deployable standalone via `packages.dscvrysrch.app`. |
| Canonical Schemas & Contracts | `packages/discovery_contracts/` (`models.py`, `api_contracts.py`, `governance.py`, `benchmarks.py`, `schemas/`) | **Implemented.** Single source of truth for cross-system schemas and API/event contracts. |
| ENVIOR Narrow Adapter | `packages/envior_integration/` | **Implemented.** Bridges Discovery Network to ENVIOR Control Plane (`/api/v1/*`) without absorbing ENVIOR. |
| Specialized Systems (`FRONTIER`, `EVIDENCE`, `FAILURE LAB`, `PATTERN`, `AFTERMATH`, `HUMANITY ATLAS`, `GHOST`) | `packages/frontier/`, `packages/evidence/`, `packages/failure_lab/`, `packages/pattern/`, `packages/aftermath/`, `packages/humanity_atlas/`, `packages/ghost/` | **Implemented as independent packages.** Each has its own domain modules and benchmark/validation suites. |
| Network Orchestration & Agent Coordination | `packages/network_orchestration/` (`workflow_engine.py`, `task_router.py`, `approval_queue.py`, `capability_registry.py`, `evaluation_harness.py`), `packages/agent_orchestration/` (`task_assignment.py`) | **Implemented.** Coordinates multi-system workflows, agent task assignment, and human approval gates. |
| Discovery Memory & Learning | `packages/discovery_memory/` (`store.py`, `retrieval.py`, `engineering_learning.py`, `negative_knowledge.py`, `learning_verification.py`, `improvement_evaluation.py`) | **Implemented.** Persists verified findings, negative knowledge, and engineering learning records. |
| Discovery & Foundry UI Surfaces | `packages/discovery_ui/` (`discovery_home.py`), `packages/foundry_ui/` (`foundry_home.py`, `assembly_floor.py`, `launch_deck.py`, `software_galaxy.py`, etc.) | **Implemented.** Thin UI view-model/rendering packages backed by canonical contracts. |
| Evaluation & Benchmarks | `packages/benchmarks/` (`harness.py`, `engineering.py`, `autonomous_challenge.py`, `cross_domain_repeatability.py`, `pilot_evaluation.py`, `specialist_collaboration.py`) | **Implemented.** Reproducible benchmark suites for integration, engineering, and pilot evaluation. |
| ENVIOR Foundry & POC Lab | `apps/control-plane/`, `apps/dashboard/`, `workers/foundry/`, `workers/intelligence/`, `workers/provisioning/`, `workers/deployment/`, `workers/jobs/`, `workers/reporting/`, `workers/security/`, `workers/simulation/`, `workers/testing/` | **Preserved independent product.** |

---

## 3. Domain Boundaries, Owners, and Migration Paths

| Boundary / Package | Owner | Allowed Dependencies | Migration Path (Incremental Only) |
|---|---|---|---|
| `apps/control-plane`, `workers/*`, `packages/envior_cli`, `packages/envior_mcp` | **ENVIOR Core** | `packages/common_models`, `packages/manifest_schema`, `packages/cloud_adapters` | No structural rewrite. Deprecate `catalog_routes.py` in favor of `/api/v1/capabilities` when all clients migrate. |
| `packages/discovery_contracts` | **Discovery Core** | Standard library / Pydantic | Versioned schemas (`schemas/`); additive-only changes with backward-compatibility tests. |
| `packages/dscvrysrch` | **Discovery Core** | `packages/discovery_contracts`, `packages/common_models` | Expose ASGI app (`packages.dscvrysrch.app`) for independent ECS/container deployment when needed; no `services/dscvrysrch` duplication. |
| `packages/envior_integration` | **ENVIOR / Discovery Bridge** | `packages/discovery_contracts` | Maintain narrow versioned HTTP/adapter contract to ENVIOR `/api/v1/*`. |
| Specialized Systems (`frontier`, `evidence`, `failure_lab`, `pattern`, `aftermath`, `humanity_atlas`, `ghost`) | **Respective System Owners** | `packages/discovery_contracts`, `packages/dscvrysrch` | Keep systems decoupled from each other; communicate via `packages/discovery_contracts` and `packages/network_orchestration`. |
| `packages/network_orchestration`, `packages/agent_orchestration` | **Network Orchestration** | `packages/discovery_contracts`, `packages/dscvrysrch`, specialized system interfaces | Enforce human approval gates (`approval_queue.py`), task routing (`task_router.py`), and task assignment without duplicating domain logic. |
| `packages/discovery_memory` | **Discovery Core** | `packages/discovery_contracts` | Keep memory storage and retrieval versioned; never silently promote unverified claims to facts. |
| `packages/discovery_ui`, `packages/foundry_ui` | **Experience / UI** | `packages/discovery_contracts`, `packages/common_models` | Thin UI layer only; all mutations and business rules must remain in backend/API services. |
| `packages/benchmarks` | **Evaluation & Quality** | `packages/discovery_contracts`, `packages/network_orchestration`, `packages/envior_integration` | Maintain deterministic, reproducible benchmark harnesses without introducing production runtime coupling. |

---

## 4. Identified Coupling, Duplicate Services & Contracts

1. **Duplicate Architecture Docs (Documentation Only):** `docs/architecture/system-architecture.md` and `docs/architecture/SYSTEM_ARCHITECTURE.md` both exist (case-only difference on Windows). **Action:** Consolidate in a dedicated docs cleanup PR; do not duplicate in code.
2. **Deprecated Route:** `apps/control-plane/app/catalog_routes.py` is deprecated in favor of `/api/v1/capabilities`. **Action:** Keep until clients are verified migrated.
3. **API & Event Contracts:** Canonicalized in `packages/discovery_contracts/api_contracts.py` and `packages/discovery_contracts/models.py`, with FastAPI routes in `packages/dscvrysrch/routes_*.py`.
4. **L3-Verified ENVIOR Capabilities:** Reuse existing verified blueprints/models (`instructor-container-blueprint`, `instructor-data-models`, `instructor-api-subsystem`, `resend-python-container-blueprint`, `openai-swarm-data-models`, `qdrant-client-data-models`, `unleash-client-python-container-blueprint`, `stripe-python-api-subsystem`) rather than rebuilding.

---

## 5. Decision
- **Adopt incremental reconciliation:** Do not rename `packages/dscvrysrch` to `services/dscvrysrch` or rewrite existing packages.
- **Enforce boundary discipline:** Specialized systems must not import each other's internals; all cross-system contracts flow through `packages/discovery_contracts` and `packages/network_orchestration`.

- `causal` (`packages/causal`): Causal modeling and attribution utilities for Discovery & Foundry verification.
- `command_orchestration` (`packages/command_orchestration`): Unified command registry, job state machine, and orchestration router for dashboard, CLI, MCP, and local agents.
- `platform_architecture` (`packages/platform_architecture`): Core platform module topology, organization/user ownership, and modular-monolith architecture metadata.
- `production_certification` (`packages/production_certification`): Production readiness, security posture, and deployment certification scoring and evidence checks.
