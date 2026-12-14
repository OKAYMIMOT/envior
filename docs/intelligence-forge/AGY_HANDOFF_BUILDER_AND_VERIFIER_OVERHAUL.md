# AGY Engineering Handoff — ENVIOR Builder, Verifier & Discovery Overhaul

**Phase:** Autonomous Engineering Validation & Capability Maturation  
**Directive:** Do not add more repositories yet. Fix the **Builder** and **Verifier** first, then prove live Discovery, architectural diversity, and real Stitch execution.

---

## Priority 1 — Replace Template Generation in `ProjectAwareEnviorBuilder` (Critical)

### Verified Code Finding
- **File:** `workers/foundry/project_aware_builder.py` (`build_from_handoff`, lines 53–165)
- **Current Behavior:**
  - Selects from static `L3_VERIFIED_CAPABILITIES` (line 69).
  - Writes a hardcoded FastAPI app with an in-memory `_ITEMS: list[dict[str, Any]] = []` and `/api/v1/items` (lines 97–120).
  - Writes a single trivial pytest file and sets `tests_passed=True` without executing `pytest` inside the builder.
  - Records 3 PR strings without actually executing 3 dependency-ordered PRs.

### Required Implementation (PR-B1)
1. **Requirement-Driven Architecture & Persistence:** Parse `handoff.requirements` and `handoff.architecture_spec` to generate domain-specific Pydantic models (`app/models.py`), SQLite persistence + schema migrations (`app/store.py`), authentication/RBAC when required (`app/auth.py`), domain routes (`app/main.py`), and an interactive UI (`app/ui.py`) tailored to the project domain.
2. **Real Test Execution:** Execute `subprocess.run([sys.executable, "-m", "pytest", str(ws / "tests"), "-q"])` inside `build_from_handoff()` and set `tests_passed = (proc.returncode == 0)` with captured stdout/stderr evidence.
3. **Real Catalog Querying:** Query `knowledge/ingestion/` (30 verified repos) + `workers/intelligence/capability_search.py` instead of only static `L3_VERIFIED_CAPABILITIES`.

### Explicit Tests & Acceptance Criteria
- `tests/test_builder_real_generation.py`:
  - `test_builder_generates_distinct_domain_models_and_sqlite_persistence`: Two different handoffs (e.g., Inventory Ops vs. Clinical Compliance) must produce distinct Pydantic models, distinct SQLite tables, and distinct API endpoints (zero `_ITEMS` template fallback).
  - `test_builder_actually_executes_pytest_and_fails_on_broken_code`: Injecting a failing test in the generated workspace must return `tests_passed=False`.

---

## Priority 2 — Independent Evidence for All 14 Verification Gates (Critical)

### Verified Code Finding
- **File:** `workers/testing/independent_product_verifier.py` (`verify_workspace`, lines 98–189)
- **Current Behavior:**
  - Genuinely checks `assembly.manifest.json`, `app/main.py`, `pytest`, and `/health`.
  - Assigns the remaining gates (auth, DB persistence, vulnerability scanning, accessibility, responsive UI, performance, browser console/network, reproducibility) based on those 3 basic checks and auto-marks all acceptance criteria verified.

### Required Implementation (PR-V1)
Implement **independent, non-overlapping evidence checks** for each of the 14 `REQUIRED_VERIFICATION_GATES`:
1. `requirements_coverage`: Map each requirement/criterion to concrete route/test/artifact evidence (fail if unmapped).
2. `build_and_dependency_integrity`: Verify `assembly.manifest.json`, `pyproject.toml`/`requirements.txt`, and clean import of `app.main`.
3. `unit_integration_e2e_tests`: Run real `pytest` with `>= 3` collected tests and 0 failures.
4. `real_api_workflow_execution`: Execute real POST → GET → mutate workflow via `TestClient` (not just `/health`).
5. `database_migrations_and_persistence`: Verify data persists across store/app reopen (SQLite file on disk, not in-memory list).
6. `authentication_and_authorization`: Verify protected endpoints reject unauthenticated/cross-tenant requests (`401`/`403`) when auth/tenancy is required.
7. `security_and_vulnerability_scans`: Run secret-redaction check, path-traversal guard check, and static scan (bandit/semgrep/ruff S-rules) with 0 critical/high findings.
8. `license_and_provenance_checks`: Verify every reused capability in `assembly.manifest.json` has a valid `source_sha256` and non-AGPL/GPL permissive license (`MIT`/`Apache-2.0`/`BSD`).
9. `performance_and_load_tests`: Run a real concurrent burst (e.g., 25+ concurrent requests) and assert p95 latency and 0 5xx errors.
10. `accessibility_and_responsive_ui`: Parse rendered `/` HTML for `<meta name="viewport">`, semantic landmarks (`<main>`, `<h1>`), `aria-label`s, and responsive CSS rules.
11. `ui_controls_navigation_and_forms`: Run `audit_html_buttons_and_links` (`tests/test_ui_button_and_link_integrity.py`) against the workspace `/` — 0 dead buttons, 0 broken links, 0 broken `fetch('/api/...')` targets.
12. `browser_console_and_network_clean`: Run headless Playwright check (or strict JS syntax + CORS/PNA header audit when Playwright browser binary is unavailable, explicitly labeled).
13. `deployment_and_runtime_health`: Verify `/health` and `/ready` return `200 OK` on live preview or `TestClient`.
14. `reproducibility`: Re-run `pytest` cleanly in a fresh temp DB and verify deterministic pass.

