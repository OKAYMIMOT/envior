"""Unit tests for PR 20.3 — Intelligent routing."""

from __future__ import annotations

import pytest

from workers.intelligence.intelligent_routing import (
    IntelligentRouter,
    ModelCandidate,
    RoutingPolicy,
    TaskProfile,
    default_candidates,
)
from workers.intelligence.model_routing import (
    ALLOWED_PLANNING_MODEL,
    ALLOWED_TASK_MODEL,
    RoutingBudget,
)


def test_selects_deterministic_for_ast_parse() -> None:
    router = IntelligentRouter()
    decision = router.select(
        TaskProfile(task_type="ast_parse", required_capabilities=("ast_parse",))
    )
    assert decision.selected_model == "none"
    assert decision.tier == "deterministic_analysis"


def test_selects_planning_model_for_vision_and_architecture() -> None:
    router = IntelligentRouter()
    decision = router.select(
        TaskProfile(task_type="architecture", required_capabilities=("architecture", "vision"))
    )
    assert decision.selected_model == ALLOWED_PLANNING_MODEL
    assert decision.tier == "advanced_reasoning"


def test_respects_require_local_and_allow_remote_policy() -> None:
    router = IntelligentRouter(policy=RoutingPolicy(allow_remote=False))
    decision = router.select(TaskProfile(task_type="coding", required_capabilities=("coding",)))
    assert decision.selected_model == "local-ollama"
    assert decision.tier == "local_intelligence"

    router_local = IntelligentRouter()
    decision_local = router_local.select(
        TaskProfile(task_type="coding", required_capabilities=("coding",), require_local=True)
    )
    assert decision_local.selected_model == "local-ollama"


def test_rejects_disallowed_remote_model() -> None:
    candidates = [
        ModelCandidate(
            model_id="gpt-4o",
            tier="advanced_reasoning",
            capabilities=frozenset({"coding"}),
            evaluation_score=0.99,
            avg_latency_ms=200.0,
            cost_per_call_usd=0.01,
            is_local=False,
        ),
        *default_candidates(),
    ]
    router = IntelligentRouter(candidates=candidates)
    decision = router.select(TaskProfile(task_type="coding", required_capabilities=("coding",)))
    assert decision.selected_model in {"local-ollama", ALLOWED_TASK_MODEL, ALLOWED_PLANNING_MODEL}
    assert any(
        r["model_id"] == "gpt-4o" and r["reason"] == "disallowed_remote_model"
        for r in decision.rejected
    )


def test_filters_by_evaluation_latency_and_cost() -> None:
    router = IntelligentRouter()
    decision = router.select(
        TaskProfile(
            task_type="coding",
            required_capabilities=("coding",),
            min_evaluation_score=0.85,
            max_latency_ms=700.0,
            max_cost_usd=0.003,
        )
    )
    assert decision.selected_model == ALLOWED_TASK_MODEL


def test_budget_exhaustion_blocks_paid_models() -> None:
    router = IntelligentRouter(budget=RoutingBudget(max_cost_usd=0.001, cost_used_usd=0.001))
    decision = router.select(TaskProfile(task_type="coding", required_capabilities=("coding",)))
    assert decision.selected_model == "local-ollama"
    assert any(r["reason"] == "budget_exhausted" for r in decision.rejected)


def test_raises_when_no_candidate_eligible() -> None:
    router = IntelligentRouter()
    with pytest.raises(ValueError, match="No eligible model found"):
        router.select(
            TaskProfile(
                task_type="quantum_sim",
                required_capabilities=("quantum_sim",),
            )
        )
