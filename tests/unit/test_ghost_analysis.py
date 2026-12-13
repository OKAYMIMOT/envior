"""Unit tests for GHOST bottleneck and rework analysis (PR 8.4)."""

from __future__ import annotations

from packages.ghost import (
    Handoff,
    ReconstructedInstance,
    ReconstructedProcess,
    ReconstructedStep,
    StepOrigin,
    analyze_bottlenecks_and_rework,
)


def _step(
    index: int,
    state_to: str,
    actor_role: str,
    waiting_seconds: float,
    state_from: str | None = None,
) -> ReconstructedStep:
    return ReconstructedStep(
        step_index=index,
        event_id=f"ev-{index}",
        event_type="transition",
        state_from=state_from,
        state_to=state_to,
        actor_role=actor_role,
        origin=StepOrigin.OBSERVED,
        waiting_seconds=waiting_seconds,
    )


def test_stage_and_handoff_bottlenecks_are_ranked_and_flagged() -> None:
    inst1 = ReconstructedInstance(
        instance_id="inst-1",
        workflow_name="approval",
        steps=[
            _step(0, "submitted", "requester", 0.0),
            _step(1, "legal_review", "legal", 120.0, state_from="submitted"),
            _step(2, "approved", "finance", 30.0, state_from="legal_review"),
        ],
        handoffs=[
            Handoff(
                process_instance_id="inst-1",
                from_role="requester",
                to_role="legal",
                at_state="legal_review",
                waiting_seconds=120.0,
                origin=StepOrigin.OBSERVED,
            ),
            Handoff(
                process_instance_id="inst-1",
                from_role="legal",
                to_role="finance",
                at_state="approved",
                waiting_seconds=30.0,
                origin=StepOrigin.OBSERVED,
            ),
        ],
    )
    inst2 = ReconstructedInstance(
        instance_id="inst-2",
        workflow_name="approval",
        steps=[
            _step(0, "submitted", "requester", 0.0),
            _step(1, "legal_review", "legal", 80.0, state_from="submitted"),
            _step(2, "approved", "finance", 20.0, state_from="legal_review"),
        ],
        handoffs=[
            Handoff(
                process_instance_id="inst-2",
                from_role="requester",
                to_role="legal",
                at_state="legal_review",
                waiting_seconds=80.0,
                origin=StepOrigin.OBSERVED,
            ),
        ],
    )

    reconstructed = ReconstructedProcess(
        log_id="log-1",
        instances=[inst1, inst2],
    )
    report = analyze_bottlenecks_and_rework(reconstructed, bottleneck_share_threshold=0.5)

    assert report.total_instances == 2
    assert report.total_waiting_seconds == 250.0
    assert report.instances_with_rework == 0
    assert report.rework_rate == 0.0

    top_stage = report.stage_bottlenecks[0]
    assert top_stage.state == "legal_review"
    assert top_stage.step_count == 2
    assert top_stage.total_waiting_seconds == 200.0
    assert top_stage.avg_waiting_seconds == 100.0
    assert top_stage.max_waiting_seconds == 120.0
    assert top_stage.share_of_total_wait == 0.8
    assert top_stage.is_bottleneck is True

    second_stage = report.stage_bottlenecks[1]
    assert second_stage.state == "approved"
    assert second_stage.is_bottleneck is False

    top_handoff = report.handoff_bottlenecks[0]
    assert top_handoff.from_role == "requester"
    assert top_handoff.to_role == "legal"
    assert top_handoff.handoff_count == 2
    assert top_handoff.total_waiting_seconds == 200.0
    assert top_handoff.avg_waiting_seconds == 100.0


def test_rework_loops_and_instance_rework_rate() -> None:
    inst_with_rework = ReconstructedInstance(
        instance_id="inst-rework",
        workflow_name="pr-review",
        steps=[
            _step(0, "draft", "author", 0.0),
            _step(1, "review", "reviewer", 40.0, state_from="draft"),
            _step(2, "draft", "author", 15.0, state_from="review"),
            _step(3, "review", "reviewer", 25.0, state_from="draft"),
            _step(4, "merged", "maintainer", 10.0, state_from="review"),
        ],
    )
    inst_clean = ReconstructedInstance(
        instance_id="inst-clean",
        workflow_name="pr-review",
        steps=[
            _step(0, "draft", "author", 0.0),
            _step(1, "review", "reviewer", 20.0, state_from="draft"),
            _step(2, "merged", "maintainer", 10.0, state_from="review"),
        ],
    )

    reconstructed = ReconstructedProcess(
        log_id="log-rework",
        instances=[inst_with_rework, inst_clean],
    )
    report = analyze_bottlenecks_and_rework(reconstructed)

    assert report.total_instances == 2
    assert report.instances_with_rework == 1
    assert report.rework_rate == 0.5
    assert len(report.rework_loops) == 2

    rework_by_state = {loop.state: loop for loop in report.rework_loops}
    assert rework_by_state["draft"].occurrence_count == 1
    assert rework_by_state["draft"].affected_instance_ids == ["inst-rework"]
    assert rework_by_state["draft"].avg_extra_waiting_seconds == 15.0
    assert rework_by_state["review"].occurrence_count == 1
    assert rework_by_state["review"].avg_extra_waiting_seconds == 25.0

    summary_map = {item.instance_id: item for item in report.instance_rework}
    assert summary_map["inst-rework"].rework_step_count == 2
    assert summary_map["inst-rework"].revisited_states == ["draft", "review"]
    assert summary_map["inst-rework"].rework_ratio == 0.4
    assert summary_map["inst-clean"].rework_step_count == 0
    assert summary_map["inst-clean"].rework_ratio == 0.0


def test_empty_reconstructed_process() -> None:
    reconstructed = ReconstructedProcess(log_id="empty-log", instances=[])
    report = analyze_bottlenecks_and_rework(reconstructed)

    assert report.log_id == "empty-log"
    assert report.total_instances == 0
    assert report.instances_with_rework == 0
    assert report.rework_rate == 0.0
    assert report.total_waiting_seconds == 0.0
    assert report.stage_bottlenecks == []
    assert report.handoff_bottlenecks == []
    assert report.rework_loops == []
    assert report.instance_rework == []