### Explicit Tests & Acceptance Criteria
- `tests/test_independent_verifier_strictness.py`:
  - `test_health_only_app_fails_persistence_auth_and_ui_gates`: A minimal `/health` + 1-test app must be **REJECTED** (`approved=False`) with explicit failures on persistence, UI controls, and requirements coverage.
  - `test_dead_button_fails_ui_controls_gate`: An app with an unwired `<button>` must fail `ui_controls_navigation_and_forms`.
  - `test_copyleft_license_fails_provenance_gate`: A manifest referencing an `AGPL-3.0` capability must fail `license_and_provenance_checks`.

---

## Priority 3 — Live Source-Backed Discovery Acceptance Tests (Critical)

### Verified Code Finding
- **File:** `tests/unit/test_real_e2e_mds_execution.py`
- **Current Behavior:** Uses hardcoded reliability values, fixed economic estimates, and placeholder `example.org` URLs.

### Required Implementation (PR-D1)
1. Add a live-source Discovery integration test (`tests/integration/test_live_discovery_research.py`, marked `@pytest.mark.live`) that invokes `packages/dscvrysrch/factory_research.py` (`_search_github`, `_search_arxiv`, `_search_hn`) and verifies real external URLs (rejecting `example.org` / synthetic placeholders), timestamps, and non-empty source evidence.
2. Add source-freshness & evidence-triangulation assertions in `OpportunityValidator`.

### Acceptance Criteria
- Zero `example.org` or hardcoded reliability constants in the live acceptance suite.
- Every accepted opportunity links to `>= 2` verifiable external sources with HTTP 200 or recorded commit/paper IDs.

---

## Priority 4 — Prove 3 Substantially Different Architectures (High)

### Required Implementation (PR-A1 — ENVIOR Autonomous Foundry Benchmark)
Create `tests/benchmark/test_autonomous_foundry_benchmark.py` executing 3 genuinely distinct systems:
- **Project A (Business Operations Platform):** Frontend + RBAC Auth + SQLite/SQL persistence + Inventory CRUD + Reporting.
- **Project B (AI Research Application):** Document/research ingestion + vector/hybrid retrieval + source citations + evaluation harness.
- **Project C (Workflow Automation System):** Event-driven state machine + persistent execution + retry/backoff + monitoring metrics.

### Acceptance Criteria
- All 3 projects have measurably distinct schemas, routes, UI components, and dependency graphs (asserted programmatically).
- All 3 pass the upgraded 14-gate `IndependentProductVerifier` with `approved=True`.

---

## Priority 5 — Real Stitch CLI/MCP Execution & Visual Review Tests (High)

### Verified Code Finding
- **Files:** `workers/foundry/stitch_skills_catalog.py`, `knowledge/ingestion/google-stitch/capabilities.json`
- **Current Behavior:** Registers capabilities and writes `DESIGN.md`, without automated tests proving live `stitch` CLI execution (`status`, `capture`, `review`).

### Required Implementation (PR-S1)
- Add `tests/integration/test_stitch_cli_execution.py` verifying:
  1. `stitch --version` returns `>= 0.14.x`.
  2. `stitch status --flow=design --json` returns valid JSON with `success: true`.
  3. `stitch capture browser` (or headless DOM capture) captures a running workspace preview into `.stitch/captured-dom.html` without mutating workspace `src/` files.

---

## Execution Order
1. **PR-V1** (`IndependentProductVerifier` — 14 genuinely independent gates + strictness tests)
2. **PR-B1** (`ProjectAwareEnviorBuilder` — real domain/DB/UI generation + real `pytest` execution)
3. **PR-D1** (Live source-backed Discovery acceptance tests)
4. **PR-S1** (Real Stitch CLI/MCP execution tests)
5. **PR-A1** (3-Project ENVIOR Autonomous Foundry Benchmark)
