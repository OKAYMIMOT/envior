"""Unit tests for PR 20.6: Model evaluation."""

from __future__ import annotations

import pytest

from workers.intelligence.model_evaluation import (
    HeldOutTask,
    ModelEvaluator,
    default_keyword_scorer,
)
from workers.intelligence.model_registry import ModelCostMetadata, ModelEntry


def _make_entry(
    provider: str,
    model_id: str,
    *,
    input_cost: float = 0.001,
    output_cost: float = 0.002,
    available: bool = True,
) -> ModelEntry:
    return ModelEntry(
        provider=provider,
        model_id=model_id,
        capabilities=frozenset({"coding", "reasoning"}),
        context_limit=32768,
        cost=ModelCostMetadata(
            input_cost_per_1k_usd=input_cost,
            output_cost_per_1k_usd=output_cost,
        ),
        available=available,
    )


def test_held_out_task_validation() -> None:
    with pytest.raises(ValueError, match="task_id"):
        HeldOutTask(task_id="", category="code", prompt="hello")
    with pytest.raises(ValueError, match="category"):
        HeldOutTask(task_id="t1", category=" ", prompt="hello")
    with pytest.raises(ValueError, match="prompt"):
        HeldOutTask(task_id="t1", category="code", prompt="")
    with pytest.raises(ValueError, match="weight"):
        HeldOutTask(task_id="t1", category="code", prompt="hello", weight=0)


def test_default_keyword_scorer() -> None:
    task = HeldOutTask(
        task_id="t1",
        category="code",
        prompt="Write a function",
        expected_keywords=("def", "return"),
    )
    passed, score, details = default_keyword_scorer(task, "def foo(): return 1")
    assert passed is True
    assert score == 1.0
    assert details["missing_keywords"] == []

    passed2, score2, details2 = default_keyword_scorer(task, "def foo(): pass")
    assert passed2 is False
    assert score2 == 0.5
    assert details2["missing_keywords"] == ["return"]

    no_kw_task = HeldOutTask(task_id="t2", category="qa", prompt="Say hi")
    passed3, score3, _ = default_keyword_scorer(no_kw_task, "hi")
    assert passed3 is True
    assert score3 == 1.0


def test_evaluate_model_metrics_and_latency_guard() -> None:
    entry = _make_entry("google", "gemini-hydrogen-low", input_cost=0.01, output_cost=0.02)
    tasks = [
        HeldOutTask(
            task_id="t1",
            category="code",
            prompt="p1",
            expected_keywords=("ok",),
            weight=2.0,
            max_latency_ms=100.0,
        ),
        HeldOutTask(
            task_id="t2",
            category="code",
            prompt="p2",
            expected_keywords=("ok",),
            weight=1.0,
            max_latency_ms=50.0,
        ),
    ]

    def runner(_entry: ModelEntry, task: HeldOutTask) -> tuple[str, int, int, float]:
        if task.task_id == "t1":
            return "ok", 1000, 500, 80.0
        return "ok", 500, 500, 120.0  # exceeds max_latency_ms=50.0

    evaluator = ModelEvaluator(runner=runner)
    summary = evaluator.evaluate_model(entry, tasks)

    assert summary.total_tasks == 2
    assert summary.passed_tasks == 1
    assert summary.pass_rate == 0.5
    assert summary.avg_score == 1.0
    assert summary.avg_latency_ms == 100.0
    assert summary.total_cost_usd == pytest.approx(0.035)
    assert summary.task_results[1].details["latency_exceeded"] is True


def test_evaluate_model_handles_runner_exception() -> None:
    entry = _make_entry("local", "ollama-qwen")
    tasks = [HeldOutTask(task_id="t1", category="code", prompt="p1")]

    def failing_runner(_entry: ModelEntry, _task: HeldOutTask) -> tuple[str, int, int, float]:
        raise RuntimeError("timeout")

    summary = ModelEvaluator(runner=failing_runner).evaluate_model(entry, tasks)
    assert summary.passed_tasks == 0
    assert summary.avg_score == 0.0
    assert summary.task_results[0].error == "timeout"


def test_benchmark_providers_ranks_by_empirical_performance() -> None:
    cheapest = _make_entry("local", "cheap-model", input_cost=0.0, output_cost=0.0)
    strongest = _make_entry("google", "gemini-neon-low", input_cost=0.05, output_cost=0.10)
    unavailable = _make_entry("other", "offline-model", available=False)

    tasks = [
        HeldOutTask(
            task_id="t1",
            category="reasoning",
            prompt="solve",
            expected_keywords=("alpha", "beta"),
        )
    ]

    def runner(entry: ModelEntry, _task: HeldOutTask) -> tuple[str, int, int, float]:
        if entry.model_id == "cheap-model":
            return "alpha", 100, 50, 10.0  # 0.5 score
        return "alpha beta", 100, 50, 50.0  # 1.0 score

    report = ModelEvaluator(runner=runner).benchmark_providers(
        [cheapest, strongest, unavailable],
        tasks,
        suite_name="pr-20-6-suite",
    )

    assert len(report.summaries) == 2
    assert report.recommended is not None
    assert report.recommended["model_id"] == "gemini-neon-low"
    assert "empirical held-out benchmark" in report.recommended["reason"]

    payload = report.to_dict()
    assert payload["suite_name"] == "pr-20-6-suite"
    assert len(payload["summaries"]) == 2
