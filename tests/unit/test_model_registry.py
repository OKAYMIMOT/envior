"""Unit tests for PR 20.1 — Model registry."""

from __future__ import annotations

import pytest

from workers.intelligence.model_registry import (
    ModelCostMetadata,
    ModelEntry,
    ModelRegistry,
    build_default_model_registry,
)
from workers.intelligence.model_routing import ALLOWED_PLANNING_MODEL, ALLOWED_TASK_MODEL


def test_default_registry_populates_approved_models() -> None:
    registry = build_default_model_registry()
    assert registry.list_providers() == ["google", "ollama"]

    planning = registry.get("google", ALLOWED_PLANNING_MODEL)
    assert planning is not None
    assert "planning" in planning.capabilities
    assert planning.context_limit == 1_000_000
    assert planning.available is True
    assert planning.is_local is False

    task = registry.get("google", ALLOWED_TASK_MODEL)
    assert task is not None
    assert "coding" in task.capabilities

    local = registry.get("ollama", "qwen2.5-coder:7b")
    assert local is not None
    assert local.is_local is True
    assert local.cost.estimate_cost(1000, 1000) == 0.0


def test_register_enforces_remote_model_policy() -> None:
    registry = ModelRegistry()
    with pytest.raises(ValueError, match="not allowed"):
        registry.register(
            ModelEntry(
                provider="openai",
                model_id="gpt-4o",
                capabilities=frozenset({"reasoning"}),
                context_limit=128_000,
                is_local=False,
            )
        )


def test_availability_and_filtering() -> None:
    registry = build_default_model_registry()
    registry.set_availability("ollama", "qwen2.5-coder:7b", False)

    avail_coding = registry.list_models(capability="coding", available_only=True)
    assert [m.model_id for m in avail_coding] == [ALLOWED_TASK_MODEL]

    local_models = registry.list_models(local_only=True)
    assert len(local_models) == 1
    assert local_models[0].available is False

    high_ctx = registry.list_models(min_context_limit=500_000)
    assert {m.model_id for m in high_ctx} == {ALLOWED_PLANNING_MODEL, ALLOWED_TASK_MODEL}


def test_cost_estimation_and_serialization() -> None:
    cost = ModelCostMetadata(input_cost_per_1k_usd=0.002, output_cost_per_1k_usd=0.006)
    assert cost.estimate_cost(500, 1000) == pytest.approx(0.007)

    with pytest.raises(ValueError):
        cost.estimate_cost(-1, 100)

    entry = ModelEntry(
        provider="ollama",
        model_id="llama3.1:8b",
        capabilities=frozenset({"reasoning", "local"}),
        context_limit=16384,
        cost=cost,
        is_local=True,
    )
    payload = entry.to_dict()
    assert payload["provider"] == "ollama"
    assert payload["capabilities"] == ["local", "reasoning"]
    assert payload["cost"]["currency"] == "USD"


def test_remove_and_missing_availability_error() -> None:
    registry = build_default_model_registry()
    assert registry.remove("ollama", "qwen2.5-coder:7b") is True
    assert registry.remove("ollama", "qwen2.5-coder:7b") is False

    with pytest.raises(KeyError):
        registry.set_availability("ollama", "qwen2.5-coder:7b", True)
