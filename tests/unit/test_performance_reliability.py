"""Unit tests for PR 14.5: Performance and reliability testing."""

from __future__ import annotations

import json
import time

import pytest

from workers.testing.performance_reliability import (
    PerformanceReliabilityRunner,
    PerformanceTarget,
)


def test_performance_runner_passes_within_targets_and_records_env() -> None:
    runner = PerformanceReliabilityRunner()
    targets = PerformanceTarget(
        max_avg_latency_ms=50.0,
        max_p95_latency_ms=100.0,
        min_throughput_rps=10.0,
        max_peak_memory_kb=50_000.0,
        max_error_rate=0.0,
    )

    report = runner.run(
        test_name="fast-op",
        operation=lambda: sum(range(100)),
        iterations=20,
        targets=targets,
        build_revision="rev-14.5-a",
        env_metadata={"tier": "unit"},
    )

    assert report.passed is True
    assert report.build_revision == "rev-14.5-a"
    assert report.metrics.total_requests == 20
    assert report.metrics.successful_requests == 20
    assert report.metrics.failed_requests == 0
    assert report.metrics.error_rate == 0.0
    assert report.metrics.throughput_rps > 10.0
    assert report.metrics.peak_memory_kb >= 0.0
    assert len(report.comparisons) == 5
    assert all(c.passed for c in report.comparisons)
    assert report.environment.cpu_count >= 1
    assert report.environment.metadata == {"tier": "unit"}

    parsed = json.loads(report.to_json())
    assert parsed["test_name"] == "fast-op"
    assert parsed["passed"] is True


def test_performance_runner_detects_target_miss() -> None:
    runner = PerformanceReliabilityRunner()
    targets = PerformanceTarget(
        max_avg_latency_ms=0.001,
        max_error_rate=0.0,
    )

    def slow_op() -> None:
        time.sleep(0.005)

    report = runner.run(
        test_name="slow-op",
        operation=slow_op,
        iterations=3,
        targets=targets,
        build_revision="rev-14.5-b",
    )

    assert report.passed is False
    avg_cmp = next(c for c in report.comparisons if c.metric == "avg_latency_ms")
    assert avg_cmp.passed is False
    assert avg_cmp.actual > 0.001


def test_performance_runner_records_failure_behavior() -> None:
    runner = PerformanceReliabilityRunner()
    calls = 0

    def flaky_op() -> None:
        nonlocal calls
        calls += 1
        if calls % 2 == 0:
            raise RuntimeError("transient failure")

    report = runner.run(
        test_name="flaky-op",
        operation=flaky_op,
        iterations=4,
        targets=PerformanceTarget(max_error_rate=0.25),
        build_revision="rev-14.5-c",
    )

    assert report.passed is False
    assert report.metrics.successful_requests == 2
    assert report.metrics.failed_requests == 2
    assert report.metrics.error_rate == 0.5
    assert len(report.metrics.errors) == 2
    assert "RuntimeError: transient failure" in report.metrics.errors[0]


def test_performance_runner_concurrent_execution() -> None:
    runner = PerformanceReliabilityRunner()
    report = runner.run(
        test_name="concurrent-op",
        operation=lambda: 1 + 1,
        iterations=12,
        concurrency=4,
        targets=PerformanceTarget(max_error_rate=0.0),
        build_revision="rev-14.5-d",
    )

    assert report.passed is True
    assert report.metrics.total_requests == 12
    assert report.metrics.successful_requests == 12


@pytest.mark.parametrize(
    ("build_revision", "iterations", "concurrency"),
    [
        ("", 5, 1),
        ("   ", 5, 1),
        ("rev-1", 0, 1),
        ("rev-1", 5, 0),
    ],
)
def test_performance_runner_validates_inputs(
    build_revision: str, iterations: int, concurrency: int
) -> None:
    runner = PerformanceReliabilityRunner()
    with pytest.raises(ValueError):
        runner.run(
            test_name="invalid",
            operation=lambda: None,
            iterations=iterations,
            concurrency=concurrency,
            targets=PerformanceTarget(),
            build_revision=build_revision,
        )
