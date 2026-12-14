# Continuous Builder End-to-End Verification (PR 6.0)

## Workflow Diagram

```mermaid
flowchart LR
    intake --> discovery --> evidence_review --> requirements --> architecture --> approval
    approval -->|approved| capability_selection --> implementation --> build --> test --> independent_verification --> repair_or_complete
    independent_verification -->|failed & within budget| implementation
```

## Implementation Summary

- **Module:** `packages/dscvrysrch/continuous_builder.py`
  - `WORKFLOW_STAGES`: 12-stage durable project-scoped state machine.
  - `ProjectStateStore`: Durable per-project JSON state persistence supporting restart/resume and multi-project isolation.
  - `ContinuousBuilder`: Enforces `LoopLimits` (`max_iterations`, `wall_clock_budget_seconds`, `token_budget`, `external_spend_budget`, `max_concurrent_jobs`, `max_retries_per_stage`), `StopReason` (`verified_success`, `budget_exhausted`, `safety_policy_block`, `repeated_failure`, `approval_required`, `cancelled`), approval gates, bounded repair, and `CriterionStatus` reporting (`verified`, `partially_verified`, `unverified`, `failed`, `skipped`).
  - Reuses L3-verified ENVIOR capabilities: `instructor-container-blueprint`, `instructor-data-models`, `instructor-api-subsystem`, `resend-python-container-blueprint`, `openai-swarm-data-models`, `qdrant-client-data-models`, `unleash-client-python-container-blueprint`, `stripe-python-api-subsystem`.
- **Loop Entrypoint:** `scripts/continuous_discovery_loop.py`
  - Removed hardcoded `"autonomous social media workflow bottlenecks and open research questions"` prompt.
  - Delegates to `ContinuousBuilder`.

## Test Evidence

Command: `.\.venv\Scripts\pytest.exe tests/test_continuous_builder.py -v`

- `9 passed in 2.15s`
  - `test_clean_project_full_cycle`
  - `test_hardcoded_prompt_regression`
  - `test_multiple_project_isolation`
  - `test_intentional_defect_detection_and_bounded_repair`
  - `test_service_restart_and_resume`
  - `test_budget_iteration_stop`
  - `test_approval_gate`
  - `test_cancellation`
  - `test_failed_partial_unverified_reporting`

## Known Limitations

- Stage handlers default to lightweight deterministic outputs unless custom handlers are injected by the orchestrator.
