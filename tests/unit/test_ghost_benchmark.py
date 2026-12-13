"""Unit tests for GHOST benchmark (PR 8.7)."""

from datetime import datetime, timedelta, timezone

from packages.ghost import (
    BenchmarkCase,
    BenchmarkExpectation,
    RecordOrigin,
    WorkflowEvent,
    WorkflowEventLog,
    build_default_ghost_benchmark_cases,
    run_ghost_benchmark,
)


def test_default_ghost_benchmark_passes() -> None:
    cases = build_default_ghost_benchmark_cases()
    report = run_ghost_benchmark(cases, benchmark_id="default-suite")

    assert report.benchmark_id == "default-suite"
    assert report.total_cases == len(cases) == 2
    assert report.passed_cases == 2
    assert report.failed_cases == 0
    assert report.pass_rate == 1.0
    assert report.total_duration_ms >= 0.0
    assert all(r.passed for r in report.case_results)


def test_benchmark_detects_failed_expectation() -> None:
    base_time = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
    events = [
        WorkflowEvent(
            event_id="e1",
            process_instance_id="inst-1",
            event_type="intake",
            actor_role="analyst",
            state_to="intake",
            timestamp=base_time,
            origin=RecordOrigin.SYNTHETIC,
        ),
        WorkflowEvent(
            event_id="e2",
            process_instance_id="inst-1",
            event_type="approve",
            actor_role="approver",
            state_to="approve",
            timestamp=base_time + timedelta(minutes=5),
            origin=RecordOrigin.SYNTHETIC,
        ),
    ]
    case = BenchmarkCase(
        case_id="bench-fail",
        name="Failing Expectation Case",
        event_log=WorkflowEventLog(log_id="log-fail", events=events),
        expectation=BenchmarkExpectation(
            expected_instance_count=99,
            expected_rework_loops=["nonexistent-step"],
        ),
    )

    report = run_ghost_benchmark([case], benchmark_id="fail-suite")
    assert report.total_cases == 1
    assert report.passed_cases == 0
    assert report.failed_cases == 1
    assert report.pass_rate == 0.0

    result = report.case_results[0]
    assert result.passed is False
    assert result.conformance_rate is None
    failed_checks = {c.check_name for c in result.checks if not c.passed}
    assert failed_checks == {"instance_count", "rework_loops"}


def test_empty_benchmark_suite() -> None:
    report = run_ghost_benchmark([], benchmark_id="empty-suite")
    assert report.total_cases == 0
    assert report.passed_cases == 0
    assert report.failed_cases == 0
    assert report.pass_rate == 1.0
    assert report.case_results == []
