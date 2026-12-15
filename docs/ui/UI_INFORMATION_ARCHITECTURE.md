# ENVIOR Information Architecture & Route Map (`UI-02`)

**PR Code:** `UI-02`  
**Authoritative Spec:** `project-inbox/roadmap/# ENVIOR UIUX MASTER SPECIFICATION.md` (§3, §18, §20)  
**Companion Roadmap:** `project-inbox/prs/# ENVIOR UIUX IMPLEMENTATION PR ROA.md`  
**Control Plane API:** `/api/v1/ux/information-architecture/route-map`

---

## 1. Mission & Non-Breaking Consolidation Strategy

`UI-02` maps every existing ENVIOR UI surface — all **17 hash-routed dashboard views** in `apps/dashboard/src/App.tsx` and all **6 server-rendered `/ui` routes** in `apps/control-plane/app/*_routes.py` — into the target 5-destination Information Architecture without deleting or breaking working routes.

- **Reused L3-Verified Capabilities (zero rebuild):**
  - `instructor-container-blueprint`, `instructor-data-models`, `instructor-api-subsystem`
  - `resend-python-container-blueprint`, `openai-swarm-data-models`, `qdrant-client-data-models`
  - `unleash-client-python-container-blueprint`, `stripe-python-api-subsystem`
- **Reused ENVIOR Modules:** Extends `packages/common_models/ux_information_architecture.py`, `packages/foundry_ui/ux_information_architecture.py`, and `apps/control-plane/app/ux_ia_routes.py` (P6-01) additively.

---

## 2. Target Top-Level Destinations (5 Primary + 1 Utility)

| Destination | Role | Core Subviews |
|---|---|---|
| **Home** (`home`) | Portfolio and work overview | Overview, Recent projects, Active runs & blockers, Suggested next actions, System notices |
| **Build** (`build`) | Project creation and project workspaces | Project Brief Studio, Project Workspace (Overview, Requirements, Blueprint, Workshop, Preview, Verification, History) |
| **Intelligence** (`intelligence`) | Connected software knowledge environment | Repository Explorer (Software Galaxy & DNA), Capability Explorer, Engineering Memory, Discovery Workbench |
| **Observatory** (`observatory`) | Real-time execution and agent operations | Live activity, Agent/task execution, Workflow runs, Model/tool routing, Resource & cost usage, Intervention queue, Traces & logs |
| **Evolution** (`evolution`) | Controlled self-improvement control plane | Engineering Control Plane, System health, Evaluations & accessibility benchmarks, Change proposals, Release & rollback history |
| **Utility** (`utility`) | Non-competing rail (never competes with primary nav) | Workspace settings, API credentials, Account, Help, RBAC administration |

---

## 3. Complete Route & Migration Map (23 Routes)

### 3.1 Dashboard SPA Hash Routes (17 Views in `apps/dashboard/src/App.tsx`)

