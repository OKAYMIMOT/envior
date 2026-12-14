"""PR 20.3 — Intelligent routing: route tasks using capability, evaluation, policy, latency, and cost."""

from __future__ import annotations

from dataclasses import dataclass, field

from workers.intelligence.model_routing import (
    ALLOWED_PLANNING_MODEL,
    ALLOWED_TASK_MODEL,
    RoutingBudget,
    RoutingTier,
    validate_remote_model,
)


@dataclass(frozen=True)
class TaskProfile:
    """Task requirements used for intelligent model routing."""

    task_type: str
    required_capabilities: tuple[str, ...] = ()
    max_latency_ms: float | None = None
    max_cost_usd: float | None = None
    min_evaluation_score: float = 0.0
    require_local: bool = False
    allow_remote: bool = True


@dataclass(frozen=True)
class ModelCandidate:
    """Candidate model/provider profile with capability, evaluation, latency, and cost metadata."""

    model_id: str
    tier: RoutingTier
    capabilities: frozenset[str] = field(default_factory=frozenset)
    evaluation_score: float = 0.8
    avg_latency_ms: float = 500.0
    cost_per_call_usd: float = 0.0
    is_local: bool = False
    enabled: bool = True


@dataclass(frozen=True)
class RoutingPolicy:
    """Policy constraints and scoring weights for intelligent routing."""

    allow_remote: bool = True
    max_cost_usd: float | None = None
    max_latency_ms: float | None = None
    min_evaluation_score: float = 0.0
    weight_evaluation: float = 0.45
    weight_latency: float = 0.25
    weight_cost: float = 0.30


@dataclass(frozen=True)
class RoutingDecision:
    """Result of an intelligent routing decision."""

    selected_model: str
    tier: RoutingTier
    score: float
    reason: str
    rejected: list[dict[str, str]] = field(default_factory=list)


def default_candidates() -> list[ModelCandidate]:
    """Return default Envior-compliant routing candidates."""
    return [
        ModelCandidate(
            model_id="none",
            tier="deterministic_analysis",
            capabilities=frozenset({"ast_parse", "schema_validate", "lookup", "search"}),
            evaluation_score=1.0,
            avg_latency_ms=5.0,
            cost_per_call_usd=0.0,
            is_local=True,
        ),
        ModelCandidate(
            model_id="local-ollama",
            tier="local_intelligence",
            capabilities=frozenset({"classification", "summarization", "extraction", "coding"}),
            evaluation_score=0.78,
            avg_latency_ms=250.0,
            cost_per_call_usd=0.0,
            is_local=True,
        ),
        ModelCandidate(
            model_id=ALLOWED_TASK_MODEL,
            tier="advanced_reasoning",
            capabilities=frozenset(
                {"coding", "extraction", "classification", "summarization", "reasoning"}
            ),
            evaluation_score=0.90,
            avg_latency_ms=650.0,
            cost_per_call_usd=0.002,
            is_local=False,
        ),
        ModelCandidate(
            model_id=ALLOWED_PLANNING_MODEL,
            tier="advanced_reasoning",
            capabilities=frozenset({"planning", "architecture", "reasoning", "coding", "vision"}),
            evaluation_score=0.95,
            avg_latency_ms=900.0,
            cost_per_call_usd=0.005,
            is_local=False,
        ),
    ]


@dataclass
class IntelligentRouter:
    """Routes tasks using capability, evaluation, policy, latency, and cost."""

    candidates: list[ModelCandidate] = field(default_factory=default_candidates)
    policy: RoutingPolicy = field(default_factory=RoutingPolicy)
    budget: RoutingBudget = field(default_factory=RoutingBudget)

    def _effective_limit(self, a: float | None, b: float | None) -> float | None:
        if a is not None and b is not None:
            return min(a, b)
        return a if a is not None else b

    def _check_candidate(self, candidate: ModelCandidate, task: TaskProfile) -> str | None:
        if not candidate.enabled:
            return "disabled"
        if task.require_local and not candidate.is_local:
            return "local_required"
        if not candidate.is_local and (not self.policy.allow_remote or not task.allow_remote):
            return "remote_disallowed"
        if not candidate.is_local and candidate.tier == "advanced_reasoning":
            try:
                validate_remote_model(candidate.model_id)
            except ValueError:
                return "disallowed_remote_model"

        missing_caps = set(task.required_capabilities) - set(candidate.capabilities)
        if missing_caps:
            return f"missing_capabilities:{','.join(sorted(missing_caps))}"

        min_eval = max(task.min_evaluation_score, self.policy.min_evaluation_score)
        if candidate.evaluation_score < min_eval:
            return f"evaluation_below_min:{candidate.evaluation_score}<{min_eval}"

        max_latency = self._effective_limit(task.max_latency_ms, self.policy.max_latency_ms)
        if max_latency is not None and candidate.avg_latency_ms > max_latency:
            return f"latency_exceeded:{candidate.avg_latency_ms}>{max_latency}"

        max_cost = self._effective_limit(task.max_cost_usd, self.policy.max_cost_usd)
        if max_cost is not None and candidate.cost_per_call_usd > max_cost:
            return f"cost_exceeded:{candidate.cost_per_call_usd}>{max_cost}"

        remaining_budget = self.budget.max_cost_usd - self.budget.cost_used_usd
        if candidate.cost_per_call_usd > remaining_budget:
            return "budget_exhausted"

        return None

    def _score_candidate(
        self,
        candidate: ModelCandidate,
        max_latency: float,
        max_cost: float,
    ) -> float:
        eval_score = max(0.0, min(1.0, candidate.evaluation_score))
        latency_score = 1.0 - (candidate.avg_latency_ms / max_latency) if max_latency > 0 else 1.0
        cost_score = 1.0 - (candidate.cost_per_call_usd / max_cost) if max_cost > 0 else 1.0
        total = (
            self.policy.weight_evaluation * eval_score
            + self.policy.weight_latency * max(0.0, latency_score)
            + self.policy.weight_cost * max(0.0, cost_score)
        )
        return round(total, 4)

    def select(self, task: TaskProfile) -> RoutingDecision:
        """Select the best candidate model for the given task profile."""
        eligible: list[ModelCandidate] = []
        rejected: list[dict[str, str]] = []

        for candidate in self.candidates:
            rejection = self._check_candidate(candidate, task)
            if rejection is not None:
                rejected.append({"model_id": candidate.model_id, "reason": rejection})
            else:
                eligible.append(candidate)

        if not eligible:
            raise ValueError(
                f"No eligible model found for task '{task.task_type}'. Rejected: {rejected}"
            )

        max_latency = max((c.avg_latency_ms for c in eligible), default=1.0) or 1.0
        max_cost = max((c.cost_per_call_usd for c in eligible), default=0.0)

        scored = sorted(
            eligible,
            key=lambda c: (
                -self._score_candidate(c, max_latency, max_cost),
                c.cost_per_call_usd,
                c.avg_latency_ms,
                c.model_id,
            ),
        )
        best = scored[0]
        best_score = self._score_candidate(best, max_latency, max_cost)
        return RoutingDecision(
            selected_model=best.model_id,
            tier=best.tier,
            score=best_score,
            reason=(
                f"Selected {best.model_id} (tier={best.tier}, eval={best.evaluation_score}, "
                f"latency={best.avg_latency_ms}ms, cost=${best.cost_per_call_usd})"
            ),
            rejected=rejected,
        )
