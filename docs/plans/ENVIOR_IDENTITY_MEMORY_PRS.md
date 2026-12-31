# ENVIOR Identity Memory & Self-Alignment — PR Specifications (PR-ID-01 – PR-ID-04)

---

## PR-ID-01 — Identity Constitution, `AGENTS.md` Reference & Canonical Loader
- **Files:**
  - `docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md`
  - `docs/plans/ENVIOR_IDENTITY_MEMORY_ROADMAP.md`
  - `docs/plans/ENVIOR_IDENTITY_MEMORY_PRS.md`
  - `AGENTS.md`
  - `packages/common_models/identity_memory.py` *(new)*
  - `apps/control-plane/Dockerfile`
- **Requirements:**
  - `packages/common_models/identity_memory.py` provides:
    - `IDENTITY_DOC_REL_PATH = "docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md"`
    - `IdentityConstitutionPayload` (frozen Pydantic model with `title`, `version`, `sha256`, `source_path`, `loaded_from_file`, `prompt_digest`, `full_markdown`, `memory_record`).
    - `load_envior_identity_context(repo_root: Path | None = None) -> IdentityConstitutionPayload` — reads the markdown constitution from disk when present and falls back cleanly to a canonical digest in minimal runtimes without raising.
    - `format_identity_prompt_block(repo_root: Path | None = None) -> str` — compact, deterministic prompt header summarizing ENVIOR's People, Process, and Technology rules for local Ollama & autonomous subagents.
  - `apps/control-plane/Dockerfile` copies `docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md` and `AGENTS.md` so live ECS Fargate containers serve the exact full constitution.
  - `AGENTS.md` links directly to `docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md` under Product Identity.

---

## PR-ID-02 — Live Identity Injection (Control Plane, Local AI Bridge & Autonomous Runner)
- **Files:**
  - `apps/control-plane/app/memory_routes.py`
  - `apps/control-plane/app/main.py`
  - `scripts/envior_local_bridge.py`
  - `scripts/envior_autonomous_runner.py`
- **Requirements:**
  - **Control Plane (`memory_routes.py` + `main.py`):**
    - `ensure_identity_memory_seeded(db: Session) -> dict[str, Any]` — idempotently inserts or refreshes ENVIOR's Identity Constitution record (`category="governance"`, `memory_type="project_identity_constitution"`, `scope="shared"`, `reviewed=True`, `confidence=1.0`, `evidence_refs=[...]`, `outcome_links=[...]`) without creating duplicates across restarts.
    - `GET /api/v1/engineering-memory/identity` — returns the active Identity Constitution metadata, SHA-256 digest, prompt block, and persisted DB memory record ID.
    - `POST /api/v1/engineering-memory/seed-identity` — authenticated (`PROJECT_CREATE` permission) explicit idempotent seed/refresh trigger returning `{seeded, created, record, identity}`.
    - Control-plane `_lifespan` calls `ensure_identity_memory_seeded` safely on startup so both local SQLite and live RDS PostgreSQL carry ENVIOR's Identity Constitution automatically.
  - **Local AI Bridge (`scripts/envior_local_bridge.py`):**
    - `GET /identity` exposes the active loaded Identity Constitution digest & SHA-256.
    - `GET /health` includes `identity_loaded: bool` and `identity_sha256: str`.
    - `think_and_edit` injects `format_identity_prompt_block(REPO_ROOT)` into both `plan_prompt` (`qwen3:8b`) and `code_prompt` (`qwen2.5-coder:14b`).
  - **Autonomous Runner (`scripts/envior_autonomous_runner.py`):**
    - Injects compact `format_identity_prompt_block(ROOT)` into PR Builder and Bug-Fixer subagent prompts so every autonomous build honors People, Process, and Technology rules.

---

## PR-ID-03 — Local AI Bridge SQLite Durability, Clean Git Hygiene & Cross-Language DNA
- **Files:**
  - `scripts/envior_local_bridge.py`
  - `workers/intelligence/dna_analyzer.py`
  - `tests/test_identity_memory_integration.py` *(new)*
  - `tests/test_local_ai_bridge.py`
- **Requirements:**
  - **SQLite Run Store (`scripts/envior_local_bridge.py`):**
    - Replace in-memory-only `RUNS` dictionary with SQLite WAL persistence (`BridgeRunStore`, path via `ENVIOR_BRIDGE_DB_PATH` defaulting to `data/local_bridge_runs.db`).
    - Add `GET /runs` and `GET /runs/{run_id}` for inspecting persisted runs across restarts.
  - **Clean Git Hygiene (`scripts/envior_local_bridge.py`):**
    - `think_and_edit` snapshots pre-existing untracked/modified files so `reject_and_revert` NEVER runs destructive `git reset --hard` over unrelated user changes—instead it restores/removes ONLY `run["changed_files"]` safely before switching back to `base_branch` and deleting the temp branch.
    - `approve_and_push` commits strictly `--only -- <changed_files>` so unrelated staged or dirty files are never swept into an autonomous commit.
  - **Cross-Language Software DNA (`workers/intelligence/dna_analyzer.py`):**
    - Detect Electron IPC handlers (`ipcMain.handle('channel', ...)` and `ipcMain.on('channel', ...)`) in JS/TS files as `method: "IPC"` routes with exact `file:line` evidence.
    - Detect Playwright/Vitest test files (`*.spec.ts`, `*.spec.js`, `*.test.ts`, `*.test.tsx`, `*.test.js`, `playwright.config.*`, `vitest.config.*`) and surface `test_frameworks` in `quality` metadata cleanly without breaking existing Software DNA v2 consumers.

---

## PR-ID-04 — Verification, Independent Audit, Live Deploy & NotebookLM Sync
- **Files:**
  - `LOG.md`
  - All PR-ID-01–03 files committed cleanly to `main` (without sweeping unrelated working-tree changes)
- **Requirements:**
  - Run `ruff check`, `ruff format --check`, `mypy packages`, and full `pytest` suite; report exact raw pass/fail totals.
  - Run an independent verifier subagent (separate from author) to verify every requirement against raw API/DB/SQLite state.
  - Push cleanly to `origin/main`, confirm GitHub Actions CI + `CD - Build & Push to ECR` succeed.
  - Probe live `https://enviorlab.app/api/v1/engineering-memory/identity` and raw `https://enviorlab.app/api/v1/engineering-memory` directly to confirm the new build and persisted identity record are live.
  - Add `ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md` to NotebookLM `"Envior"` notebook (`47b8f548-7b80-43c0-a051-77bbfdaf6ad4`).
