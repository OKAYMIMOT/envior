"""Unit tests for GHOST improvement hypotheses and experiment design (PR 8.6)."""

from packages.ghost import (
    BottleneckReworkReport,
    DeviationType,
    HandoffBottleneck,
    InstanceComparison,
    MetricDirection,
    ReworkLoop,
    StageBottleneck,
    WorkflowComparisonReport,
    WorkflowDeviation,
    generate_improvement_hypotheses,
)


def test_generate_hypotheses_from_bottleneck_report() -> None:
    report = BottleneckReworkReport(
        log_id="log-001",
        total_instances=20,
        stage_bottlenecks=[
            StageBottleneck(
                state="in_review",
                step_count=20,
                total_waiting_seconds=6000.0,
                avg_waiting_seconds=300.0,
                max_waiting_seconds=720.0,
                share_of_total_wait=0.8,
                is_bottleneck=True,
            )
        ],
        handoff_bottlenecks=[
            HandoffBottleneck(
                from_role="developer",
                to_role="reviewer",
                at_state="in_review",
                handoff_count=20,
                total_waiting_seconds=2400.0,
                avg_waiting_seconds=120.0,
                max_waiting_seconds=300.0,
            )
        ],
        rework_loops=[
            ReworkLoop(
                state="in_review",
                occurrence_count=4,
                affected_instance_ids=["inst-1", "inst-2", "inst-3", "inst-4"],
                avg_extra_waiting_seconds=90.0,
            )
        ],
    )

    plan = generate_improvement_hypotheses("release_pipeline", bottleneck_report=report)

    assert plan.workflow_name == "release_pipeline"
    assert plan.total_hypotheses == 3
    assert len(plan.hypotheses) == 3

    for hyp in plan.hypotheses:
        assert hyp.baseline.sample_size > 0
        assert hyp.baseline.source_evidence
        assert hyp.experiment_design.randomization_unit == "process_instance"
        assert hyp.experiment_design.minimum_sample_size >= 20
        assert len(hyp.experiment_design.pre_registered_metrics) == 1
        metric = hyp.experiment_design.pre_registered_metrics[0]
        assert metric.direction == MetricDirection.DECREASE
        assert metric.target_delta < 0
        assert metric.minimum_detectable_effect > 0

    # Sorted by priority_score descending (stage max=720 > rework 4*100=400 > handoff=120)
    assert plan.hypotheses[0].target_element == "stage:in_review"
    assert plan.hypotheses[1].target_element == "rework:in_review"
    assert plan.hypotheses[2].target_element == "handoff:developer->reviewer@in_review"


def test_generate_hypotheses_from_comparison_report() -> None:
    comparison = WorkflowComparisonReport(
        workflow_name="release_pipeline",
        intended_path=["build", "qa_gate", "deploy"],
        total_instances=10,
        conforming_instances=7,
        non_conforming_instances=3,
        conformance_rate=0.7,
        instance_comparisons=[
            InstanceComparison(
                instance_id=f"inst-{i}",
                workflow_name="release_pipeline",
                conforms=False,
                inferred_step_count=2,
                observed_step_count=2,
                uncertainty_ratio=0.0,
                deviations=[
                    WorkflowDeviation(
                        process_instance_id=f"inst-{i}",
                        deviation_type=DeviationType.SKIPPED_STEP,
                        state="qa_gate",
                        description="Skipped qa_gate",
                    )
                ],
            )
            for i in range(3)
        ],
    )

    plan = generate_improvement_hypotheses("release_pipeline", comparison_report=comparison)

    assert plan.total_hypotheses == 1
    hyp = plan.hypotheses[0]
    assert hyp.target_element == "deviation:skipped_step:qa_gate"
    assert hyp.baseline.metric_name == "deviation_rate"
    assert hyp.baseline.baseline_value == 0.3
    assert hyp.baseline.sample_size == 10
    assert hyp.experiment_design.pre_registered_metrics[0].direction == MetricDirection.DECREASE


def test_empty_reports_and_max_hypotheses_cap() -> None:
    empty_plan = generate_improvement_hypotheses("empty_wf")
    assert empty_plan.total_hypotheses == 0
    assert empty_plan.hypotheses == []

    report = BottleneckReworkReport(
        log_id="log-002",
        total_instances=10,
        stage_bottlenecks=[
            StageBottleneck(
                state=f"stage_{i}",
                step_count=10,
                total_waiting_seconds=100.0 * (i + 1),
                avg_waiting_seconds=10.0 * (i + 1),
                max_waiting_seconds=30.0 * (i + 1),
                share_of_total_wait=0.2,
                is_bottleneck=True,
            )
            for i in range(5)
        ],
    )
    capped = generate_improvement_hypotheses("wf", bottleneck_report=report, max_hypotheses=2)
    assert capped.total_hypotheses == 2
    assert len(capped.hypotheses) == 2
