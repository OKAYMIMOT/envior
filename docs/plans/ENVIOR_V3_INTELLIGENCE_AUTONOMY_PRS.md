# ENVIOR v3 — Unified Intelligence & Autonomy PR Specifications (PR-V3-01 – PR-V3-05)

## PR-V3-01 — Repo Context Retrieval, Rule 001 Gate & 3× Self-Healing Repair Loop
- **Files:** `workers/intelligence/repo_context_retriever.py`, `scripts/envior_local_bridge.py`, `tests/test_v3_intelligence_autonomy.py`
- **Contract:**
  - `gather_repo_intelligence_context(...)` returns `RepoContextBundle` with Software DNA summary, top-K relevant repo file excerpts, matching permissive L3 capabilities (blocking `AGPL`/`GPL`), relevant Engineering Memory lessons, and formatted prompt context.
  - `verify_rule001_html_files(...)` verifies `<button>` handlers, `<a href>` destinations, and internal `fetch('/api/...')` route parity on HTML/UI changes.
  - `think_and_edit` runs a bounded 3× self-healing loop feeding exact `ruff`/`pytest`/Rule 001 failure output back to `qwen2.5-coder:14b` with a duplicate-error loop-breaker.

## PR-V3-02 — Tier-4 Allowlisted Gemini Escalation
- **Files:** `workers/intelligence/tier4_escalation.py`, `scripts/envior_local_bridge.py`, `tests/test_v3_intelligence_autonomy.py`
- **Contract:**
  - Strictly enforces `ALLOWED_PLANNING_MODEL = "gemini-neon-low"` and `ALLOWED_TASK_MODEL = "gemini-hydrogen-low"` via `validate_remote_model`.
  - Redacts secrets via `redact_secrets()` before every remote call and tracks `RoutingBudget`.
  - Invoked in `think_and_edit` ONLY when local Ollama fails to produce a passing diff and `allow_tier4_escalation=True`.

## PR-V3-03 — Unified Autonomous Brain
- **Files:** `packages/network_orchestration/unified_autonomous_brain.py`, `scripts/envior_local_bridge.py`, `scripts/envior_autonomous_runner.py`, `apps/control-plane/app/project_inbox_routes.py`
- **Contract:**
  - One canonical 5-phase contract (`CONTEXT -> BUILD_REPAIR -> VERIFY -> DECISION -> LEARN_PROMOTE`) backed by durable SQLite WAL (`data/unified_brain.db`).
  - Automatically records `EngineeringLesson` and gated `CapabilityPromotionCandidate` (`tests_passed && rule001_passed`) into `PersistentLearningFlywheel` on approval.
  - Exposes `GET /brain/status` on Local AI Bridge and `GET /api/v1/inbox/brain-status` on Control Plane.

## PR-V3-04 — L3-Catalog-Composed Domain Scaffolder
- **Files:** `packages/common_models/workspace_scaffolder.py`, `scripts/envior_local_bridge.py`, `apps/control-plane/app/project_inbox_routes.py`, `tests/test_v3_intelligence_autonomy.py`
- **Contract:**
  - Analyzes prompt domain + permissive L3 capabilities from `knowledge/ingestion/*/capabilities.json` (blocking copyleft `AGPL`/`GPL`).
  - Generates domain-tailored models, RBAC auth (`app/auth.py`), hash-chained audit trail (`app/audit.py`), versioned migrations (`app/migrations.py`), analytics (`app/analytics.py`), `DESIGN.md`, `PROVENANCE.md`, `sbom.cyclonedx.json`, `tests/test_app.py`, and `tests/test_ui_button_and_link_integrity.py`.

## PR-V3-05 — Durable Control-Plane State & Live 7-Specialist Discovery Adapters
- **Files:** `apps/control-plane/app/durable_state.py`, `apps/control-plane/app/autonomy_approval_routes.py`, `apps/control-plane/app/verification_center_routes.py`, `apps/control-plane/app/agent_observatory_routes.py`, `apps/control-plane/app/main.py`, `packages/network_orchestration/live_discovery_specialists.py`, `apps/control-plane/app/discovery_routes.py`
- **Contract:**
  - `ControlPlaneSubsystemState` persists JSON snapshots + SHA-256 checksums into RDS PostgreSQL / SQLite across restarts, with `GET /api/v1/system/durability-status`.
  - `build_live_specialist_orchestrator(...)` wires all 7 specialists (`FRONTIER`, `EVIDENCE`, `FAILURE_LAB`, `PATTERN`, `AFTERMATH`, `HUMANITY_ATLAS`, `GHOST`) to live GitHub, arXiv, Hacker News, local L3 Catalog, Engineering Memory, and `$0` Ollama synthesis (with safe offline fallback), exposed at `POST /api/v1/discovery/specialists/investigate`.
