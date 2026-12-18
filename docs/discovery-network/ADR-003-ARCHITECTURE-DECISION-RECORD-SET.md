# ADR-003 (PR 0.6): Architecture Decision Record Set

- **Status:** Accepted
- **Version:** 1.1.0
- **Date:** 2026-12-13
- **PR:** PR 0.6 — Architecture decision record set
- **Related ADRs:**
  - `docs/decisions/0001-aws-multi-account-and-ecs.md`
  - `docs/decisions/ADR-001-cli-api-first.md`
  - `docs/discovery-network/ADR-001-DISCOVERY-NETWORK-ARCHITECTURE.md`
  - `docs/discovery-network/ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md`

---

## 1. Modular-Monolith Strategy

- **Decision (ADR-003.1):** Operate the Discovery Network and ENVIOR Control Plane as a **modular monolith** in a single repository, enforcing strict package boundaries while exposing independent ASGI entrypoints where separate deployment is needed (`apps/control-plane/app/main.py`, `packages/dscvrysrch/app.py`).
- **Rationale:** Enables atomic cross-package contract evolution, unified CI/`pytest` verification, and low-latency in-process composition while preserving clean extraction seams for future service splits.
- **Consequences:** Cross-domain calls must use explicit contracts (`packages/discovery_contracts`) rather than reaching into internal modules; specialized systems must not import one another directly.
- **Implementation Links:**
  - `apps/control-plane/app/main.py`
  - `packages/dscvrysrch/app.py`
  - `apps/dashboard/`
  - `workers/`

---

## 2. Domain Boundaries & Data Ownership

Each domain package owns its state and exposes only explicit, versioned contracts. No domain may silently mutate another domain's storage.

| Domain / Package | Data Ownership | Allowed Dependencies | Implementation |
|---|---|---|---|
| **ENVIOR Control Plane & Workers** | Projects, capabilities, jobs, foundry runs, artifacts, engineering memory | `packages/common_models`, `packages/manifest_schema`, `packages/cloud_adapters` | `apps/control-plane/`, `workers/` |
| **ENVIOR Shared Core & Adapters** | Common schemas, manifest validation, cloud adapters, thin CLI & MCP clients | Standard library, Pydantic, ENVIOR `/api/v1/*` | `packages/common_models/`, `packages/manifest_schema/`, `packages/cloud_adapters/`, `packages/envior_cli/`, `packages/envior_mcp/` |
| **Discovery Contracts** | Canonical research schemas, API/event contracts, governance & benchmark models | Standard library, Pydantic | `packages/discovery_contracts/` |
| **Discovery Core (`dscvrysrch`)** | Sources, evidence ledger, knowledge graph, registries, investigation routes | `packages/discovery_contracts`, `packages/common_models` | `packages/dscvrysrch/` |
| **Discovery Memory** | Verified findings, negative knowledge, engineering learning records | `packages/discovery_contracts` | `packages/discovery_memory/` |
| **ENVIOR Integration Bridge** | Narrow versioned adapter between Discovery Network and ENVIOR `/api/v1/*` | `packages/discovery_contracts` | `packages/envior_integration/` |
| **Specialized Systems** (`frontier`, `evidence`, `failure_lab`, `pattern`, `aftermath`, `humanity_atlas`, `ghost`) | Domain-specific signals, claims, failure tests, patterns, simulations, atlas maps, workflow models | `packages/discovery_contracts`, `packages/dscvrysrch` | `packages/frontier/`, `packages/evidence/`, `packages/failure_lab/`, `packages/pattern/`, `packages/aftermath/`, `packages/humanity_atlas/`, `packages/ghost/` |
| **Network & Agent Orchestration** | Workflow state, task routing, agent task assignment, centralized approval queue, capability registry | `packages/discovery_contracts`, `packages/dscvrysrch` | `packages/network_orchestration/`, `packages/agent_orchestration/` |
| **Thin UI Surfaces** | Read/view models for Discovery Observatory and ENVIOR Foundry UIs | `packages/discovery_contracts`, `packages/common_models` | `packages/discovery_ui/`, `packages/foundry_ui/`, `apps/dashboard/` |
| **Evaluation & Benchmarks** | Reproducible discovery, engineering, collaboration, and pilot benchmark suites | `packages/discovery_contracts`, `packages/network_orchestration`, `packages/envior_integration` | `packages/benchmarks/` |
| **Platform Architecture & Production Certification** | Platform module ownership, multi-tenant org/user topology, and production deployment/security certification gates | `packages/common_models`, `apps/control-plane` | `packages/platform_architecture/`, `packages/production_certification/` |

---

## 3. Contracts

