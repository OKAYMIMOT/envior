# ADR-003 (PR 0.6): Architecture Decision Record Set

- **Status:** Accepted
- **Version:** 1.0.0
- **Date:** 2026-12-13
- **PR:** PR 0.6 — Architecture decision record set
- **Related:**
  - `docs/discovery-network/ADR-001-DISCOVERY-NETWORK-ARCHITECTURE.md`
  - `docs/discovery-network/ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md`
  - `docs/decisions/ADR-001-cli-api-first.md`

---

## 1. Modular-Monolith Strategy
- **Decision:** Operate the Discovery Network and ENVIOR Control Plane as a **modular monolith** in a single repository, with strict package boundaries and independent ASGI entrypoints where needed (`packages/dscvrysrch/app.py`, `apps/control-plane/app/main.py`).
- **Rationale:** Enables atomic cross-package contract changes, shared CI/pytest verification, and zero-overhead in-process calls while preserving clean extraction seams for future service splits.
- **Implementation Links:**
  - `apps/control-plane/app/main.py`
  - `packages/dscvrysrch/app.py`

---

## 2. Domain Boundaries & Data Ownership
Each package owns its domain state and exposes only explicit contracts:

| Domain / Package | Data Ownership | Allowed Dependencies | Implementation |
|---|---|---|---|
| **ENVIOR Control Plane** | Projects, capabilities, jobs, runs, artifacts | `packages/common_models`, `packages/manifest_schema`, `packages/cloud_adapters` | `apps/control-plane/` |
| **Discovery Contracts** | Canonical schemas, API/event contracts, governance & benchmark models | Standard library, Pydantic | `packages/discovery_contracts/` |
| **Discovery Core (`dscvrysrch`)** | Sources, evidence ledger, knowledge graph, registries | `packages/discovery_contracts`, `packages/common_models` | `packages/dscvrysrch/` |
| **ENVIOR Integration** | Narrow bridge between Discovery Network and ENVIOR `/api/v1/*` | `packages/discovery_contracts` | `packages/envior_integration/` |
| **Specialized Systems** (`frontier`, `evidence`, `failure_lab`, `pattern`, `aftermath`, `humanity_atlas`, `ghost`) | System-specific models, evaluations, and benchmarks | `packages/discovery_contracts`, `packages/dscvrysrch` | `packages/<system>/` |
| **Network Orchestration** | Workflow state, task routing, approval queues, capability registry | `packages/discovery_contracts`, `packages/dscvrysrch` | `packages/network_orchestration/` |

---

## 3. Contracts
- **Decision:** All cross-system data structures, API payloads, and governance rules are versioned in `packages/discovery_contracts/` (`models.py`, `api_contracts.py`, `governance.py`, `benchmarks.py`, `schemas/`).
- **Rules:**
  - Additive-only schema evolution within a major version; unknown schema versions must fail safely.
  - Reuse L3-verified ENVIOR capabilities (`instructor-container-blueprint`, `instructor-data-models`, `instructor-api-subsystem`, `resend-python-container-blueprint`, `openai-swarm-data-models`, `qdrant-client-data-models`, `unleash-client-python-container-blueprint`, `stripe-python-api-subsystem`) rather than rebuilding.
- **Implementation Links:**
  - `packages/discovery_contracts/models.py`
  - `packages/discovery_contracts/api_contracts.py`

---

## 4. Model-Provider Strategy
- **Decision:** Enforce strict model routing and allowlisting in backend code:
  - **Planning / Architecture:** `gemini-neon-low` ONLY.
  - **Task Execution / Coding / Repair:** `gemini-hydrogen-low` ONLY.
  - **Local Intelligence:** Local Ollama models ONLY.
  - No other remote models are permitted.
- **Implementation Links:**
  - `workers/intelligence/model_routing.py` (`select_allowed_model`, `validate_remote_model`)

---

## 5. Approval Boundaries
- **Decision:** Consequential actions (destructive operations, billable cloud provisioning, external publications, credentialed integrations) require explicit human approval enforced in backend code, not prompts alone.
- **Implementation Links:**
  - `packages/network_orchestration/approval_queue.py`
  - `packages/discovery_contracts/governance.py`

---

## 6. Rejected Alternatives & Reasons

| Alternative | Reason Rejected |
|---|---|
| **Immediate Microservices Split** | Premature operational overhead, distributed transaction complexity, and slower contract iteration before domain boundaries stabilize. |
| **Shared Mutable Database Across Systems** | Violates domain ownership, creates hidden coupling, and makes independent extraction or schema evolution unsafe. |
| **Unrestricted Remote Model Selection** | Increases cost, latency variance, and security/compliance risk; violates ENVIOR model policy. |
| **Prompt-Only Safety & Approval Gates** | Prompts can be bypassed by untrusted content; enforcement must live in backend code (`approval_queue.py`, `governance.py`). |
| **Rebuilding Existing L3 Capabilities** | Duplicates verified work and wastes tokens/time; existing L3-verified ENVIOR capabilities must be reused first. |
