"""Unit tests for PR 22.2 — Discovery benchmark."""

from __future__ import annotations

from packages.discovery_contracts.discovery_benchmark import (
    DISCOVERY_BENCHMARK_SPEC,
    DiscoveryBenchmarkSample,
    build_default_discovery_benchmark_samples,
    evaluate_discovery_benchmark,
)


def test_default_discovery_benchmark_passes_all_dimensions() -> None:
    samples = build_default_discovery_benchmark_samples()
    report = evaluate_discovery_benchmark(samples)

    assert report.passed is True
    assert report.sample_count == 3
    assert report.benchmark_id == DISCOVERY_BENCHMARK_SPEC.benchmark_id
    assert report.source_quality_score >= 0.80
    assert report.signal_detection_f1 == 1.0
    assert report.problem_validation_accuracy == 1.0
    assert report.dossier_quality_score >= 0.85
    assert report.evaluation.passed is True
    assert report.evaluation.failed_metrics == []
    assert report.evaluation.missing_metrics == []


def test_discovery_benchmark_fails_on_low_source_quality() -> None:
    samples = [
        DiscoveryBenchmarkSample(
            sample_id="low-src",
            domain="retail",
            source_quality_score=0.40,
            expected_signals=["stockout"],
            detected_signals=["stockout"],
            expected_valid_problem=True,
            predicted_valid_problem=True,
            dossier_completeness=0.95,
            dossier_provenance_coverage=0.95,
        )
    ]
    report = evaluate_discovery_benchmark(samples)
    assert report.passed is False
    assert "discovery.source_quality_score" in report.evaluation.failed_metrics


def test_discovery_benchmark_fails_on_signal_detection_errors() -> None:
    samples = [
        DiscoveryBenchmarkSample(
            sample_id="bad-sig",
            domain="logistics",
            source_quality_score=0.90,
            expected_signals=["delay", "cost_overrun"],
            detected_signals=["unrelated_noise"],
            expected_valid_problem=True,
            predicted_valid_problem=True,
            dossier_completeness=0.95,
            dossier_provenance_coverage=0.95,
        )
    ]
    report = evaluate_discovery_benchmark(samples)
    assert report.passed is False
    assert report.signal_detection_f1 == 0.0
    assert "discovery.signal_detection_f1" in report.evaluation.failed_metrics


def test_discovery_benchmark_fails_on_problem_validation_and_dossier_quality() -> None:
    samples = [
        DiscoveryBenchmarkSample(
            sample_id="bad-val-dossier",
            domain="finance",
            source_quality_score=0.90,
            expected_signals=["fraud_spike"],
            detected_signals=["fraud_spike"],
            expected_valid_problem=False,
            predicted_valid_problem=True,
            dossier_completeness=0.50,
            dossier_provenance_coverage=0.50,
        )
    ]
    report = evaluate_discovery_benchmark(samples)
    assert report.passed is False
    assert report.problem_validation_accuracy == 0.0
    assert report.dossier_quality_score == 0.5
    assert "discovery.problem_validation_accuracy" in report.evaluation.failed_metrics
    assert "discovery.dossier_quality_score" in report.evaluation.failed_metrics


def test_discovery_benchmark_fails_closed_on_empty_samples() -> None:
    report = evaluate_discovery_benchmark([])
    assert report.passed is False
    assert report.sample_count == 0
    assert len(report.evaluation.missing_metrics) == 4
