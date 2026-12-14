"""GHOST benchmark: end-to-end evaluation of workflow archaeology accuracy and latency."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Any

from pydantic import BaseModel, Field

from packages.ghost.analysis import analyze_bottlenecks_and_rework
from packages.ghost.comparison import (
    IntendedWorkflow,
    compare_intended_vs_observed,
)
from packages.ghost.event_model import (
    RecordOrigin,
    WorkflowEvent,
    WorkflowEventLog,
)
from packages.ghost.experiments import generate_improvement_hypotheses
from packages.ghost.reconstruction import reconstruct_process


class BenchmarkExpectation(BaseModel):
    """Ground-truth expectations for a single GHOST benchmark case."""

    expected_instance_count: int | None = None
    expected_variant_count: int | None = None
    expected_bottleneck_stages: list[str] = Field(default_factory=list)
    expected_rework_loops: list[str] = Field(default_factory=list)
    expected_min_conformance_rate: float | None = None
    expected_max_conformance_rate: float | None = None
    expected_min_hypotheses: int | None = None


class BenchmarkCase(BaseModel):
    """A single GHOST benchmark scenario with input log, optional intended workflow, and expectations."""

    case_id: str
    name: str
    description: str = ""
    event_log: WorkflowEventLog
    intended_workflow: IntendedWorkflow | None = None
    expectation: BenchmarkExpectation = Field(default_factory=BenchmarkExpectation)


class BenchmarkCheckResult(BaseModel):
    """Result of an individual assertion within a benchmark case."""

    check_name: str
    passed: bool
    expected: Any = None
    actual: Any = None
    detail: str = ""


class BenchmarkCaseResult(BaseModel):
    """Execution summary and check results for a single benchmark case."""

    case_id: str
    name: str
    passed: bool
    checks: list[BenchmarkCheckResult] = Field(default_factory=list)
    duration_ms: float
    reconstructed_variants: int
    bottleneck_count: int
    rework_loop_count: int
    conformance_rate: float | None = None
    hypothesis_count: int


class GhostBenchmarkReport(BaseModel):
    """Aggregated report across all GHOST benchmark cases."""

    benchmark_id: str
    total_cases: int
    passed_cases: int
    failed_cases: int
    pass_rate: float
    total_duration_ms: float
    case_results: list[BenchmarkCaseResult] = Field(default_factory=list)


def _evaluate_case(case: BenchmarkCase) -> BenchmarkCaseResult:
    """Run the GHOST pipeline on a single benchmark case and evaluate expectations."""
    start = perf_counter()

    reconstructed = reconstruct_process(case.event_log)
    analysis = analyze_bottlenecks_and_rework(reconstructed)
    comparison = (
        compare_intended_vs_observed(case.intended_workflow, reconstructed)
        if case.intended_workflow is not None
        else None
    )
    plan = generate_improvement_hypotheses(
        workflow_name=case.name,
        bottleneck_report=analysis,
        comparison_report=comparison,
    )

    elapsed_ms = round((perf_counter() - start) * 1000.0, 3)

    exp = case.expectation
    checks: list[BenchmarkCheckResult] = []

    if exp.expected_instance_count is not None:
        actual_instances = len(reconstructed.instances)
        checks.append(
            BenchmarkCheckResult(
                check_name="instance_count",
                passed=actual_instances == exp.expected_instance_count,
                expected=exp.expected_instance_count,
                actual=actual_instances,
            )
        )

    if exp.expected_variant_count is not None:
        actual_variants = len(reconstructed.variants)
        checks.append(
            BenchmarkCheckResult(
                check_name="variant_count",
                passed=actual_variants == exp.expected_variant_count,
                expected=exp.expected_variant_count,
                actual=actual_variants,
            )
        )

    if exp.expected_bottleneck_stages:
        observed_stages = {b.state for b in analysis.stage_bottlenecks}
        missing = [s for s in exp.expected_bottleneck_stages if s not in observed_stages]
        checks.append(
            BenchmarkCheckResult(
                check_name="bottleneck_stages",
                passed=len(missing) == 0,
                expected=exp.expected_bottleneck_stages,
                actual=sorted(observed_stages),
                detail=f"missing={missing}" if missing else "",
            )
        )

    if exp.expected_rework_loops:
        observed_loops = {loop.state for loop in analysis.rework_loops}
        missing_loops = [s for s in exp.expected_rework_loops if s not in observed_loops]
        checks.append(
            BenchmarkCheckResult(
                check_name="rework_loops",
                passed=len(missing_loops) == 0,
                expected=exp.expected_rework_loops,
                actual=sorted(observed_loops),
                detail=f"missing={missing_loops}" if missing_loops else "",
            )
        )

    conformance_rate = comparison.conformance_rate if comparison is not None else None
    if exp.expected_min_conformance_rate is not None:
        passed_min = (
            conformance_rate is not None and conformance_rate >= exp.expected_min_conformance_rate
        )
        checks.append(
            BenchmarkCheckResult(
                check_name="min_conformance_rate",
                passed=passed_min,
                expected=exp.expected_min_conformance_rate,
                actual=conformance_rate,
            )
        )

    if exp.expected_max_conformance_rate is not None:
        passed_max = (
            conformance_rate is not None and conformance_rate <= exp.expected_max_conformance_rate
        )
        checks.append(
            BenchmarkCheckResult(
                check_name="max_conformance_rate",
                passed=passed_max,
                expected=exp.expected_max_conformance_rate,
                actual=conformance_rate,
            )
        )

    if exp.expected_min_hypotheses is not None:
        actual_hypotheses = len(plan.hypotheses)
        checks.append(
            BenchmarkCheckResult(
                check_name="min_hypotheses",
                passed=actual_hypotheses >= exp.expected_min_hypotheses,
                expected=exp.expected_min_hypotheses,
                actual=actual_hypotheses,
            )
        )

    all_passed = all(c.passed for c in checks) if checks else True

    return BenchmarkCaseResult(
        case_id=case.case_id,
        name=case.name,
        passed=all_passed,
        checks=checks,
        duration_ms=elapsed_ms,
        reconstructed_variants=len(reconstructed.variants),
        bottleneck_count=len(analysis.stage_bottlenecks),
        rework_loop_count=len(analysis.rework_loops),
        conformance_rate=conformance_rate,
        hypothesis_count=len(plan.hypotheses),
    )


def run_ghost_benchmark(
    cases: list[BenchmarkCase],
    benchmark_id: str = "ghost-benchmark",
) -> GhostBenchmarkReport:
    """Execute a suite of GHOST benchmark cases and return an aggregated report."""
    results = [_evaluate_case(case) for case in cases]
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    failed = total - passed
    pass_rate = round(passed / total, 4) if total > 0 else 1.0
    total_duration_ms = round(sum(r.duration_ms for r in results), 3)

    return GhostBenchmarkReport(
        benchmark_id=benchmark_id,
        total_cases=total,
        passed_cases=passed,
        failed_cases=failed,
        pass_rate=pass_rate,
        total_duration_ms=total_duration_ms,
        case_results=results,
    )


def build_default_ghost_benchmark_cases() -> list[BenchmarkCase]:
    """Build deterministic default benchmark cases covering happy-path, rework, and deviation."""
    base_time = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)

    # Case 1: Clean linear workflow matching intended steps
    clean_events = [
        WorkflowEvent(
            event_id="c1-e1",
            process_instance_id="inst-clean-1",
            event_type="intake",
            actor_role="analyst",
            state_to="intake",
            timestamp=base_time,
            record_origin=RecordOrigin.SYNTHETIC,
        ),
        WorkflowEvent(
            event_id="c1-e2",
            process_instance_id="inst-clean-1",
            event_type="review",
            actor_role="reviewer",
            state_to="review",
            timestamp=base_time + timedelta(minutes=10),
            record_origin=RecordOrigin.SYNTHETIC,
        ),
        WorkflowEvent(
            event_id="c1-e3",
            process_instance_id="inst-clean-1",
            event_type="approve",
            actor_role="approver",
            state_to="approve",
            timestamp=base_time + timedelta(minutes=20),
            record_origin=RecordOrigin.SYNTHETIC,
        ),
    ]
    clean_intended = IntendedWorkflow(
        workflow_name="Standard Approval",
        expected_path=("intake", "review", "approve"),
    )
    case_clean = BenchmarkCase(
        case_id="bench-clean-linear",
        name="Clean Linear Workflow",
        description="Single conformant instance with no rework.",
        event_log=WorkflowEventLog(log_id="log-clean", events=clean_events),
        intended_workflow=clean_intended,
        expectation=BenchmarkExpectation(
            expected_instance_count=1,
            expected_variant_count=1,
            expected_min_conformance_rate=1.0,
        ),
    )

    # Case 2: Rework loop & bottleneck at review stage
    rework_events = [
        WorkflowEvent(
            event_id="c2-e1",
            process_instance_id="inst-rework-1",
            event_type="intake",
            actor_role="analyst",
            state_to="intake",
            timestamp=base_time,
            record_origin=RecordOrigin.SYNTHETIC,
        ),
        WorkflowEvent(
            event_id="c2-e2",
            process_instance_id="inst-rework-1",
            event_type="review",
            actor_role="reviewer",
            state_to="review",
            timestamp=base_time + timedelta(minutes=5),
            record_origin=RecordOrigin.SYNTHETIC,
        ),
        WorkflowEvent(
            event_id="c2-e3",
            process_instance_id="inst-rework-1",
            event_type="review",
            actor_role="reviewer",
            state_to="review",
            timestamp=base_time + timedelta(minutes=65),
            record_origin=RecordOrigin.SYNTHETIC,
        ),
        WorkflowEvent(
            event_id="c2-e4",
            process_instance_id="inst-rework-1",
            event_type="approve",
            actor_role="approver",
            state_to="approve",
            timestamp=base_time + timedelta(minutes=75),
            record_origin=RecordOrigin.SYNTHETIC,
        ),
    ]
    case_rework = BenchmarkCase(
        case_id="bench-rework-bottleneck",
        name="Rework Loop & Bottleneck",
        description="Instance with repeated review step creating a rework loop.",
        event_log=WorkflowEventLog(log_id="log-rework", events=rework_events),
        intended_workflow=clean_intended,
        expectation=BenchmarkExpectation(
            expected_instance_count=1,
            expected_variant_count=1,
            expected_rework_loops=["review"],
            expected_min_hypotheses=1,
        ),
    )

    return [case_clean, case_rework]
