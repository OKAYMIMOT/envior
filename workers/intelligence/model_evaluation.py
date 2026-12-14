"""PR 20.6: Model evaluation — benchmark providers on representative held-out tasks."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from workers.intelligence.model_registry import ModelEntry


@dataclass(frozen=True)
class HeldOutTask:
    """A representative held-out task used to benchmark model providers."""

    task_id: str
    category: str
    prompt: str
    expected_keywords: tuple[str, ...] = ()
    weight: float = 1.0
    max_latency_ms: float | None = None

    def __post_init__(self) -> None:
        if not self.task_id or not self.task_id.strip():
            raise ValueError("task_id must be non-empty.")
        if not self.category or not self.category.strip():
            raise ValueError("category must be non-empty.")
        if not self.prompt or not self.prompt.strip():
            raise ValueError("prompt must be non-empty.")
        if self.weight <= 0:
            raise ValueError("weight must be positive.")


@dataclass(frozen=True)
class TaskBenchmarkResult:
    """Result of running a single held-out task against a provider/model."""

    task_id: str
    provider: str
    model_id: str
    passed: bool
    score: float
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    error: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "provider": self.provider,
            "model_id": self.model_id,
            "passed": self.passed,
            "score": round(self.score, 4),
            "latency_ms": round(self.latency_ms, 2),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "error": self.error,
            "details": dict(self.details),
        }


@dataclass(frozen=True)
class ProviderEvaluationSummary:
    """Aggregated benchmark metrics for a single provider/model across held-out tasks."""

    provider: str
    model_id: str
    total_tasks: int
    passed_tasks: int
    pass_rate: float
    avg_score: float
    avg_latency_ms: float
    total_cost_usd: float
    task_results: tuple[TaskBenchmarkResult, ...]
    evaluated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model_id": self.model_id,
            "total_tasks": self.total_tasks,
            "passed_tasks": self.passed_tasks,
            "pass_rate": round(self.pass_rate, 4),
            "avg_score": round(self.avg_score, 4),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "evaluated_at": self.evaluated_at,
            "task_results": [r.to_dict() for r in self.task_results],
        }


@dataclass(frozen=True)
class EvaluationReport:
    """Full benchmark comparison report across multiple providers/models."""

    suite_name: str
    summaries: tuple[ProviderEvaluationSummary, ...]
    recommended: dict[str, Any] | None
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "suite_name": self.suite_name,
            "created_at": self.created_at,
            "recommended": dict(self.recommended) if self.recommended else None,
            "summaries": [s.to_dict() for s in self.summaries],
        }


RunnerFn = Callable[[ModelEntry, HeldOutTask], tuple[str, int, int, float]]
ScorerFn = Callable[[HeldOutTask, str], tuple[bool, float, dict[str, Any]]]


def default_keyword_scorer(task: HeldOutTask, output: str) -> tuple[bool, float, dict[str, Any]]:
    """Score output by checking presence of expected keywords (case-insensitive)."""
    if not task.expected_keywords:
        passed = bool(output and output.strip())
        return passed, 1.0 if passed else 0.0, {"matched_keywords": []}

    lowered = output.lower()
    matched = [kw for kw in task.expected_keywords if kw.lower() in lowered]
    score = len(matched) / len(task.expected_keywords)
    passed = score >= 1.0
    return (
        passed,
        score,
        {
            "matched_keywords": matched,
            "missing_keywords": [kw for kw in task.expected_keywords if kw.lower() not in lowered],
        },
    )


class ModelEvaluator:
    """Benchmarks registered models on representative held-out tasks."""

    def __init__(
        self,
        runner: RunnerFn | None = None,
        scorer: ScorerFn | None = None,
    ) -> None:
        self._runner = runner
        self._scorer = scorer or default_keyword_scorer

    def evaluate_model(
        self,
        entry: ModelEntry,
        tasks: Sequence[HeldOutTask],
        runner: RunnerFn | None = None,
        scorer: ScorerFn | None = None,
    ) -> ProviderEvaluationSummary:
        """Run all held-out tasks against a single ModelEntry and aggregate metrics."""
        if not tasks:
            raise ValueError("tasks must be non-empty.")

        active_runner = runner or self._runner
        if active_runner is None:
            raise ValueError("A runner callable must be provided.")
        active_scorer = scorer or self._scorer

        results: list[TaskBenchmarkResult] = []
        weighted_score_sum = 0.0
        weight_sum = 0.0

        for task in tasks:
            try:
                output, in_tok, out_tok, latency_ms = active_runner(entry, task)
                passed, raw_score, details = active_scorer(task, output)
                if task.max_latency_ms is not None and latency_ms > task.max_latency_ms:
                    passed = False
                    details = {**details, "latency_exceeded": True}
                cost = entry.cost.estimate_cost(in_tok, out_tok)
                res = TaskBenchmarkResult(
                    task_id=task.task_id,
                    provider=entry.provider,
                    model_id=entry.model_id,
                    passed=passed,
                    score=max(0.0, min(1.0, raw_score)),
                    latency_ms=latency_ms,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    estimated_cost_usd=cost,
                    details=details,
                )
            except Exception as exc:  # noqa: BLE001
                res = TaskBenchmarkResult(
                    task_id=task.task_id,
                    provider=entry.provider,
                    model_id=entry.model_id,
                    passed=False,
                    score=0.0,
                    latency_ms=0.0,
                    error=str(exc),
                )
            results.append(res)
            weighted_score_sum += res.score * task.weight
            weight_sum += task.weight

        total = len(results)
        passed_count = sum(1 for r in results if r.passed)
        avg_score = weighted_score_sum / weight_sum if weight_sum > 0 else 0.0
        avg_latency = sum(r.latency_ms for r in results) / total
        total_cost = sum(r.estimated_cost_usd for r in results)

        return ProviderEvaluationSummary(
            provider=entry.provider,
            model_id=entry.model_id,
            total_tasks=total,
            passed_tasks=passed_count,
            pass_rate=passed_count / total,
            avg_score=avg_score,
            avg_latency_ms=avg_latency,
            total_cost_usd=total_cost,
            task_results=tuple(results),
            evaluated_at=datetime.now(UTC).isoformat(),
        )

    def benchmark_providers(
        self,
        entries: Sequence[ModelEntry],
        tasks: Sequence[HeldOutTask],
        suite_name: str = "held-out-benchmark",
        runner: RunnerFn | None = None,
        scorer: ScorerFn | None = None,
    ) -> EvaluationReport:
        """Benchmark multiple available models and produce an inspectable report."""
        available_entries = [e for e in entries if e.available]
        if not available_entries:
            raise ValueError("At least one available ModelEntry is required.")

        summaries = [
            self.evaluate_model(e, tasks, runner=runner, scorer=scorer) for e in available_entries
        ]

        # Rank by empirical held-out performance (avg_score, pass_rate),
        # breaking ties by lower cost and lower latency.
        ranked = sorted(
            summaries,
            key=lambda s: (-s.avg_score, -s.pass_rate, s.total_cost_usd, s.avg_latency_ms),
        )
        best = ranked[0]
        recommended = {
            "provider": best.provider,
            "model_id": best.model_id,
            "avg_score": round(best.avg_score, 4),
            "pass_rate": round(best.pass_rate, 4),
            "total_cost_usd": round(best.total_cost_usd, 6),
            "avg_latency_ms": round(best.avg_latency_ms, 2),
            "reason": (
                f"Selected by empirical held-out benchmark "
                f"(avg_score={best.avg_score:.4f}, pass_rate={best.pass_rate:.4f})."
            ),
        }

        return EvaluationReport(
            suite_name=suite_name,
            summaries=tuple(ranked),
            recommended=recommended,
            created_at=datetime.now(UTC).isoformat(),
        )