| Legacy Route | Current Label | Target Destination | Canonical Route | Canonical Screen | Disposition | Deep-Link Pattern |
|---|---|---|---|---|---|---|
| `#/overview` | 01 Overview | `home` | `#/overview` | `overview` | `adapt` | `#/overview?project={project_id}` |
| `#/projects` | 02 Projects | `build` | `#/projects` | `projects` | `adapt` | `#/projects?project={project_id}` |
| `#/environments` | 03 Environments | `build` | `#/previews` | `previews` | `consolidate` | `#/previews?project={project_id}&tab=environments` |
| `#/tests` | 04 Test Runs | `build` | `#/tests` | `tests` | `adapt` | `#/tests?project={project_id}&run={run_id}` |
| `#/simulations` | 05 Simulations | `build` | `#/tests` | `tests` | `consolidate` | `#/tests?project={project_id}&gate=fault-injection` |
| `#/security` | 06 Security | `build` | `#/tests` | `tests` | `consolidate` | `#/tests?project={project_id}&gate=security` |
| `#/observability` | 07 Observability | `observatory` | `#/agent-observatory` | `agent-observatory` | `consolidate` | `#/agent-observatory?project={project_id}&tab=logs` |
| `#/reports` | 08 Reports & Evidence | `build` | `#/reports` | `reports` | `keep` | `#/reports?project={project_id}&dossier={dossier_id}` |
| `#/settings` | 09 Settings & Team | `utility` | `#/settings` | `settings` | `keep` | `#/settings?section={tab}` |
| `#/previews` | 10 Previews | `build` | `#/previews` | `previews` | `adapt` | `#/previews?project={project_id}&env={env_id}` |
| `#/product-viewer` | 11 Product Viewer | `build` | `#/previews` | `previews` | `consolidate` | `#/previews?project={project_id}&mode=embed` |
| `#/project-inbox` | 12 Project Inbox | `home` | `#/overview` | `overview` | `consolidate` | `#/overview?panel=inbox` |
| `#/software-galaxy` | 13 Software Galaxy | `intelligence` | `#/software-galaxy` | `software-galaxy` | `keep` | `#/software-galaxy?node={node_id}` |
| `#/intelligence-library` | 14 Intelligence Library | `intelligence` | `#/intelligence-library` | `intelligence-library` | `keep` | `#/intelligence-library?capability={capability_id}` |
| `#/assembly-floor` | 15 Assembly Floor | `build` | `#/assembly-floor` | `assembly-floor` | `adapt` | `#/assembly-floor?project={project_id}&node={component_id}` |
| `#/evolution-timeline` | 16 Evolution Timeline | `evolution` | `#/evolution-timeline` | `evolution-timeline` | `adapt` | `#/evolution-timeline?proposal={proposal_id}` |
| `#/agent-observatory` | 17 Agent Observatory | `observatory` | `#/agent-observatory` | `agent-observatory` | `keep` | `#/agent-observatory?run={run_id}&assignment={assignment_id}` |

### 3.2 Control Plane Server-Rendered `/ui` Routes (6 Routes)

| Legacy Route | Current Label | Target Destination | Canonical Screen | Disposition | Backend API |
|---|---|---|---|---|---|
| `/ui/foundry-home` | Foundry Home Command Center | `home` | `overview` | `keep` | `/api/v1/foundry-home` |
| `/ui/agent-observatory` | Agent Observatory & Workflow Timeline | `observatory` | `agent-observatory` | `keep` | `/api/v1/agent-observatory` |
| `/ui/verification-center` | Verification Center | `build` | `tests` | `keep` | `/api/v1/verification-center` |
| `/ui/cost-telemetry` | Cost & Performance Telemetry | `observatory` | `agent-observatory` | `keep` | `/api/v1/cost-telemetry/dashboard` |
| `/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/ui` | Architecture Sandbox & Assembly Floor | `build` | `assembly-floor` | `keep` | `/api/v1/ux/architecture-sandbox` |
| `/api/v1/ux/accessibility-benchmark/ui` | UX Accessibility & Usability Benchmark | `evolution` | `evolution-timeline` | `keep` | `/api/v1/ux/accessibility-benchmark` |

---

## 4. Navigation Behavior & API Contracts

- **Project Context Preservation:** All workspace and cross-cutting routes preserve `activeProjectId` when moving between Build tabs and Intelligence/Observatory views (`preserves_project_context: true`).
- **Breadcrumbs & Deep Links:** Every route defines deterministic `breadcrumbs` and a parameterized `deep_link_pattern`.
- **Control Plane Endpoints:**
  - `GET /api/v1/ux/information-architecture/route-map` — Full UI-02 route map + automated `RouteMapAudit`.
  - `GET /api/v1/ux/information-architecture/route-map/routes?destination=&surface_type=` — Filterable route list.
  - `GET /api/v1/ux/information-architecture/route-map/resolve?legacy_route=` — Resolve any legacy hash or `/ui` path to its canonical destination and migration metadata.

## 5. Rollback Plan

All UI-02 changes are strictly additive: zero legacy routes are removed or redirected destructively, and all P6-01 endpoints and existing dashboard sections remain intact. Reverting the `UI-02` commit cleanly restores prior state with zero schema or runtime impact.
