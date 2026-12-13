"""Unit tests for PR 9.4 — Comparative evaluation."""

from __future__ import annotations

import pytest

from workers.intelligence.comparative_evaluation import (
    run_comparative_evaluation,
    summarize_candidate,
)
from workers.intelligence.model_evaluation import HeldOutTask, TaskBenchmarkResult


def _make_tasks() -> list[HeldOutTask]:
    return [
        HeldOutTask(task_id="t1", category="code", prompt="Implement health check"),
        HeldOutTask(task_id="t2", category="test", prompt="Write unit test"),
    ]


def test_comparative_evaluation_accuracy_first_selects_higher_pass_rate() -> None:
    tasks = _make_tasks()

    def local_eval(task: HeldOutTask) -> TaskBenchmarkResult:
        passed = task.task_id == "t1"
        return TaskBenchmarkResult(
            task_id=task.task_id,
            provider="ollama",
            model_id="qwen2.5-coder:7b",
            passed=passed,
            score=1.0 if passed else 0.4,
            latency_ms=120.0,
            estimated_cost_usd=0.0,
        )

    def remote_eval(task: HeldOutTask) -> TaskBenchmarkResult:
        return TaskBenchmarkResult(
            task_id=task.task_id,
            provider="gemini",
            model_id="gemini-hydrogen-low",
            passed=True,
            score=0.95,
            latency_ms=300.0,
            estimated_cost_usd=0.002,
        )

    report = run_comparative_evaluation(
        tasks,
        {"local": local_eval, "remote": remote_eval},
        baseline_id="local",
        ranking_policy="accuracy_first",
    )

    assert report.winner_id == "remote"
    assert len(report.summaries) == 2
    assert len(report.deltas) == 1
    delta = report.deltas[0]
    assert delta.baseline_id == "local"
    assert delta.challenger_id == "remote"
    assert delta.pass_rate_delta == pytest.approx(0.5)
    assert delta.total_cost_usd_delta == pytest.approx(0.004)
    serialized = report.to_dict()
    assert serialized["winner_id"] == "remote"
    assert len(serialized["deltas"]) == 1


def test_comparative_evaluation_cost_efficient_prefers_zero_cost() -> None:
    tasks = _make_tasks()

    def local_eval(task: HeldOutTask) -> TaskBenchmarkResult:
        return TaskBenchmarkResult(
            task_id=task.task_id,
            provider="ollama",
            model_id="qwen2.5-coder:7b",
            passed=True,
            score=0.9,
            latency_ms=150.0,
            estimated_cost_usd=0.0,
        )

    def remote_eval(task: HeldOutTask) -> TaskBenchmarkResult:
        return TaskBenchmarkResult(
            task_id=task.task_id,
            provider="gemini",
            model_id="gemini-hydrogen-low",
            passed=True,
            score=0.98,
            latency_ms=250.0,
            estimated_cost_usd=0.003,
        )

    report = run_comparative_evaluation(
        tasks,
        {"local": local_eval, "remote": remote_eval},
        ranking_policy="cost_efficient",
    )
    assert report.winner_id == "local"


def test_comparative_evaluation_validation_errors() -> None:
    tasks = _make_tasks()
    with pytest.raises(ValueError, match="tasks must be non-empty"):
        run_comparative_evaluation([], {"a": lambda t: t, "b": lambda t: t})  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="at least 2"):
        run_comparative_evaluation(tasks, {"only_one": lambda t: t})  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="candidate_id must be non-empty"):
        summarize_candidate("", [])
