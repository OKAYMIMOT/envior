# PR 1 — ENVIOR UI/UX Audit and Design Foundation (`Obsidian Command`)

- **Date:** 2026-12-12
- **Repository:** `https://github.com/OKAYMIMOT/envior`
- **Visual Identity:** **ENVIOR — The Interactive Software Foundry** (`Obsidian Command`)
- **Scope:** Audit existing frontend/backend, map capabilities to the 9 target workspaces, document missing backend endpoints, and establish the Obsidian Command design system tokens.

---

## 1. Existing Repository Inventory

### Backend (`apps/control-plane/app/`)
- `main.py` — Core Projects, Environments, Templates, Test Runs, Simulations, Reports, Audit Events, Health, Docs
- `intelligence_routes.py` — `/api/v1/repositories` (register, list, `analyze`, `analyze-async`, `extract-capabilities`), `/api/v1/software-dna/{repo_id}`
- `capability_routes.py` — `/api/v1/capabilities` (register, list, `verify`, `quarantine`, `supersede`, `compatibility/evaluate`)
- `foundry_routes.py` — `/api/v1/compositions/plan`, `/api/v1/compositions/assemble`, `/api/v1/compositions/evolution/plan`
- `lab_routes.py`, `builder_routes.py`, `jobs_routes.py`, `memory_routes.py`, `fde_routes.py` — Ephemeral previews, async jobs, engineering memory, FDE sandboxes

### Frontend (`apps/dashboard/src/`)
- `App.tsx`, `index.css`, `api/client.ts`
- `BentoOverview.tsx`, `TopologyView.tsx`, `SecondaryViews.tsx`, `PreviewsView.tsx`, `ProductViewerView.tsx`, `ProjectInboxView.tsx`, `AssistantDrawer.tsx`

---

## 2. Backend-to-Workspace Capability Mapping

| Target Workspace | Existing Backend Support | Status | Missing / Scoped Backend Work |
|---|---|---|---|
| **A. Foundry Home** | `/api/v1/projects`, `/api/v1/repositories`, `/api/v1/capabilities`, `/api/v1/telemetry/dashboard` | **Ready** | None |
| **B. Software Galaxy** | `/api/v1/repositories`, `/api/v1/capabilities`, `/api/v1/software-dna/{repo_id}` | **Ready** | Optional: `/api/v1/intelligence/graph` projection for pre-computed edges |
| **C. Software DNA Explorer** | `/api/v1/software-dna/{repo_id}` | **Ready** | Repo-to-repo comparison can be computed client-side or via `/api/v1/software-dna/compare` |
| **D. Assembly Floor** | `/api/v1/compositions/plan`, `/api/v1/capabilities/compatibility/evaluate`, `/api/v1/compositions/assemble` | **Ready** | None |
| **E. Agent Observatory** | `/api/v1/telemetry/dashboard` (`agent_runs`), `project-inbox/runner_status.json` (local bridge) | **Partial** | Control-plane `/api/v1/agents/runs` live stream (currently local-only via runner) |
| **F. Experiment Lab** | `/api/v1/test-runs`, `/api/v1/simulations`, `/api/v1/security/findings` | **Ready** | None |
| **G. Project Workbench** | `/api/v1/projects`, `/api/v1/environments`, `/api/v1/reports` | **Ready** | None |
| **H. Project Evolution Timeline** | `/api/v1/audit-events`, `/api/v1/compositions/evolution/plan` | **Partial** | Dedicated `/api/v1/projects/{id}/timeline` aggregator |
| **I. Intelligence Library** | `/api/v1/capabilities` | **Ready** | None |

---

## 3. Obsidian Command Design System Tokens
- **Primary Canvas:** `#0b0c0e` (Obsidian)
- **Panel / Surface:** `#14161a` (Graphite)
- **Elevated Inspector:** `#1c1f24` (Slate)
- **Hairline Borders:** `#262a32` (Subtle), `#363c48` (Strong)
- **Typography:** `Inter` (UI) + `JetBrains Mono` / `Consolas` (telemetry, SHAs, contracts)
- **Controlled Accents:** Amber `#d97706` (Foundry active), Cyan `#06b6d4` (Intelligence/DNA), Emerald `#10b981` (Verified L3+), Rose `#f43f5e` (Blocked/Quarantined)
