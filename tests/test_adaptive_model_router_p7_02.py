"""Unit and API tests for P7-02 — Adaptive model router."""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.adaptive_router import (
    L3_VERIFIED_CAPABILITIES,
    AdaptiveRoutingRequest,
    CachePolicy,
    ModelCapabilityProfile,
    RiskLevel,
    StructuredOutputSpec,
    TimeoutPolicy,
    UserBudgetConstraint,
)
from workers.intelligence.adaptive_router import (
    RISK_QUALITY_THRESHOLDS,
    AdaptiveModelRouter,
    run_ab_routing_benchmark,
    validate_structured_output,
)
from workers.intelligence.model_routing import ALLOWED_PLANNING_MODEL, ALLOWED_TASK_MODEL


def _load_adaptive_router_routes():
    routes_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "adaptive_router_routes.py"
    )
    spec = importlib.util.spec_from_file_location("adaptive_router_routes", routes_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_routes_mod = _load_adaptive_router_routes()
reset_adaptive_router = _routes_mod.reset_adaptive_router
adaptive_router = _routes_mod.router


def test_routes_cheapest_model_meeting_quality_threshold() -> None:
    router = AdaptiveModelRouter()

    # Deterministic lookup -> zero cost
    det = router.select_route(
        AdaptiveRoutingRequest(
            task_type="lookup",
            prompt="lookup capability contract for instructor-data-models",
            risk_level=RiskLevel.LOW,
        )
    )
    assert det.selected_model == "deterministic"
    assert det.estimated_cost_usd == 0.0
    assert det.explanation

    # Low-risk extraction -> local Ollama (zero cost, meets 0.72 threshold)
    local = router.select_route(
        AdaptiveRoutingRequest(
            task_type="extract",
            prompt="extract json metadata entities and summarize changelog",
            risk_level=RiskLevel.LOW,
            required_capabilities=["extraction"],
        )
    )
    assert local.selected_model == "qwen2.5-coder:7b"
    assert local.estimated_cost_usd == 0.0
    assert ALLOWED_TASK_MODEL in local.fallback_chain

    # Medium-risk coding -> gemini-hydrogen-low (local coding quality 0.78 < 0.80 threshold)
    coding = router.select_route(
        AdaptiveRoutingRequest(
            task_type="coding",
            prompt="implement pytest unit test for parser function",
            risk_level=RiskLevel.MEDIUM,
            required_capabilities=["coding"],
        )
    )
    assert coding.selected_model == ALLOWED_TASK_MODEL
    assert coding.escalated is True
    assert "qwen2.5-coder:7b" in (coding.escalation_reason or "")


def test_high_risk_tasks_have_stricter_thresholds_and_escalate() -> None:
    router = AdaptiveModelRouter()

    assert RISK_QUALITY_THRESHOLDS[RiskLevel.LOW] < RISK_QUALITY_THRESHOLDS[RiskLevel.MEDIUM]
    assert RISK_QUALITY_THRESHOLDS[RiskLevel.MEDIUM] < RISK_QUALITY_THRESHOLDS[RiskLevel.HIGH]
    assert RISK_QUALITY_THRESHOLDS[RiskLevel.HIGH] < RISK_QUALITY_THRESHOLDS[RiskLevel.CRITICAL]

    low_dec = router.select_route(
        AdaptiveRoutingRequest(
            task_type="extract",
            prompt="extract entities from readme",
            risk_level=RiskLevel.LOW,
            required_capabilities=["extraction"],
        )
    )
    crit_dec = router.select_route(
        AdaptiveRoutingRequest(
            task_type="security_audit",
            prompt="audit production auth billing and compliance secrets",
            reliability_critical=True,
            min_quality_override=0.50,  # Must NOT downgrade critical risk floor
            required_capabilities=["reasoning"],
        )
    )

    assert crit_dec.risk_level == RiskLevel.CRITICAL
    assert crit_dec.quality_threshold == RISK_QUALITY_THRESHOLDS[RiskLevel.CRITICAL]
    assert crit_dec.quality_threshold > low_dec.quality_threshold
    assert crit_dec.selected_model == ALLOWED_PLANNING_MODEL
    assert crit_dec.escalated is True


def test_enforces_envior_model_policy() -> None:
    router = AdaptiveModelRouter()
    disallowed = ModelCapabilityProfile(
        model_id="gpt-4o-disallowed",
        provider="openai",
        tier="advanced_reasoning",
        capabilities=["coding", "reasoning"],
        base_quality_score=0.99,
        is_local=False,
    )
    with pytest.raises(ValueError, match="not allowed"):
        router.register_profile(disallowed)

    # Even if inserted with enforce_policy=False, select_route still rejects disallowed remote models
    router.register_profile(disallowed, enforce_policy=False)
    dec = router.select_route(
        AdaptiveRoutingRequest(
            task_type="coding",
            prompt="implement helper function",
            risk_level=RiskLevel.MEDIUM,
            required_capabilities=["coding"],
        )
    )
    assert dec.selected_model != "gpt-4o-disallowed"
    eval_map = {c.model_id: c for c in dec.candidates_evaluated}
    assert "disallowed_remote_model" in eval_map["gpt-4o-disallowed"].rejection_reasons


def test_decisions_are_logged_explainable_and_redact_secrets() -> None:
    router = AdaptiveModelRouter()
    dec = router.select_route(
        AdaptiveRoutingRequest(
            task_type="extract",
            prompt="extract fields with api_key=sk-supersecret1234567890",
            risk_level=RiskLevel.LOW,
            required_capabilities=["extraction"],
        )
    )
    assert dec.prompt_redacted is True
    assert dec.decision_id.startswith("dec-")
    assert dec.selected_model in dec.explanation
    assert len(dec.candidates_evaluated) >= 3
    assert set(L3_VERIFIED_CAPABILITIES.keys()).issubset(set(dec.l3_reused_capabilities))

    logs = router.get_decision_logs(limit=10)
    assert len(logs) == 1
    assert logs[0].decision_id == dec.decision_id


def test_timeout_and_fallback_escalation() -> None:
    router = AdaptiveModelRouter()

    def slow_local(_prompt: str) -> str:
        time.sleep(0.15)
        return "too slow"

    def fast_hydrogen(_prompt: str) -> str:
        return "hydrogen ok"

    result = router.execute(
        AdaptiveRoutingRequest(
            task_type="extract",
            prompt="extract summary metadata",
            risk_level=RiskLevel.LOW,
            required_capabilities=["extraction"],
            timeout_policy=TimeoutPolicy(timeout_ms=30.0, max_retries=0, escalate_on_timeout=True),
            cache_policy=CachePolicy(enabled=False),
        ),
        providers={
            "qwen2.5-coder:7b": slow_local,
            ALLOWED_TASK_MODEL: fast_hydrogen,
        },
    )
    assert result.status == "ok"
    assert result.decision.selected_model == "qwen2.5-coder:7b"
    assert result.final_model == ALLOWED_TASK_MODEL
    assert result.escalated_at_runtime is True
    assert result.attempts[0].status == "timeout"
    assert result.attempts[-1].status == "ok"


def test_structured_output_validation_and_escalation() -> None:
    spec = StructuredOutputSpec(
        schema_name="TaskSummary",
        required_fields=["summary", "confidence"],
        field_types={"summary": "str", "confidence": "float"},
        strict=True,
    )

    ok, parsed, err = validate_structured_output(
        '```json\n{"summary": "ok", "confidence": 0.91}\n```', spec
    )
    assert ok is True
    assert parsed == {"summary": "ok", "confidence": 0.91}
    assert err is None

    bad_ok, _, bad_err = validate_structured_output('{"summary": "ok"}', spec)
    assert bad_ok is False
    assert "Missing required fields" in (bad_err or "")

    router = AdaptiveModelRouter()
    result = router.execute(
        AdaptiveRoutingRequest(
            task_type="extract",
            prompt="extract structured summary",
            risk_level=RiskLevel.LOW,
            required_capabilities=["extraction"],
            structured_output=spec,
            timeout_policy=TimeoutPolicy(timeout_ms=2000.0, max_retries=0),
            cache_policy=CachePolicy(enabled=False),
        ),
        providers={
            "qwen2.5-coder:7b": lambda _p: "not valid json",
            ALLOWED_TASK_MODEL: lambda _p: json.dumps({"summary": "clean", "confidence": 0.92}),
        },
    )
    assert result.status == "ok"
    assert result.final_model == ALLOWED_TASK_MODEL
    assert result.parsed_output == {"summary": "clean", "confidence": 0.92}
    assert result.attempts[0].status == "structured_validation_failed"


def test_cheaper_routing_does_not_bypass_verification() -> None:
    router = AdaptiveModelRouter()
    verifier_calls: list[str] = []

    def verifier(out: object) -> bool:
        verifier_calls.append(str(out))
        return "verified-ok" in str(out)

    # Local model returns unverified output -> verifier rejects it -> escalates to hydrogen
    result = router.execute(
        AdaptiveRoutingRequest(
            task_type="extract",
            prompt="extract entities from doc",
            risk_level=RiskLevel.LOW,
            required_capabilities=["extraction"],
            verification_required=True,
            cache_policy=CachePolicy(enabled=True, ttl_seconds=60.0),
        ),
        providers={
            "qwen2.5-coder:7b": lambda _p: "draft-only",
            ALLOWED_TASK_MODEL: lambda _p: "verified-ok payload",
        },
        verifier=verifier,
    )
    assert result.status == "ok"
    assert result.final_model == ALLOWED_TASK_MODEL
    assert result.verification_required is True
    assert result.verification_executed is True
    assert result.verification_passed is True
    assert result.verification_bypassed is False
    assert len(verifier_calls) == 2

    # Second call hits cache, but STILL executes verification and never bypasses it
    cached_res = router.execute(
        AdaptiveRoutingRequest(
            task_type="extract",
            prompt="extract entities from doc",
            risk_level=RiskLevel.LOW,
            required_capabilities=["extraction"],
            verification_required=True,
            cache_policy=CachePolicy(enabled=True, ttl_seconds=60.0),
        ),
        providers={
            "qwen2.5-coder:7b": lambda _p: "should-not-run",
            ALLOWED_TASK_MODEL: lambda _p: "should-not-run",
        },
        verifier=verifier,
    )
    assert cached_res.cached is True
    assert cached_res.verification_required is True
    assert cached_res.verification_executed is True
    assert cached_res.verification_passed is True
    assert cached_res.verification_bypassed is False
    assert len(verifier_calls) == 3


def test_cache_policy_bypasses_high_risk_and_respects_ttl() -> None:
    router = AdaptiveModelRouter()
    calls = 0

    def planning_provider(_prompt: str) -> str:
        nonlocal calls
        calls += 1
        return f"plan-{calls}"

    req_high = AdaptiveRoutingRequest(
        task_type="architecture",
        prompt="architect zero-trust auth boundary",
        risk_level=RiskLevel.HIGH,
        required_capabilities=["architecture"],
        cache_policy=CachePolicy(enabled=True, ttl_seconds=300.0, bypass_on_high_risk=True),
    )
    r1 = router.execute(req_high, providers={ALLOWED_PLANNING_MODEL: planning_provider})
    r2 = router.execute(req_high, providers={ALLOWED_PLANNING_MODEL: planning_provider})
    assert r1.cached is False
    assert r2.cached is False
    assert r1.decision.cache_eligible is False
    assert calls == 2


def test_user_budget_constraints_enforced() -> None:
    router = AdaptiveModelRouter()

    # Zero USD spend budget allows free local model for low-risk extraction
    free_ok = router.select_route(
        AdaptiveRoutingRequest(
            task_type="extract",
            prompt="extract metadata tags",
            risk_level=RiskLevel.LOW,
            required_capabilities=["extraction"],
            budget=UserBudgetConstraint(
                user_id="u1", project_id="p1", task_id="t-free", max_cost_usd=0.0
            ),
        )
    )
    assert free_ok.selected_model == "qwen2.5-coder:7b"
    assert free_ok.estimated_cost_usd == 0.0

    # Zero USD spend budget blocks paid planning model required for critical architecture
    with pytest.raises(ValueError, match="No eligible model"):
        router.select_route(
            AdaptiveRoutingRequest(
                task_type="architecture",
                prompt="architect global billing settlement",
                risk_level=RiskLevel.CRITICAL,
                required_capabilities=["architecture"],
                budget=UserBudgetConstraint(
                    user_id="u1", project_id="p1", task_id="t-blocked", max_cost_usd=0.0
                ),
            )
        )


def test_ab_benchmark_demonstrates_cost_and_latency_improvement() -> None:
    bench = run_ab_routing_benchmark()
    assert bench.passed is True
    assert bench.total_cases >= 8
    assert bench.cost_reduction_pct > 25.0
    assert bench.latency_reduction_pct > 25.0
    assert bench.quality_delta >= -bench.max_allowed_quality_regression
    assert bench.verification_coverage_pct == 100.0
    assert len(bench.model_distribution) >= 3


def test_control_plane_api_routes() -> None:
    reset_adaptive_router()
    app = FastAPI()
    app.include_router(adaptive_router)
    client = TestClient(app)

    prof_resp = client.get("/api/v1/routing/adaptive/profiles")
    assert prof_resp.status_code == 200
    assert len(prof_resp.json()) >= 4

    l3_resp = client.get("/api/v1/routing/adaptive/capabilities/l3")
    assert l3_resp.status_code == 200
    assert "instructor-data-models" in l3_resp.json()

    route_resp = client.post(
        "/api/v1/routing/adaptive/route",
        json={
            "task_type": "extract",
            "prompt": "extract schema entities",
            "risk_level": "low",
            "required_capabilities": ["extraction"],
        },
    )
    assert route_resp.status_code == 200
    body = route_resp.json()
    assert body["selected_model"] == "qwen2.5-coder:7b"
    assert body["verification_bypassed"] is False

    dec_resp = client.get("/api/v1/routing/adaptive/decisions")
    assert dec_resp.status_code == 200
    assert len(dec_resp.json()) == 1

    ab_resp = client.post("/api/v1/routing/adaptive/benchmark/ab", json={})
    assert ab_resp.status_code == 200
    ab_data = ab_resp.json()
    assert ab_data["passed"] is True
    assert ab_data["cost_reduction_pct"] > 0
    assert ab_data["latency_reduction_pct"] > 0
