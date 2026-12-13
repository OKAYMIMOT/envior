"""PR 20.4 — Deterministic-first processing.

Prefer deterministic computation, rules, retrieval, and validation before
invoking model calls, falling back to model execution only when deterministic
handlers cannot resolve the task.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from workers.intelligence.task_classification import TaskClassification, TaskClassifier

DeterministicHandler = Callable[[str, dict[str, Any]], tuple[bool, Any, tuple[str, ...]]]
ModelFallback = Callable[[str, dict[str, Any], TaskClassification], Any]


@dataclass(frozen=True)
class DeterministicRule:
    """A named deterministic processing step evaluated before model calls."""

    name: str
    handler: DeterministicHandler
    priority: int = 100
    description: str = ""


@dataclass(frozen=True)
class DeterministicFirstResult:
    """Outcome of deterministic-first processing."""

    resolved_deterministically: bool
    used_model: bool
    handler_name: str | None
    result: Any
    reasons: tuple[str, ...]
    classification: TaskClassification | None = None


@dataclass
class DeterministicFirstStats:
    """Observability counters for deterministic-first execution."""

    total_requests: int = 0
    deterministic_hits: int = 0
    model_fallbacks: int = 0

    @property
    def deterministic_hit_rate(self) -> float:
        if self.total_requests == 0:
            return 0.0
        return self.deterministic_hits / self.total_requests


class DeterministicFirstProcessor:
    """Execute deterministic rules, retrieval, and validation before model calls."""

    def __init__(
        self,
        rules: list[DeterministicRule] | None = None,
        classifier: TaskClassifier | None = None,
    ) -> None:
        self._rules: list[DeterministicRule] = sorted(
            rules or [], key=lambda r: r.priority
        )
        self._classifier = classifier or TaskClassifier()
        self.stats = DeterministicFirstStats()

    def register_rule(self, rule: DeterministicRule) -> None:
        """Register a deterministic rule and keep rules ordered by priority."""
        self._rules.append(rule)
        self._rules.sort(key=lambda r: r.priority)

    @property
    def rules(self) -> tuple[DeterministicRule, ...]:
        return tuple(self._rules)

    def process(
        self,
        task: str,
        context: dict[str, Any] | None = None,
        *,
        model_fallback: ModelFallback | None = None,
    ) -> DeterministicFirstResult:
        """Try deterministic rules first; invoke model_fallback only if needed."""
        ctx = context or {}
        self.stats.total_requests += 1

        for rule in self._rules:
            matched, output, reasons = rule.handler(task, ctx)
            if matched:
                self.stats.deterministic_hits += 1
                return DeterministicFirstResult(
                    resolved_deterministically=True,
                    used_model=False,
                    handler_name=rule.name,
                    result=output,
                    reasons=tuple(reasons) or (f"Resolved by deterministic rule '{rule.name}'",),
                    classification=None,
                )

        self.stats.model_fallbacks += 1
        classification = self._classifier.classify(task_type=task, prompt=task)
        fallback_output = (
            model_fallback(task, ctx, classification)
            if model_fallback is not None
            else None
        )
        return DeterministicFirstResult(
            resolved_deterministically=False,
            used_model=model_fallback is not None,
            handler_name=None,
            result=fallback_output,
            reasons=("No deterministic rule matched; model fallback required",),
            classification=classification,
        )
