"""GHOST improvement hypotheses and pre-registered experiment design (PR 8.6)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from packages.ghost.analysis import BottleneckReworkReport
from packages.ghost.comparison import WorkflowComparisonReport


class MetricDirection(StrEnum):
    """Expected direction of a pre-registered metric."""

    DECREASE = "decrease"
    INCREASE = "increase"
    MAINTAIN = "maintain"


class BaselineMetric(BaseModel):
    """Observed baseline measurement before any process change."""

    metric_name: str
    unit: str
    baseline_value: float
    sample_size: int = Field(ge=0)
    source_evidence: str


class PreRegisteredMetric(BaseModel):
    """Pre-registered evaluation metric for an improvement experiment."""

    metric_name: str
    unit: str
    direction: MetricDirection
    target_delta: float
    minimum_detectable_effect: float = Field(gt=0.0)
    measurement_window_days: int = Field(ge=1, default=14)


class ExperimentDesign(BaseModel):
    """Structured evaluation design for testing a process improvement hypothesis."""

    design_id: str
    design_type: str = "ab_test"
    control_group: str
    treatment_group: str
    randomization_unit: str = "process_instance"
    minimum_sample_size: int = Field(ge=1)
    duration_days: int = Field(ge=1, default=14)
    pre_registered_metrics: list[PreRegisteredMetric] = Field(min_length=1)
    stop_conditions: list[str] = Field(default_factory=list)


class ImprovementHypothesis(BaseModel):
    """Testable process improvement hypothesis with baseline and experiment design."""

    hypothesis_id: str
    workflow_name: str
    target_element: str
    problem_statement: str
    proposed_change: str
    expected_mechanism: str
    baseline: BaselineMetric
    experiment_design: ExperimentDesign
    priority_score: float = Field(ge=0.0)


class ImprovementPlanReport(BaseModel):
    """Collection of prioritized improvement hypotheses for a workflow."""

    workflow_name: str
    hypotheses: list[ImprovementHypothesis] = Field(default_factory=list)
    total_hypotheses: int = 0


def generate_improvement_hypotheses(
    workflow_name: str,
    bottleneck_report: BottleneckReworkReport | None = None,
    comparison_report: WorkflowComparisonReport | None = None,
    max_hypotheses: int = 10,
) -> ImprovementPlanReport:
    """Generate measurable improvement hypotheses with baselines and experiment designs.

    Operates strictly on aggregated workflow stages, handoffs, rework loops, and
    conformance deviations without identifying or profiling individual people.
    """
    hypotheses: list[ImprovementHypothesis] = []
    counter = 1

    if bottleneck_report is not None:
        for stage in bottleneck_report.stage_bottlenecks:
            if stage.avg_waiting_seconds <= 0:
                continue
            target_delta = round(-0.20 * stage.avg_waiting_seconds, 2)
            mde = max(round(0.05 * stage.avg_waiting_seconds, 2), 0.1)
            min_samples = max(stage.step_count, 30)
            hypotheses.append(
                ImprovementHypothesis(
                    hypothesis_id=f"hyp-{counter:03d}",
                    workflow_name=workflow_name,
                    target_element=f"stage:{stage.state}",
                    problem_statement=(
                        f"Stage '{stage.state}' averages {stage.avg_waiting_seconds:.1f}s "
                        f"(max={stage.max_waiting_seconds:.1f}s) across {stage.step_count} steps."
                    ),
                    proposed_change=(
                        f"Standardize inputs and pre-validate prerequisites "
                        f"before entering '{stage.state}'."
                    ),
                    expected_mechanism=(
                        "Reduces waiting and back-and-forth clarification inside the stage."
                    ),
                    baseline=BaselineMetric(
                        metric_name="stage_avg_waiting_seconds",
                        unit="seconds",
                        baseline_value=round(stage.avg_waiting_seconds, 2),
                        sample_size=stage.step_count,
                        source_evidence=f"stage_bottleneck:{stage.state}",
                    ),
                    experiment_design=ExperimentDesign(
                        design_id=f"exp-{counter:03d}",
                        design_type="ab_test",
                        control_group="existing_stage_workflow",
                        treatment_group="prevalidated_stage_workflow",
                        randomization_unit="process_instance",
                        minimum_sample_size=min_samples,
                        duration_days=14,
                        pre_registered_metrics=[
                            PreRegisteredMetric(
                                metric_name="stage_avg_waiting_seconds",
                                unit="seconds",
                                direction=MetricDirection.DECREASE,
                                target_delta=target_delta,
                                minimum_detectable_effect=mde,
                                measurement_window_days=14,
                            )
                        ],
                        stop_conditions=[
                            "error_rate_increase_gt_5pct",
                            "downstream_rework_increase_gt_10pct",
                        ],
                    ),
                    priority_score=round(stage.max_waiting_seconds, 2),
                )
            )
            counter += 1

        for handoff in bottleneck_report.handoff_bottlenecks:
            if handoff.avg_waiting_seconds <= 0:
                continue
            target_delta = round(-0.25 * handoff.avg_waiting_seconds, 2)
            mde = max(round(0.05 * handoff.avg_waiting_seconds, 2), 0.1)
            min_samples = max(handoff.handoff_count, 30)
            label = f"{handoff.from_role}->{handoff.to_role}@{handoff.at_state}"
            hypotheses.append(
                ImprovementHypothesis(
                    hypothesis_id=f"hyp-{counter:03d}",
                    workflow_name=workflow_name,
                    target_element=f"handoff:{label}",
                    problem_statement=(
                        f"Handoff '{label}' averages {handoff.avg_waiting_seconds:.1f}s wait "
                        f"across {handoff.handoff_count} handoffs."
                    ),
                    proposed_change=f"Automate queue routing and notifications for '{label}'.",
                    expected_mechanism="Eliminates idle queue time between consecutive stages.",
                    baseline=BaselineMetric(
                        metric_name="handoff_avg_wait_seconds",
                        unit="seconds",
                        baseline_value=round(handoff.avg_waiting_seconds, 2),
                        sample_size=handoff.handoff_count,
                        source_evidence=f"handoff_bottleneck:{label}",
                    ),
                    experiment_design=ExperimentDesign(
                        design_id=f"exp-{counter:03d}",
                        design_type="ab_test",
                        control_group="manual_handoff_routing",
                        treatment_group="automated_handoff_routing",
                        randomization_unit="process_instance",
                        minimum_sample_size=min_samples,
                        duration_days=14,
                        pre_registered_metrics=[
                            PreRegisteredMetric(
                                metric_name="handoff_avg_wait_seconds",
                                unit="seconds",
                                direction=MetricDirection.DECREASE,
                                target_delta=target_delta,
                                minimum_detectable_effect=mde,
                                measurement_window_days=14,
                            )
                        ],
                        stop_conditions=["sla_breach_rate_increase_gt_5pct"],
                    ),
                    priority_score=round(handoff.avg_waiting_seconds, 2),
                )
            )
            counter += 1

        total_instances = max(bottleneck_report.total_instances, 1)
        for loop in bottleneck_report.rework_loops:
            if loop.occurrence_count <= 0:
                continue
            baseline_rate = round(loop.occurrence_count / total_instances, 4)
            target_delta = round(-0.30 * baseline_rate, 4)
            mde = max(round(0.05 * baseline_rate, 4), 0.001)
            label = loop.state
            hypotheses.append(
                ImprovementHypothesis(
                    hypothesis_id=f"hyp-{counter:03d}",
                    workflow_name=workflow_name,
                    target_element=f"rework:{label}",
                    problem_statement=(
                        f"Rework loop at '{label}' occurred {loop.occurrence_count} times "
                        f"({baseline_rate:.1%} of instances)."
                    ),
                    proposed_change=(
                        f"Add exit criteria checklist before '{label}' completes."
                    ),
                    expected_mechanism=(
                        "Catches defects earlier and prevents backward transitions."
                    ),
                    baseline=BaselineMetric(
                        metric_name="rework_loop_rate",
                        unit="ratio",
                        baseline_value=baseline_rate,
                        sample_size=bottleneck_report.total_instances,
                        source_evidence=f"rework_loop:{label}",
                    ),
                    experiment_design=ExperimentDesign(
                        design_id=f"exp-{counter:03d}",
                        design_type="before_after_quasi_experiment",
                        control_group="baseline_without_checklist",
                        treatment_group="enforced_exit_checklist",
                        randomization_unit="process_instance",
                        minimum_sample_size=max(total_instances, 30),
                        duration_days=14,
                        pre_registered_metrics=[
                            PreRegisteredMetric(
                                metric_name="rework_loop_rate",
                                unit="ratio",
                                direction=MetricDirection.DECREASE,
                                target_delta=target_delta,
                                minimum_detectable_effect=mde,
                                measurement_window_days=14,
                            )
                        ],
                        stop_conditions=["cycle_time_increase_gt_15pct"],
                    ),
                    priority_score=round(float(loop.occurrence_count) * 100.0, 2),
                )
            )
            counter += 1

    if comparison_report is not None and comparison_report.total_instances > 0:
        dev_counts: dict[str, int] = {}
        for inst in comparison_report.instance_comparisons:
            for dev in inst.deviations:
                stage_label = dev.state or dev.expected or dev.observed or "unknown"
                key = f"{dev.deviation_type.value}:{stage_label}"
                dev_counts[key] = dev_counts.get(key, 0) + 1

        total_inst = comparison_report.total_instances
        for key, count in dev_counts.items():
            baseline_rate = round(count / total_inst, 4)
            target_delta = round(-0.50 * baseline_rate, 4)
            mde = max(round(0.10 * baseline_rate, 4), 0.001)
            hypotheses.append(
                ImprovementHypothesis(
                    hypothesis_id=f"hyp-{counter:03d}",
                    workflow_name=workflow_name,
                    target_element=f"deviation:{key}",
                    problem_statement=(
                        f"Workflow deviation '{key}' observed {count} times "
                        f"({baseline_rate:.1%} of {total_inst} instances)."
                    ),
                    proposed_change=f"Enforce workflow gate or automated guard for '{key}'.",
                    expected_mechanism=(
                        "Aligns observed execution with intended workflow specification."
                    ),
                    baseline=BaselineMetric(
                        metric_name="deviation_rate",
                        unit="ratio",
                        baseline_value=baseline_rate,
                        sample_size=total_inst,
                        source_evidence=f"workflow_deviation:{key}",
                    ),
                    experiment_design=ExperimentDesign(
                        design_id=f"exp-{counter:03d}",
                        design_type="ab_test",
                        control_group="unconstrained_execution",
                        treatment_group="guarded_workflow_execution",
                        randomization_unit="process_instance",
                        minimum_sample_size=max(total_inst, 30),
                        duration_days=14,
                        pre_registered_metrics=[
                            PreRegisteredMetric(
                                metric_name="deviation_rate",
                                unit="ratio",
                                direction=MetricDirection.DECREASE,
                                target_delta=target_delta,
                                minimum_detectable_effect=mde,
                                measurement_window_days=14,
                            )
                        ],
                        stop_conditions=["blocked_valid_instances_gt_2pct"],
                    ),
                    priority_score=round(float(count) * 50.0, 2),
                )
            )
            counter += 1

    hypotheses.sort(key=lambda h: h.priority_score, reverse=True)
    if max_hypotheses > 0:
        hypotheses = hypotheses[:max_hypotheses]

    return ImprovementPlanReport(
        workflow_name=workflow_name,
        hypotheses=hypotheses,
        total_hypotheses=len(hypotheses),
    )
