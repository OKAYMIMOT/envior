"""Unit tests for PR 20.4 — Deterministic-first processing."""

from __future__ import annotations

from workers.intelligence.deterministic_first import (
    DeterministicFirstProcessor,
    DeterministicRule,
)


def _exact_cache_rule(task: str, ctx: dict) -> tuple[bool, object, tuple[str, ...]]:
    cache = ctx.get("cache", {})
    if task in cache:
        return True, cache[task], ("cache_hit",)
    return False, None, ()


def _math_rule(task: str, ctx: dict) -> tuple[bool, object, tuple[str, ...]]:
    if task.startswith("add:"):
        parts = task.removeprefix("add:").split(",")
        total = sum(int(p.strip()) for p in parts)
        return True, total, ("deterministic_addition",)
    return False, None, ()


def test_deterministic_rule_resolves_without_model() -> None:
    fallback_called = False

    def _fallback(task, ctx, classification):
        nonlocal fallback_called
        fallback_called = True
        return "model_output"

    processor = DeterministicFirstProcessor(
        rules=[
            DeterministicRule(name="math", handler=_math_rule, priority=20),
            DeterministicRule(name="cache", handler=_exact_cache_rule, priority=10),
        ]
    )

    res = processor.process("add: 2, 3, 5", model_fallback=_fallback)
    assert res.resolved_deterministically is True
    assert res.used_model is False
    assert res.handler_name == "math"
    assert res.result == 10
    assert res.reasons == ("deterministic_addition",)
    assert fallback_called is False
    assert processor.stats.total_requests == 1
    assert processor.stats.deterministic_hits == 1
    assert processor.stats.model_fallbacks == 0
    assert processor.stats.deterministic_hit_rate == 1.0


def test_priority_ordering_prefers_lower_priority_number() -> None:
    processor = DeterministicFirstProcessor()
    processor.register_rule(DeterministicRule(name="math", handler=_math_rule, priority=20))
    processor.register_rule(DeterministicRule(name="cache", handler=_exact_cache_rule, priority=5))

    res = processor.process("add: 1, 2", context={"cache": {"add: 1, 2": 999}})
    assert res.resolved_deterministically is True
    assert res.handler_name == "cache"
    assert res.result == 999


def test_falls_back_to_model_when_no_rule_matches() -> None:
    def _fallback(task, ctx, classification):
        return f"model:{classification.recommended_model}:{task}"

    processor = DeterministicFirstProcessor(
        rules=[DeterministicRule(name="cache", handler=_exact_cache_rule, priority=10)]
    )

    res = processor.process("Design a distributed rate limiter", model_fallback=_fallback)
    assert res.resolved_deterministically is False
    assert res.used_model is True
    assert res.handler_name is None
    assert res.classification is not None
    assert res.result.startswith("model:")
    assert processor.stats.total_requests == 1
    assert processor.stats.deterministic_hits == 0
    assert processor.stats.model_fallbacks == 1
    assert processor.stats.deterministic_hit_rate == 0.0


def test_no_fallback_callable_returns_classification_without_calling_model() -> None:
    processor = DeterministicFirstProcessor()
    res = processor.process("Implement a pytest unit test for parser")
    assert res.resolved_deterministically is False
    assert res.used_model is False
    assert res.result is None
    assert res.classification is not None
    assert res.classification.primary_capability == "coding"
