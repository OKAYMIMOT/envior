# ENVIOR v2 Hub — Exact PR Specifications (PR 1 – PR 6)

---

## PR 1 — Tightened 8-Section Hub Sidebar & Unified Operations/Diagnostics Shell
- **Files:**
  - `apps/dashboard/src/App.tsx`
  - `apps/dashboard/src/components/OperationsHubView.tsx` *(new unified tabbed container)*
  - `apps/dashboard/src/components/KnowledgeHubView.tsx` *(new unified tabbed container)*
  - `apps/dashboard/src/components/DiagnosticsDrawerView.tsx` *(new tabbed container for governance/audit labs)*
- **Specification:**
  - Replace 35 top-level sidebar items with **8 focused hub items** across 3 groups:
    1. **Workspace:** `Home Portfolio`, `Projects & Studio`, `Project Inbox`, `Product Viewer`
    2. **AI Factory:** `Self-Build Loop`, `Knowledge Library` (tabs: Capabilities, Software Galaxy, Assembly Floor, Model Observatory)
    3. **Operations:** `PoC Lab & Verification` (tabs: Environments, Live Previews, Simulations, Verification Center, Reports, Agent Observatory, AGY Terminal), `Settings & Local AI` (tabs: Auth & RBAC, Local AI Bridge & Ollama, Governance & Audits)
  - Preserve hash routing (`#/overview`, `#/projects`, `#/project-inbox`, `#/product-viewer`, `#/self-build`, `#/intelligence-library`, `#/environments`, `#/settings`) and redirect legacy hashes cleanly so zero links break.
  - Keep the prominent top-right green **Run Autonomous Build** button visible on every page.
- **Acceptance Criteria:**
  - Exactly 8 top-level sidebar items visible; every secondary feature accessible via clean sub-tabs.
  - `tsc && vite build` passes with 0 errors; `test_ui_button_and_link_integrity.py` passes.

---

## PR 2 — Zero-Error Product Viewer & Control-Plane Same-Origin Preview Server
- **Files:**
  - `apps/control-plane/app/preview_proxy_routes.py` *(new)*
  - `apps/control-plane/app/main.py` *(mount router + allow `frame-ancestors 'self'` on `/api/v1/preview/*`)*
  - `apps/dashboard/src/components/ProductViewerView.tsx`
  - `tests/test_product_viewer_preview.py` *(new)*
- **Specification:**
  - Backend exposes:
    - `GET /api/v1/preview/workspaces` — discovers all runnable ENVIOR workspaces (`workspaces/<slug>/app/main.py` or `index.html`) + live registered projects.
    - `GET /api/v1/preview/{slug}` and `/api/v1/preview/{slug}/{subpath:path}` — serves workspace UI & API endpoints in-process (via Starlette/FastAPI ASGI dispatch or static index) over **same-origin HTTPS** with `Content-Security-Policy: frame-ancestors 'self'` and NO `X-Frame-Options: DENY`.
    - `GET /api/v1/preview/{slug}/probe?path=/health` — runs server-side health & `/api/v1/capabilities/wired` probes without CORS errors.
  - Frontend (`ProductViewerView.tsx`):
    - Removes broken hardcoded `localhost:8088`, `PulseFocus`, and `FieldNotes` stubs.
    - Defaults to the first live working workspace/project (`incident-pulse-ops` or `harborlight` or active project) served via same-origin `/api/v1/preview/{slug}`.
    - If a project is an external local repo not yet running locally, shows a clean actionable card with **Start Local Preview (via Local AI Bridge)**, **Configure Live URL**, and **Open Built-in Workspace Inspector** — never a broken red `Failed to fetch` box.
- **Acceptance Criteria:**
  - `GET /api/v1/preview/workspaces` returns `200 OK` including `incident-pulse-ops`.
  - `GET /api/v1/preview/incident-pulse-ops/` returns `200 OK` HTML with `frame-ancestors 'self'` and without `X-Frame-Options: DENY`.
  - `GET /api/v1/preview/incident-pulse-ops/probe?path=/health` and `?path=/api/v1/capabilities/wired` both return `200 OK`.

---

## PR 3 — Real Local AI Bridge (`scripts/envior_local_bridge.py`) — The $0 Local AI Free Hack
- **Files:**
  - `scripts/envior_local_bridge.py` *(new)*
  - `tests/test_local_ai_bridge.py` *(new)*
