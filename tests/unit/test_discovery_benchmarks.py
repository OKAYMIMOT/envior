"""Unit tests for PR 0.6 Benchmark and Acceptance Plan contracts."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.discovery_contracts import (
    BENCHMARK_SCHEMA_VERSION,
    CORE_SYSTEM_BENCHMARKS,
    END_TO_END_PILOT_BENCHMARK,
    REQUIRED_PILOT_CATEGORIES,
    BenchmarkMeasurement,
    ComparisonDirection,
    EndToEndPilotBenchmark,
    MetricCategory,
    MetricDefinition,
    SpecializedSystem,
    SystemBenchmarkSpec,
    evaluate_benchmark_run,
)


def test_all_specialized_systems_have_registered_benchmarks() -> None:
    assert set(CORE_SYSTEM_BENCHMARKS.keys()) == set(SpecializedSystem)
    for system, spec in CORE_SYSTEM_BENCHMARKS.items():
        assert spec.system == system
        assert spec.schema_version == BENCHMARK_SCHEMA_VERSION
        assert spec.baseline_name
        assert spec.dataset_fixture_id
        assert len(spec.metrics) >= 2
        assert all(m.reproducible for m in spec.metrics)


def test_end_to_end_pilot_covers_all_required_metric_categories() -> None:
    categories = {m.category for m in END_TO_END_PILOT_BENCHMARK.metrics}
    assert categories == REQUIRED_PILOT_CATEGORIES
    assert END_TO_END_PILOT_BENCHMARK.deterministic_seed >= 0
    assert len(END_TO_END_PILOT_BENCHMARK.participating_systems) >= 2


def test_evaluate_benchmark_run_passes_when_all_targets_met() -> None:
    measurements = [
        BenchmarkMeasurement(metric_id="pilot.cost_per_dossier_usd", observed_value=4.25),
        BenchmarkMeasurement(metric_id="pilot.p95_e2e_latency_s", observed_value=140.0),
        BenchmarkMeasurement(metric_id="pilot.hypothesis_decision_accuracy", observed_value=0.88),
        BenchmarkMeasurement(metric_id="pilot.evidence_traceability_rate", observed_value=0.99),
        BenchmarkMeasurement(metric_id="pilot.run_reproducibility_rate", observed_value=0.97),
    ]
    result = evaluate_benchmark_run(END_TO_END_PILOT_BENCHMARK, measurements)
    assert result.passed is True
    assert result.failed_metrics == []
    assert result.missing_metrics == []


def test_evaluate_benchmark_run_fails_on_threshold_violation() -> None:
    spec = CORE_SYSTEM_BENCHMARKS[SpecializedSystem.FRONTIER]
    measurements = [
        BenchmarkMeasurement(metric_id="frontier.precision_at_10", observed_value=0.60),
        BenchmarkMeasurement(metric_id="frontier.provenance_coverage", observed_value=0.99),
        BenchmarkMeasurement(metric_id="frontier.p95_dossier_latency_s", observed_value=50.0),
    ]
    result = evaluate_benchmark_run(spec, measurements)
    assert result.passed is False
    assert result.missing_metrics == []
    assert result.failed_metrics == [
        "frontier.precision_at_10",
        "frontier.p95_dossier_latency_s",
    ]


def test_evaluate_benchmark_run_fails_closed_on_missing_metrics() -> None:
    spec = CORE_SYSTEM_BENCHMARKS[SpecializedSystem.EVIDENCE]
    measurements = [
        BenchmarkMeasurement(metric_id="evidence.claim_f1", observed_value=0.90),
    ]
    result = evaluate_benchmark_run(spec, measurements)
    assert result.passed is False
    assert result.missing_metrics == ["evidence.citation_traceability"]
    assert result.failed_metrics == []


def test_pilot_benchmark_rejects_missing_required_category() -> None:
    incomplete_metrics = [
        m for m in END_TO_END_PILOT_BENCHMARK.metrics if m.category != MetricCategory.COST
    ]
    # Add a duplicate category metric so min_length=5 is satisfied while COST is still missing
    incomplete_metrics.append(
        MetricDefinition(
            metric_id="pilot.extra_latency",
            name="Extra latency metric",
            category=MetricCategory.LATENCY,
            unit="seconds",
            direction=ComparisonDirection.LOWER_IS_BETTER,
            baseline_value=100.0,
            target_threshold=50.0,
            measurement_method="Measured in seconds.",
        )
    )
    with pytest.raises(ValidationError, match="missing: cost"):
        EndToEndPilotBenchmark(
            pilot_id="pilot.incomplete.v1",
            name="Incomplete Pilot",
            participating_systems=[SpecializedSystem.FRONTIER, SpecializedSystem.EVIDENCE],
            scenario_description="Missing cost metric category for validation test.",
            fixture_bundle_version="v1.0",
            metrics=incomplete_metrics,
        )


def test_system_benchmark_rejects_duplicate_metric_ids() -> None:
    dup_metric = MetricDefinition(
        metric_id="dup.metric",
        name="Duplicate metric",
        category=MetricCategory.ACCURACY,
        unit="ratio",
        direction=ComparisonDirection.HIGHER_IS_BETTER,
        baseline_value=0.5,
        target_threshold=0.8,
        measurement_method="Measured on fixture.",
    )
    with pytest.raises(ValidationError, match="Duplicate metric_id"):
        SystemBenchmarkSpec(
            system=SpecializedSystem.GHOST,
            benchmark_id="bench.ghost.dup",
            baseline_name="Baseline",
            dataset_fixture_id="fixture.dup.v1",
            metrics=[dup_metric, dup_metric],
        )
