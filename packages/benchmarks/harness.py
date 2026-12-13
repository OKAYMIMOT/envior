"""Reproducible evaluation harness, scoring, and run history store (PR 22.1)."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.benchmarks.models import (
    BenchmarkCaseResult,
    BenchmarkFixture,
    BenchmarkRun,
    RunComparison,
    ScoringRule,
)

FixtureEvaluator = Callable[[BenchmarkFixture, int], tuple[dict[str, float], dict[str, Any] | None]]


@dataclass
class BenchmarkSuite:
    """A collection of fixtures, scoring rules, and an evaluator function."""

    suite_id: str
    name: str
    fixtures: list[BenchmarkFixture]
    scoring_rules: list[ScoringRule]
    evaluator: FixtureEvaluator
    metadata: dict[str, Any] = field(default_factory=dict)


class RunHistoryStore:
    """In-memory and optional JSON-file-backed store for benchmark run history."""

    def __init__(self, storage_path: Path | None = None) -> None:
        self._storage_path = storage_path
        self._runs: dict[str, BenchmarkRun] = {}
        if self._storage_path is not None and self._storage_path.exists():
            self._load()

    def _load(self) -> None:
        assert self._storage_path is not None
        raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
        for item in raw:
            run = BenchmarkRun.model_validate(item)
            self._runs[run.run_id] = run

    def _persist(self) -> None:
        if self._storage_path is None:
            return
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [r.model_dump(mode="json") for r in self._runs.values()]
        self._storage_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def save_run(self, run: BenchmarkRun) -> BenchmarkRun:
        """Persist a benchmark run."""
        self._runs[run.run_id] = run
        self._persist()
        return run

    def get_run(self, run_id: str) -> BenchmarkRun | None:
        """Retrieve a benchmark run by ID."""
        return self._runs.get(run_id)

    def list_runs(self, suite_id: str | None = None) -> list[BenchmarkRun]:
        """List all runs, optionally filtered by suite_id, ordered by started_at."""
        runs = list(self._runs.values())
        if suite_id is not None:
            runs = [r for r in runs if r.suite_id == suite_id]
        return sorted(runs, key=lambda r: r.started_at)

    def compare_runs(self, baseline_run_id: str, candidate_run_id: str) -> RunComparison:
        """Compare a candidate run against a baseline run to detect regressions."""
        baseline = self.get_run(baseline_run_id)
        candidate = self.get_run(candidate_run_id)
        if baseline is None:
            raise KeyError(f"Baseline run '{baseline_run_id}' not found.")
        if candidate is None:
            raise KeyError(f"Candidate run '{candidate_run_id}' not found.")

        baseline_by_id = {r.fixture_id: r for r in baseline.results}
        regressions: list[str] = []
        improvements: list[str] = []

        for cand_res in candidate.results:
            base_res = baseline_by_id.get(cand_res.fixture_id)
            if base_res is None:
                continue
            if base_res.passed and not cand_res.passed:
                regressions.append(cand_res.fixture_id)
            elif not base_res.passed and cand_res.passed:
                improvements.append(cand_res.fixture_id)

        score_delta = round(candidate.aggregate_score - baseline.aggregate_score, 6)
        return RunComparison(
            baseline_run_id=baseline_run_id,
            candidate_run_id=candidate_run_id,
            score_delta=score_delta,
            regressions=regressions,
            improvements=improvements,
            passed=len(regressions) == 0 and candidate.passed,
        )


def score_metrics(metrics: dict[str, float], rules: list[ScoringRule]) -> tuple[bool, float]:
    """Score observed metrics against scoring rules, returning (all_passed, weighted_score)."""
    if not rules:
        return True, 1.0

    total_weight = sum(r.weight for r in rules)
    weighted_sum = 0.0
    all_passed = True

    for rule in rules:
        if rule.metric_id not in metrics:
            all_passed = False
            continue
        observed = metrics[rule.metric_id]
        met = rule.is_met(observed)
        if not met:
            all_passed = False
        weighted_sum += rule.weight * (1.0 if met else 0.0)

    score = round(weighted_sum / total_weight, 6) if total_weight > 0 else 0.0
    return all_passed, score


class BenchmarkHarness:
    """Reproducible evaluation harness that executes suites and records run history."""

    def __init__(self, history_store: RunHistoryStore | None = None) -> None:
        self.history_store = history_store or RunHistoryStore()

    def run_suite(
        self,
        suite: BenchmarkSuite,
        *,
        seed: int = 42,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> BenchmarkRun:
        """Execute all fixtures in a suite deterministically and record the run."""
        started_at = datetime.now(UTC)
        results: list[BenchmarkCaseResult] = []

        for fixture in suite.fixtures:
            case_seed = seed + fixture.deterministic_seed
            t0 = time.perf_counter()
            try:
                metrics, raw_output = suite.evaluator(fixture, case_seed)
                passed, score = score_metrics(metrics, suite.scoring_rules)
                duration_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                results.append(
                    BenchmarkCaseResult(
                        fixture_id=fixture.fixture_id,
                        passed=passed,
                        score=score,
                        metrics=metrics,
                        duration_ms=duration_ms,
                        raw_output=raw_output,
                    )
                )
            except Exception as exc:
                duration_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                results.append(
                    BenchmarkCaseResult(
                        fixture_id=fixture.fixture_id,
                        passed=False,
                        score=0.0,
                        metrics={},
                        duration_ms=duration_ms,
                        error=str(exc),
                    )
                )

        finished_at = datetime.now(UTC)
        aggregate_score = (
            round(sum(r.score for r in results) / len(results), 6) if results else 0.0
        )
        suite_passed = bool(results) and all(r.passed for r in results)

        run = BenchmarkRun(
            run_id=run_id or f"run-{uuid.uuid4().hex[:12]}",
            suite_id=suite.suite_id,
            suite_name=suite.name,
            started_at=started_at,
            finished_at=finished_at,
            deterministic_seed=seed,
            results=results,
            aggregate_score=aggregate_score,
            passed=suite_passed,
            metadata={**suite.metadata, **(metadata or {})},
        )
        return self.history_store.save_run(run)