- **Decision (ADR-003.3):** All cross-system data structures, API/event payloads, and governance rules are versioned in `packages/discovery_contracts/` (`models.py`, `api_contracts.py`, `governance.py`, `benchmarks.py`, `schemas/`).
- **Rules:**
  - Additive-only schema evolution within a major version; unknown schema versions must fail safely.
  - Discovery must request engineering work through `packages/envior_integration/` and ENVIOR `/api/v1/*` rather than duplicating ENVIOR's build, test, or repository intelligence pipelines.
  - **Reuse-First Capability Policy:** Reuse L3-verified ENVIOR capabilities first instead of rebuilding:
    - `instructor-container-blueprint`
    - `instructor-data-models`
    - `instructor-api-subsystem`
    - `resend-python-container-blueprint`
    - `openai-swarm-data-models`
    - `qdrant-client-data-models`
    - `unleash-client-python-container-blueprint`
    - `stripe-python-api-subsystem`
- **Implementation Links:**
  - `packages/discovery_contracts/models.py`
  - `packages/discovery_contracts/api_contracts.py`
  - `packages/discovery_contracts/governance.py`
  - `packages/discovery_contracts/benchmarks.py`
  - `packages/envior_integration/`
  - `packages/command_orchestration/`

---

## 4. Model-Provider Strategy

- **Decision (ADR-003.4):** Route work through a 4-tier model gateway (`indexed_retrieval`, `deterministic_analysis`, `local_intelligence`, `advanced_reasoning`) with strict backend allowlisting, secret redaction, and budget enforcement:
  - **Planning / Architecture:** `gemini-neon-low` (`ALLOWED_PLANNING_MODEL`) ONLY.
  - **Task Execution / Coding / Repair:** `gemini-hydrogen-low` (`ALLOWED_TASK_MODEL`) ONLY.
  - **Local Intelligence:** Local Ollama models ONLY (`local-ollama`).
  - No other remote models are permitted; unapproved remote models raise `ValueError` in `validate_remote_model`.
  - Secrets are redacted via `redact_secrets` before prompts or logs leave the boundary.
- **Implementation Links:**
  - `workers/intelligence/model_routing.py` (`select_allowed_model`, `validate_remote_model`, `redact_secrets`, `TieredModelRouter`)

---

## 5. Approval Boundaries

- **Decision (ADR-003.5):** Consequential actions require explicit human approval enforced in backend code—never by prompts alone.
- **Enforced Categories (`ActionCategory`):**
  - `restricted_data` — access to or export of restricted/sensitive data
  - `external_contact` — external communications or publications
  - `spending` — billable cloud resources or financial spend
  - `deployment` — production/staging deployments or destructive operations
  - `consequential_action` — other high-impact state transitions
- **Enforcement Controls:**
  - Centralized `ApprovalToken` HMAC-signed and bound to the exact action payload digest.
  - Agent/prompt self-approval and payload tampering raise `ApprovalBypassError`.
  - Data classification and connector permissions (`DataClassification`, `ConnectorPermissionPolicy`) block model inference on `personal_sensitive` or `licensed_restricted` data in code.
- **Implementation Links:**
  - `packages/network_orchestration/approval_queue.py`
  - `packages/discovery_contracts/governance.py`

---

## 6. Rejected Alternatives & Reasons

| Alternative | Reason Rejected |
|---|---|
| **Immediate Microservices Split** | Premature operational overhead, distributed transaction complexity, and slower contract iteration before domain boundaries stabilize. |
| **Shared Mutable Database Across Systems** | Violates domain ownership, creates hidden coupling, and makes independent extraction or schema evolution unsafe. |
| **Unrestricted Remote Model Selection** | Increases cost, latency variance, and security/compliance risk; violates ENVIOR model policy (`ALLOWED_REMOTE_MODELS`). |
| **Prompt-Only Safety & Approval Gates** | Prompts can be bypassed by untrusted content; enforcement must live in backend code (`approval_queue.py`, `governance.py`). |
| **Rebuilding Existing L3 Capabilities** | Duplicates verified work and wastes tokens/time; existing L3-verified ENVIOR capabilities must be reused first. |
| **Duplicating ENVIOR Pipelines in Discovery** | Splits engineering memory and verification authority; Discovery must call ENVIOR via versioned contracts (`packages/envior_integration`). |

---

## 7. Architecture Decision Record Index

| ADR ID | Scope | Status | Path |
|---|---|---|---|
| `0001` | AWS Multi-Account & ECS Isolation | Accepted | `docs/decisions/0001-aws-multi-account-and-ecs.md` |
| `ADR-001 (ENVIOR)` | CLI + API-First Control Plane | Accepted | `docs/decisions/ADR-001-cli-api-first.md` |
| `ADR-001 (Discovery)` | Discovery Network Target Architecture | Accepted | `docs/discovery-network/ADR-001-DISCOVERY-NETWORK-ARCHITECTURE.md` |
| `ADR-002 (PR 0.3)` | Architecture & Contract Reconciliation | Accepted | `docs/discovery-network/ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md` |
| `ADR-003 (PR 0.6)` | Architecture Decision Record Set | Accepted | `docs/discovery-network/ADR-003-ARCHITECTURE-DECISION-RECORD-SET.md` |

| `causal` | `packages/causal` | Causal modeling and attribution utilities |