- **Specification:**
  - Lightweight FastAPI server on `127.0.0.1:8787` with CORS allowing `https://enviorlab.app`, `http://localhost:5173`, and `http://127.0.0.1:8000`, protected by `Authorization: Bearer <ENVIOR_API_TOKEN>`.
  - Connects directly to local Ollama (`http://127.0.0.1:11434`):
    - `qwen3:8b` → Deep thinking, architecture refinement, and roadmap/PR planning.
    - `qwen2.5-coder:14b` → Generating exact file edits, new modules, and pytest unit tests.
    - `qwen2.5:3b` → Fast classification, commit message drafting, and Knowledge Library lesson extraction.
  - Endpoints:
    - `GET /health` — reports Ollama reachability, installed models, registered local repos (`envior`, `harborlight`, `filmbrain`, `movingon`), and git status.
    - `GET /repos` — lists all local project repos and their current git branch/status.
    - `POST /ai/think-and-edit` — creates isolated branch `envior/auto-<slug>-<stamp>`, invokes Ollama (`qwen3:8b` → `qwen2.5-coder:14b`) to plan & apply structured file edits to allowed workspace files, runs real `ruff check` + `pytest`, auto-heals on failure (up to 2 retries), and returns `{run_id, branch, plan, changed_files, git_diff, test_output, tests_passed, ready_to_push}`.
    - `POST /git/approve-push` — commits, merges to `main` (or pushes feature branch), pushes to `origin`, and returns commit SHA + push output.
    - `POST /git/reject-revert` — discards changes, checks out `main`, deletes the temporary branch, and confirms clean working tree.
    - `POST /projects/scaffold` — creates a complete, runnable Harborlight-grade FastAPI + SQLite + UI + `DESIGN.md` + `tests/` git repository under `C:\Users\miles\ENVIOR\workspaces\<slug>\` and runs its tests immediately.
    - `POST /preview/start` — starts a local uvicorn/vite preview for any local repo on an assigned port.
- **Acceptance Criteria:**
  - `pytest tests/test_local_ai_bridge.py` verifies repo listing, Harborlight-grade scaffolding + generated pytest pass, branch/diff creation, approve/commit, and reject/revert cleanup on real temporary git repos.

---

## PR 4 — Upgrade Self-Build Loop UI (Think → Edit → Diff → Approve/Reject/Push → Knowledge Library)
- **Files:**
  - `apps/control-plane/app/project_inbox_routes.py`
  - `apps/dashboard/src/components/SelfBuildObservatoryView.tsx`
  - `tests/test_project_inbox_routes.py`
- **Specification:**
  - `SelfBuildObservatoryView` automatically detects if the Local AI Bridge (`http://127.0.0.1:8787`) is online:
    - **When Local AI Bridge is online:** Runs the full **$0 Local AI** Think (`qwen3:8b`) → Fresh Roadmap & PR → Real File Edit (`qwen2.5-coder:14b`) → Real `ruff` + `pytest` Verification → displays syntax-highlighted `git diff` + **Approve & Push** / **Reject & Revert** buttons (or **Hands-Free Auto-Push** toggle!) → publishes `+1 L3 Capability` into Knowledge Library!
    - **When running cloud-only (Bridge offline):** Runs the Control-Plane Self-Heal & Fresh PR/Roadmap + Knowledge Library cycle cleanly and offers a 1-line copyable command to enable Local AI mode.
  - Control-plane adds `POST /api/v1/inbox/runs/{run_id}/decision` (`approve` | `reject`) so every run's decision, rationale, and diff summary are persisted in `runner_status.json` and `AuditEvent`!
- **Acceptance Criteria:**
  - Both Approve & Push and Reject & Revert workflows work cleanly end-to-end with raw state verification.
  - Every approved run adds `+1` verified L3 capability to `GET /api/v1/capabilities`.

---

## PR 5 — Main Hub New Project Wizard (Harborlight-Grade) & Prompt-to-Edit Studio
- **Files:**
  - `apps/dashboard/src/components/ProjectStudioView.tsx` *(new)*
  - `apps/dashboard/src/App.tsx` *(wire into Projects & Studio)*
  - `apps/control-plane/app/main.py` *(project scaffold endpoint for cloud-side workspace creation)*
- **Specification:**
  - **New Project Wizard**: Name + Prompt + Template → creates the ENVIOR project record AND scaffolds a runnable Harborlight-grade workspace (with FastAPI backend, SQLite store, clean dark UI, `DESIGN.md`, and passing pytest suite) immediately viewable in **Product Viewer**!
  - **Prompt-to-Edit Studio**: Pick any project (`Envior`, `Harborlight`, `FilmBrain`, `MovingOn`, or newly created apps), enter a natural-language edit prompt, watch local Ollama (`qwen3:8b` + `qwen2.5-coder:14b`) think → edit → run tests → inspect full `git diff` → click **Approve & Push** or **Reject & Revert**.
- **Acceptance Criteria:**
  - Creating a new project via the wizard creates both the DB project AND a live runnable workspace viewable immediately in `/api/v1/preview/{slug}`.

---

## PR 6 — Independent Verification, Full Test Suite, Live Deploy & Post-Deploy Audit
- **Files:**
  - `AGENTS.md` *(permanent project memory of ENVIOR v2 Hub standards)*
  - `DESIGN.md` *(updated for tightened 8-section hub)*
- **Specification:**
  - Launch an independent verifier subagent (separate from author) to verify every button across all 8 hub sections, Product Viewer same-origin preview, Local AI Bridge, Self-Build Approve/Reject/Push + Knowledge Library growth, and Project Wizard.
  - Run `ruff check`, `tsc && vite build`, and `pytest` (reporting exact raw pass/fail totals).
  - Start the Local AI Bridge (`scripts/envior_local_bridge.py`) locally so `https://enviorlab.app` has live `$0` Ollama power right away.
  - Commit, push to `origin/main`, wait for `cd-ecr.yml`, and verify the live deployed JS bundle and endpoints directly on `https://enviorlab.app`.
