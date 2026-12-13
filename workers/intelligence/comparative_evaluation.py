"""PR 9.4: Comparative evaluation — compare multiple models/pipelines on held-out tasks."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from workers.intelligence.model_evaluation import HeldOutTask, TaskBenchmarkResult


@dataclass(frozen=True)
class ComparativeCandidateSummary:
    """Aggregated benchmark summary for a single candidate."""

    candidate_id: str
    task_count: int
    passed_count: int
    pass_rate: float
    avg_score: float
    avg_latency_ms: float
    total_cost_usd: float
    results: tuple[TaskBenchmarkResult, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "task_count": self.task_count,
            "passed_count": self.passed_count,
            "pass_rate": round(self.pass_rate, 4),
            "avg_score": round(self.avg_score, 4),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "results": [r.to_dict() for r in self.results],
        }


@dataclass(frozen=True)
class ComparativeDelta:
    """Pairwise comparison delta between a candidate and the baseline."""

    baseline_id: str
    challenger_id: str
    pass_rate_delta: float
    avg_score_delta: float
    avg_latency_ms_delta: float
    total_cost_usd_delta: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_id": self.baseline_id,
            "challenger_id": self.challenger_id,
            "pass_rate_delta": round(self.pass_rate_delta, 4),
            "avg_score_delta": round(self.avg_score_delta, 4),
            "avg_latency_ms_delta": round(self.avg_latency_ms_delta, 2),
            "total_cost_usd_delta": round(self.total_cost_usd_delta, 6),
        }


@dataclass(frozen=True)
class ComparativeEvaluationReport:
    """Comparative evaluation report across multiple candidates."""

    winner_id: str
    ranking_policy: str
    summaries: tuple[ComparativeCandidateSummary, ...]
    deltas: tuple[ComparativeDelta, ...]
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "winner_id": self.winner_id,
            "ranking_policy": self.ranking_policy,
            "created_at": self.created_at,
            "summaries": [s.to_dict() for s in self.summaries],
            "deltas": [d.to_dict() for d in self.deltas],
        }


def summarize_candidate(
    candidate_id: str,
    results: Sequence[TaskBenchmarkResult],
) -> ComparativeCandidateSummary:
    """Aggregate task benchmark results for a single candidate."""
    if not candidate_id or not candidate_id.strip():
        raise ValueError("candidate_id must be non-empty.")
    if not results:
        raise ValueError(f"results for candidate '{candidate_id}' must be non-empty.")

    count = len(results)
    passed_count = sum(1 for r in results if r.passed)
    avg_score = sum(r.score for r in results) / count
    avg_latency = sum(r.latency_ms for r in results) / count
    total_cost = sum(r.estimated_cost_usd for r in results)

    return ComparativeCandidateSummary(
        candidate_id=candidate_id,
        task_count=count,
        passed_count=passed_count,
        pass_rate=passed_count / count,
        avg_score=avg_score,
        avg_latency_ms=avg_latency,
        total_cost_usd=total_cost,
        results=tuple(results),
    )


def _rank_key(summary: ComparativeCandidateSummary, policy: str) -> tuple[float, ...]:
    if policy == "accuracy_first":
        return (
            summary.pass_rate,
            summary.avg_score,
            -summary.total_cost_usd,
            -summary.avg_latency_ms,
        )
    if policy == "cost_efficient":
        return (
            -summary.total_cost_usd,
            summary.pass_rate,
            summary.avg_score,
            -summary.avg_latency_ms,
        )
    raise ValueError(f"Unsupported ranking_policy: {policy!r}")


def run_comparative_evaluation(
    tasks: Sequence[HeldOutTask],
    candidates: Mapping[str, Callable[[HeldOutTask], TaskBenchmarkResult]],
    *,
    baseline_id: str | None = None,
    ranking_policy: str = "accuracy_first",
) -> ComparativeEvaluationReport:
    """Run comparative evaluation across multiple candidate evaluators on held-out tasks."""
    if not tasks:
        raise ValueError("tasks must be non-empty.")
    if len(candidates) < 2:
        raise ValueError("candidates must contain at least 2 entries for comparative evaluation.")

    summaries: list[ComparativeCandidateSummary] = []
    for cid, evaluator in candidates.items():
        results = [evaluator(task) for task in tasks]
        summaries.append(summarize_candidate(cid, results))

    ordered_ids = [s.candidate_id for s in summaries]
    effective_baseline = baseline_id or ordered_ids[0]
    baseline_summary = next((s for s in summaries if s.candidate_id == effective_baseline), None)
    if baseline_summary is None:
        raise ValueError(f"baseline_id '{effective_baseline}' not found in candidates.")

    deltas = tuple(
        ComparativeDelta(
            baseline_id=baseline_summary.candidate_id,
            challenger_id=s.candidate_id,
            pass_rate_delta=s.pass_rate - baseline_summary.pass_rate,
            avg_score_delta=s.avg_score - baseline_summary.avg_score,
            avg_latency_ms_delta=s.avg_latency_ms - baseline_summary.avg_latency_ms,
            total_cost_usd_delta=s.total_cost_usd - baseline_summary.total_cost_usd,
        )
        for s in summaries
        if s.candidate_id != baseline_summary.candidate_id
    )

    winner = max(summaries, key=lambda s: _rank_key(s, ranking_policy))
    return ComparativeEvaluationReport(
        winner_id=winner.candidate_id,
        ranking_policy=ranking_policy,
        summaries=tuple(summaries),
        deltas=deltas,
    )
