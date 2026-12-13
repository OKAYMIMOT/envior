"""Unit tests for GHOST intended-vs-observed workflow comparison (PR 8.5)."""

from __future__ import annotations

from datetime import UTC, datetime

from packages.ghost import (
    DeviationType,
    IntendedWorkflow,
    IntendedWorkflowStep,
    ReconstructedInstance,
    ReconstructedProcess,
    ReconstructedStep,
    StepOrigin,
    compare_intended_vs_observed,
)


def _step(
    idx: int,
    state_to: str,
    actor_role: str = "engineer",
    origin: StepOrigin = StepOrigin.OBSERVED,
    inference_reason: str | None = None,
) -> ReconstructedStep:
    return ReconstructedStep(
        step_index=idx,
        event_id=f"ev-{idx}" if origin == StepOrigin.OBSERVED else None,
        event_type="transition",
        state_from=None,
        state_to=state_to,
        actor_role=actor_role,
        timestamp=datetime(2026, 12, 12, 12, idx, tzinfo=UTC),
        origin=origin,
        waiting_seconds=10.0,
        inference_reason=inference_reason,
    )


def test_conforming_workflow_has_zero_deviations() -> None:
    intended = IntendedWorkflow(
        workflow_name="pr_review",
        expected_path=("open", "review", "approved", "merged"),
        steps=[
            IntendedWorkflowStep(state="open", expected_role="author"),
            IntendedWorkflowStep(state="review", expected_role="reviewer"),
            IntendedWorkflowStep(state="approved", expected_role="reviewer"),
            IntendedWorkflowStep(state="merged", expected_role="author"),
        ],
    )
    observed = ReconstructedProcess(
        log_id="log-1",
        workflow_name="pr_review",
        instances=[
            ReconstructedInstance(
                instance_id="inst-1",
                workflow_name="pr_review",
                steps=[
                    _step(0, "open", "author"),
                    _step(1, "review", "reviewer"),
                    _step(2, "approved", "reviewer"),
                    _step(3, "merged", "author"),
                ],
                state_path=("open", "review", "approved", "merged"),
            )
        ],
    )

    report = compare_intended_vs_observed(intended, observed)
    assert report.total_instances == 1
    assert report.conforming_instances == 1
    assert report.non_conforming_instances == 0
    assert report.conformance_rate == 1.0
    assert report.deviations == []
    assert report.uncertain_deviations_count == 0
    assert report.overall_uncertainty_ratio == 0.0


def test_detects_skipped_unexpected_out_of_order_and_role_mismatch() -> None:
    intended = IntendedWorkflow(
        workflow_name="pr_review",
        expected_path=("open", "review", "approved", "merged"),
        steps=[
            IntendedWorkflowStep(state="open", expected_role="author", required=True),
            IntendedWorkflowStep(state="review", expected_role="reviewer", required=True),
            IntendedWorkflowStep(state="approved", expected_role="reviewer", required=True),
            IntendedWorkflowStep(state="merged", expected_role="author", required=True),
        ],
    )
    observed = ReconstructedProcess(
        log_id="log-1",
        workflow_name="pr_review",
        instances=[
            ReconstructedInstance(
                instance_id="inst-2",
                workflow_name="pr_review",
                steps=[
                    _step(0, "open", "author"),
                    _step(1, "hotfix", "admin"),  # unexpected state
                    _step(2, "merged", "reviewer"),  # role mismatch (expected author)
                ],
                state_path=("open", "hotfix", "merged"),
            )
        ],
    )

    report = compare_intended_vs_observed(intended, observed)
    assert report.total_instances == 1
    assert report.conforming_instances == 0
    assert report.non_conforming_instances == 1
    assert report.conformance_rate == 0.0

    types = {d.deviation_type for d in report.deviations}
    assert DeviationType.SKIPPED_STEP in types
    assert DeviationType.UNEXPECTED_STEP in types
    assert DeviationType.OUT_OF_ORDER in types
    assert DeviationType.ROLE_MISMATCH in types


def test_uncertainty_is_explicit_when_inferred_steps_involved() -> None:
    intended = IntendedWorkflow(
        workflow_name="deploy",
        expected_path=("build", "test", "deploy"),
    )
    observed = ReconstructedProcess(
        log_id="log-2",
        workflow_name="deploy",
        instances=[
            ReconstructedInstance(
                instance_id="inst-3",
                workflow_name="deploy",
                steps=[
                    _step(0, "build", origin=StepOrigin.OBSERVED),
                    _step(
                        1,
                        "rollback",
                        origin=StepOrigin.INFERRED,
                        inference_reason="gap filled from alert log",
                    ),
                ],
                state_path=("build", "rollback"),
            )
        ],
    )

    report = compare_intended_vs_observed(intended, observed)
    assert report.overall_uncertainty_ratio == 0.5
    assert report.uncertain_deviations_count >= 1
    inferred_devs = [d for d in report.deviations if d.has_inferred_evidence]
    assert len(inferred_devs) >= 1
    assert any("gap filled from alert log" in (d.uncertainty_reason or "") for d in inferred_devs)
