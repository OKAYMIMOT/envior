"""Unit tests for PR 16.7 — Continuous improvement evaluation."""

import pytest

from packages.discovery_memory.improvement_evaluation import (
    BenchmarkEvidence,
    BenchmarkMetric,
    ContinuousImprovementEvaluator,
    EvaluationVerdict,
)


def test_evaluate_clear_improvement_with_lower_is_better_metric():
    evaluator = ContinuousImprovementEvaluator()
    evidence = BenchmarkEvidence(
        benchmark_id="bench-1",
        suite_name="code-repair-suite",
        before_run_id="run-before-1",
        after_run_id="run-after-1",
        sample_size=50,
        metrics=(
            BenchmarkMetric(
                name="pass_rate",
                before_value=0.72,
                after_value=0.86,
                higher_is_better=True,
                min_improvement_threshold=0.02,
            ),
            BenchmarkMetric(
                name="median_latency_ms",
                before_value=420.0,
                after_value=310.0,
                higher_is_better=False,
                unit="ms",
                min_improvement_threshold=10.0,
            ),
        ),
    )

    claim = evaluator.evaluate("claim-1", ["mem-1", "mem-2"], evidence)

    assert claim.verdict == EvaluationVerdict.IMPROVED
    assert claim.improved_metrics == ("pass_rate", "median_latency_ms")
    assert claim.regressed_metrics == ()
    assert claim.regression_accounted is True
    assert evaluator.require_valid_improvement_claim(claim) is True
    assert len(evaluator.list_evaluations()) == 1


def test_evaluate_accounts_for_regression_in_mixed_results():
    evaluator = ContinuousImprovementEvaluator()
    evidence = BenchmarkEvidence(
        benchmark_id="bench-2",
        suite_name="retrieval-suite",
        before_run_id="run-before-2",
        after_run_id="run-after-2",
        sample_size=30,
        metrics=(
            BenchmarkMetric(
                name="accuracy",
                before_value=0.70,
                after_value=0.85,
                higher_is_better=True,
            ),
            BenchmarkMetric(
                name="token_cost",
                before_value=1000.0,
                after_value=1450.0,
                higher_is_better=False,
                max_regression_tolerance=100.0,
            ),
        ),
    )

    claim = evaluator.evaluate("claim-2", ["mem-3"], evidence)

    assert claim.verdict == EvaluationVerdict.MIXED
    assert claim.improved_metrics == ("accuracy",)
    assert claim.regressed_metrics == ("token_cost",)
    assert claim.regression_accounted is True
    with pytest.raises(ValueError, match="not an accepted improvement"):
        evaluator.require_valid_improvement_claim(claim)


def test_evaluate_pure_regression():
    evaluator = ContinuousImprovementEvaluator()
    evidence = BenchmarkEvidence(
        benchmark_id="bench-3",
        suite_name="build-suite",
        before_run_id="run-before-3",
        after_run_id="run-after-3",
        sample_size=20,
        metrics=(
            BenchmarkMetric(
                name="pass_rate",
                before_value=0.90,
                after_value=0.75,
                higher_is_better=True,
            ),
        ),
    )

    claim = evaluator.evaluate("claim-3", ["mem-4"], evidence)

    assert claim.verdict == EvaluationVerdict.REGRESSED
    assert claim.regressed_metrics == ("pass_rate",)
    with pytest.raises(ValueError):
        evaluator.require_valid_improvement_claim(claim)


def test_evaluate_no_significant_change():
    evaluator = ContinuousImprovementEvaluator()
    evidence = BenchmarkEvidence(
        benchmark_id="bench-4",
        suite_name="stability-suite",
        before_run_id="run-before-4",
        after_run_id="run-after-4",
        sample_size=40,
        metrics=(
            BenchmarkMetric(
                name="pass_rate",
                before_value=0.80,
                after_value=0.805,
                higher_is_better=True,
                min_improvement_threshold=0.02,
                max_regression_tolerance=0.02,
            ),
        ),
    )

    claim = evaluator.evaluate("claim-4", ["mem-5"], evidence)

    assert claim.verdict == EvaluationVerdict.NO_SIGNIFICANT_CHANGE
    assert claim.unchanged_metrics == ("pass_rate",)
    with pytest.raises(ValueError):
        evaluator.require_valid_improvement_claim(claim)


def test_requires_valid_benchmark_evidence():
    evaluator = ContinuousImprovementEvaluator()
    bad_evidence = BenchmarkEvidence(
        benchmark_id="bench-bad",
        suite_name="empty-suite",
        before_run_id="run-1",
        after_run_id="run-2",
        sample_size=0,
        metrics=(),
    )

    with pytest.raises(ValueError):
        evaluator.evaluate("claim-bad", ["mem-1"], bad_evidence)
