"""Unit tests for PR 22.1 — Benchmark framework."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from packages.benchmarks import (
    BenchmarkFixture,
    BenchmarkHarness,
    BenchmarkSuite,
    RunHistoryStore,
    ScoringDirection,
    ScoringRule,
)


def _sample_fixtures() -> list[BenchmarkFixture]:
    return [
        BenchmarkFixture(
            fixture_id="fix-01",
            name="Basic accuracy case",
            domain="discovery",
            input_data={"query": "ai foundry"},
            expected_output={"min_accuracy": 0.8},
            tags=["smoke"],
            deterministic_seed=10,
        ),
        BenchmarkFixture(
            fixture_id="fix-02",
            name="Latency bound case",
            domain="engineering",
            input_data={"query": "build pipeline"},
            expected_output={"max_latency": 200.0},
            tags=["perf"],
            deterministic_seed=20,
        ),
    ]


def _sample_rules() -> list[ScoringRule]:
    return [
        ScoringRule(
            metric_id="accuracy",
            name="Accuracy",
            direction=ScoringDirection.HIGHER_IS_BETTER,
            threshold=0.8,
            weight=2.0,
        ),
        ScoringRule(
            metric_id="latency_ms",
            name="Latency",
            direction=ScoringDirection.LOWER_IS_BETTER,
            threshold=250.0,
            weight=1.0,
        ),
    ]


def test_benchmark_harness_reproducible_pass() -> None:
    def evaluator(fixture: BenchmarkFixture, seed: int) -> tuple[dict[str, float], dict | None]:
        rng = random.Random(seed)
        acc = round(0.85 + rng.uniform(0.0, 0.1), 4)
        lat = round(100.0 + rng.uniform(0.0, 50.0), 2)
        return {"accuracy": acc, "latency_ms": lat}, {"seed_used": seed}

    suite = BenchmarkSuite(
        suite_id="suite-repro",
        name="Reproducibility Suite",
        fixtures=_sample_fixtures(),
        scoring_rules=_sample_rules(),
        evaluator=evaluator,
    )
    harness = BenchmarkHarness()
    run1 = harness.run_suite(suite, seed=42, run_id="run-1")
    run2 = harness.run_suite(suite, seed=42, run_id="run-2")

    assert run1.passed is True
    assert run1.aggregate_score == 1.0
    assert run1.results[0].metrics == run2.results[0].metrics
    assert run1.results[1].metrics == run2.results[1].metrics


def test_benchmark_harness_handles_failures_and_exceptions() -> None:
    def evaluator(fixture: BenchmarkFixture, seed: int) -> tuple[dict[str, float], dict | None]:
        if fixture.fixture_id == "fix-01":
            return {"accuracy": 0.5, "latency_ms": 100.0}, None
        raise RuntimeError("simulated evaluator crash")

    suite = BenchmarkSuite(
        suite_id="suite-fail",
        name="Failure Suite",
        fixtures=_sample_fixtures(),
        scoring_rules=_sample_rules(),
        evaluator=evaluator,
    )
    harness = BenchmarkHarness()
    run = harness.run_suite(suite, run_id="run-fail")

    assert run.passed is False
    # fix-01: accuracy failed (weight 2), latency passed (weight 1) -> 1/3
    assert run.results[0].passed is False
    assert run.results[0].score == pytest.approx(1 / 3, rel=1e-4)
    # fix-02: exception -> score 0.0, error recorded
    assert run.results[1].passed is False
    assert run.results[1].score == 0.0
    assert "simulated evaluator crash" in (run.results[1].error or "")


def test_run_history_store_persistence_and_comparison(tmp_path: Path) -> None:
    db_path = tmp_path / "run_history.json"
    store = RunHistoryStore(storage_path=db_path)
    harness = BenchmarkHarness(history_store=store)

    def eval_baseline(fixture: BenchmarkFixture, seed: int) -> tuple[dict[str, float], dict | None]:
        return {"accuracy": 0.9, "latency_ms": 150.0}, None

    def eval_regressed(
        fixture: BenchmarkFixture, seed: int
    ) -> tuple[dict[str, float], dict | None]:
        if fixture.fixture_id == "fix-02":
            return {"accuracy": 0.4, "latency_ms": 500.0}, None
        return {"accuracy": 0.95, "latency_ms": 120.0}, None

    suite_base = BenchmarkSuite(
        suite_id="suite-hist",
        name="History Suite",
        fixtures=_sample_fixtures(),
        scoring_rules=_sample_rules(),
        evaluator=eval_baseline,
    )
    suite_cand = BenchmarkSuite(
        suite_id="suite-hist",
        name="History Suite",
        fixtures=_sample_fixtures(),
        scoring_rules=_sample_rules(),
        evaluator=eval_regressed,
    )

    harness.run_suite(suite_base, run_id="base-1")
    harness.run_suite(suite_cand, run_id="cand-1")

    # Reload from disk to verify persistence
    reloaded = RunHistoryStore(storage_path=db_path)
    runs = reloaded.list_runs(suite_id="suite-hist")
    assert len(runs) == 2

    comparison = reloaded.compare_runs("base-1", "cand-1")
    assert comparison.passed is False
    assert comparison.regressions == ["fix-02"]
    assert comparison.score_delta < 0
