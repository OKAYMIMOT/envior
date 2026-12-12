# Envior End-to-End Benchmark Report — PulseDesk (Run #01)

- **Date:** 2026-12-12
- **Control Plane:** `https://enviorlab.app` (IP-restricted to owner)
- **Project:** `PulseDesk` (`37755dcc-c18d-40ec-a5d7-38b9d5866d16`)
- **Workspace Output:** `workspaces/pulsedesk`
- **Paid LLM Token Spend:** **$0.00** (100% deterministic reuse-first planning & assembly)

---

## 1. Catalog Snapshot at Run Time
- **Registered Repositories:** 26 records (21 unique analyzed repos, including `pydantic-ai` completed via `analyze-async`)
- **Extracted Capabilities:** 28 total (17 verified at `L3`)
- **Target Stack:** `backend: python`, `frontend: typescript`, `infra: aws-ecs`

---

## 2. Verification Gates Summary

| Gate | Stage | Status | Latency | Details |
|---|---|---|---|---|
| **Gate 1** | Project Registration (`POST /api/v1/projects`) | **PASS** | 140.0 ms | Registered `pulsedesk` (`201 Created`) |
| **Gate 2** | Composition Manifest (`POST /api/v1/compositions/plan`) | **PASS** | 169.4 ms | Selected **18 / 28** capabilities (**16 `reuse_unchanged`**, **2 `fork`** from newly analyzed `pydantic-ai`) |
| **Gate 3** | Isolated Workspace Assembly (`assemble_workspace`) | **PASS** | 47.8 ms | Generated 27 files: `app/main.py`, `Dockerfile`, `sbom.cdx.json`, `PROVENANCE.md`, `composition.manifest.json`, `tests/test_api.py`, and 18 capability modules |
| **Gate 4** | App Boot & Smoke Tests (`pytest`) | **PASS** | 560.0 ms | `1 passed` with `PYTHONPATH=.` |

**Total End-to-End Pipeline Time (Plan → Assemble → Test):** **< 1 second** (917 ms total) at **$0.00** LLM cost.

---

## 3. Capabilities Selected (18)
- **Reuse Unchanged (`L3` Verified — 16):**
  - `instructor-container-blueprint`, `instructor-data-models`, `instructor-api-subsystem`
  - `resend-python-container-blueprint`
  - `openai-swarm-data-models`
  - `qdrant-client-data-models`
  - `unleash-client-python-container-blueprint`
  - `stripe-python-api-subsystem`
  - `fastapi-users-data-models`, `fastapi-users-api-subsystem`
  - `movingon-container-blueprint`, `movingon-data-models`, `movingon-api-subsystem`
  - `harborlight-container-blueprint`, `harborlight-data-models`, `harborlight-api-subsystem`
- **Fork (`L2` — 2, newly analyzed via `analyze-async`):**
  - `pydantic-ai-data-models`, `pydantic-ai-api-subsystem`

---

## 4. Friction & Findings for Next Self-Evolution Cycle
1. **Pytest `PYTHONPATH` friction:** Running `pytest` directly in `workspaces/pulsedesk` raised `ModuleNotFoundError: No module named 'app'` until `PYTHONPATH=.` was set.
   - *Next upgrade:* Have `assemble_workspace` generate a `pyproject.toml` with `[tool.pytest.ini_options] pythonpath = ["."]` so `pytest` works out of the box.
2. **Capability modules are currently scaffold stubs:** `capabilities/*/__init__.py` records provenance & contracts, while `app/main.py` scaffolds a generic `Record` CRUD app.
   - *Next upgrade:* Add deterministic **code-stitching recipes** (e.g., wiring real `fastapi-users` router, `stripe` webhook route, `qdrant` client, `instructor` extractor, and `React/Zustand` frontend) so assembled workspaces ship with live, wired feature implementations out of the box.
3. **Frontend generation:** `target_stack.frontend: "typescript"` was accepted by the planner, but `assemble_workspace` currently only scaffolds the Python FastAPI backend.
   - *Next upgrade:* Add a Vite + React + Zustand frontend scaffold generator when `frontend` is specified in `target_stack`.
4. **Domain entity extraction:** `entities` defaulted to `["Record"]` from the requirements text.
   - *Next upgrade:* Upgrade `parse_requirements` to extract domain entities (e.g., `Workspace`, `ResearchItem`, `Brief`, `Subscription`) automatically.
