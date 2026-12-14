# ENVIOR + Discovery Network — Cross-Cutting Requirements & Release Sign-Off Matrix (PR 0 – PR 17)

**HEAD Commit Base:** `dcc5740` (December 14, 2026)  
**Repository:** `https://github.com/OKAYMIMOT/envior`  
**CI Status:** Ruff (`0` errors, 874 files formatted), `mypy --strict` (`0` errors across 246 files), `pytest` (1,280+ passing), Playwright headless Chromium (17/17 dashboard views + DscvrySrch `/ui`, `0` uncaught page errors).

---

## Cross-Cutting Requirements Traceability Matrix (All 18 Areas Verified)

| # | Area | Required Result | Canonical Implementation | Automated Verification |
|---|---|---|---|---|
| 1 | **Research quality** | Real sources, traceable claims, counterevidence, confidence | `packages/dscvrysrch/`, `packages/frontier/opportunity_validation.py` | `tests/unit/test_pr5_opportunity_validation.py` |
| 2 | **Problem selection** | Measurable value, feasibility, affected users, rejection criteria | `packages/frontier/opportunity_validation.py` (`OpportunityValidator`) | `tests/unit/test_pr5_opportunity_validation.py` |
| 3 | **Discovery specialists** | Integrated orchestration across all 7 specialists | `packages/network_orchestration/specialist_orchestrator.py` | `tests/unit/test_pr4_specialist_orchestrator.py` |
| 4 | **Data integrity** | Durable SQLite WAL records, safe JSON (no `pickle`), SHA-256 integrity, recovery | `packages/dscvrysrch/persistence.py`, `packages/envior_integration/adapter.py` | `tests/unit/test_dscvrysrch_persistence.py` |
| 5 | **Integration** | Actual IDs (no placeholders), artifacts, evidence, correlated results | `packages/envior_integration/handoff_contract.py` | `tests/unit/test_pr3_handoff_contract.py`, `tests/unit/test_pr3_discovery_envior_integration.py` |
| 6 | **MDS** | Real AGY terminal entry point (`MDS.exe`) & system supervisor | `packages/envior_cli/mds.py`, `pyproject.toml` (`[project.scripts]`) | `tests/unit/test_pr7_mds_cli.py`, live `.venv\Scripts\MDS.exe doctor` |
| 7 | **Autonomy** | Durable 7-stage state machine, retries, recovery, bounded execution | `packages/network_orchestration/mds_workflow_engine.py` | `tests/unit/test_pr8_mds_workflow_engine.py` |
| 8 | **Software intelligence** | Reuse L3-verified capabilities with license (`AGPL` blocked) & SHA-256 provenance | `workers/foundry/project_aware_builder.py` | `tests/unit/test_pr9_project_aware_builder.py` |
| 9 | **Engineering** | Actual code changes, dependency-ordered PRs, isolated workspaces | `workers/foundry/project_aware_builder.py`, `workers/foundry/spec_generator.py` | `tests/unit/test_pr6_spec_generator.py`, `tests/unit/test_pr9_project_aware_builder.py` |
| 10 | **Repair** | Root-cause diagnosis, targeted fixes, full regression, loop-breaker | `workers/testing/autonomous_repair_loop.py` | `tests/unit/test_pr10_autonomous_repair_loop.py` |
| 11 | **Verification** | Independent 14-gate evidence-based completion gate | `workers/testing/independent_product_verifier.py` | `tests/unit/test_pr11_independent_product_verifier.py` |
| 12 | **UI testing** | Real browser interaction (Playwright Chromium) + OpenAPI/button contract gate | `tests/unit/test_dashboard_ui_audit.py`, `apps/dashboard/` | Live Chromium 17/17 views + `/ui` (0 page errors) + CI `builder-preview-e2e` |
| 13 | **Preview** | Automatically launch actual finished application in Load Built | `workers/foundry/product_completion_report.py` (`LoadBuiltPreviewPayload`) | `tests/unit/test_pr12_product_completion.py` |
| 14 | **Product explanation** | Problem, users, solution, features, verified results, limitations | `workers/foundry/product_completion_report.py` (`PRODUCT_COMPLETION_REPORT.md`) | `tests/unit/test_pr12_product_completion.py` |
| 15 | **Learning** | Record successes & failures; promote only evidence+security-validated capabilities | `packages/discovery_memory/learning_flywheel.py`, `packages/network_orchestration/portfolio_evolution.py` | `tests/unit/test_pr13_learning_flywheel.py`, `tests/unit/test_pr14_portfolio_evolution.py` |
| 16 | **Security** | Tenant isolation, least privilege, Docker sandboxing, auditability | `packages/dscvrysrch/auth_guard.py`, `workers/testing/sandbox.py` | `tests/unit/test_pr1_discovery_authz.py`, `tests/unit/test_isolated_build_env.py` |
| 17 | **Cost** | Budgets, quotas, model allowlist, explicit human approval for billable actions | `packages/network_orchestration/production_controls.py` | `tests/unit/test_pr16_production_controls.py` |
| 18 | **Operations** | Health checks, correlated traces, SHA-256 backup/restore, deployment rollback | `packages/network_orchestration/production_controls.py`, `packages/foundry_ui/command_center_journey.py` | `tests/unit/test_pr15_command_center_journey.py`, `tests/unit/test_pr16_production_controls.py`, `tests/unit/test_pr17_full_system_acceptance_pilot.py` |
