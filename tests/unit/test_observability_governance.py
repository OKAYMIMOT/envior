"""Unit tests for PR 10.7 — Network observability and cost governance."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.network_orchestration import (
    BudgetExceededError,
    GovernanceStatus,
    InvestigationBudget,
    NetworkObservabilityService,
    StopConditionTriggeredError,
    StopReason,
    create_observability_router,
)


def test_tracks_cost_model_usage_latency_failure_queue_and_quality() -> None:
    svc = NetworkObservabilityService()
    svc.set_budget(InvestigationBudget(investigation_id="inv-1", max_cost_usd=1.0))

    svc.record_queue_depth("frontier", 4)
    svc.record_queue_depth("frontier", 9)
    svc.record_queue_depth("evidence", 2)

    svc.record_system_quality("frontier", 0.90, investigation_id="inv-1")
    svc.record_system_quality("frontier", 0.80, investigation_id="inv-1")
    svc.record_system_quality("evidence", 0.95, investigation_id="inv-1")

    ev1 = svc.record_model_usage(
        investigation_id="inv-1",
        system_id="frontier",
        model_name="gemini-neon-low",
        prompt_tokens=1000,
        completion_tokens=1000,
        latency_ms=120.0,
        success=True,
    )
    ev2 = svc.record_model_usage(
        investigation_id="inv-1",
        system_id="evidence",
        model_name="gemini-hydrogen-low",
        prompt_tokens=2000,
        completion_tokens=1000,
        latency_ms=250.0,
        success=False,
        error_message="timeout",
    )
    ev3 = svc.record_model_usage(
        investigation_id="inv-1",
        system_id="frontier",
        model_name="ollama/llama3",
        prompt_tokens=5000,
        completion_tokens=2000,
        latency_ms=80.0,
        success=True,
    )

    assert ev1.cost_usd == pytest.approx(0.002, rel=1e-6)
    assert ev2.cost_usd == pytest.approx(0.001, rel=1e-6)
    assert ev3.cost_usd == 0.0

    report = svc.get_investigation_report("inv-1")
    assert report.status == GovernanceStatus.ACTIVE
    assert report.total_cost_usd == pytest.approx(0.003, rel=1e-6)
    assert report.remaining_budget_usd == pytest.approx(0.997, rel=1e-6)
    assert report.total_tokens == 12_000
    assert report.total_calls == 3
    assert report.failed_calls == 1
    assert report.failure_rate == pytest.approx(0.3333, abs=1e-4)
    assert report.avg_latency_ms == pytest.approx(150.0, abs=0.1)
    assert report.p95_latency_ms == 250.0

    assert report.by_model["gemini-neon-low"].calls == 1
    assert report.by_model["ollama/llama3"].cost_usd == 0.0
    assert report.by_system["frontier"].current_queue_depth == 9
    assert report.by_system["frontier"].max_queue_depth == 9
    assert report.by_system["frontier"].avg_quality_score == pytest.approx(0.85, abs=1e-4)
    assert report.by_system["evidence"].failures == 1


def test_budget_warning_and_hard_stop_enforcement() -> None:
    svc = NetworkObservabilityService()
    svc.set_budget(
        InvestigationBudget(
            investigation_id="inv-budget",
            max_cost_usd=0.10,
            warning_threshold_ratio=0.8,
            enforce_hard_stop=True,
        )
    )

    svc.record_model_usage(
        investigation_id="inv-budget",
        system_id="frontier",
        model_name="gemini-neon-low",
        prompt_tokens=100,
        completion_tokens=100,
        latency_ms=50.0,
        cost_usd=0.085,
    )
    report_warn = svc.get_investigation_report("inv-budget")
    assert report_warn.status == GovernanceStatus.WARNING

    ok, reason = svc.can_continue("inv-budget", estimated_cost_usd=0.02)
    assert not ok
    assert reason is not None and "exceeds budget" in reason

    with pytest.raises(BudgetExceededError) as exc_info:
        svc.record_model_usage(
            investigation_id="inv-budget",
            system_id="frontier",
            model_name="gemini-neon-low",
            prompt_tokens=100,
            completion_tokens=100,
            latency_ms=50.0,
            cost_usd=0.03,
        )
    assert exc_info.value.measured_cost_usd == pytest.approx(0.115, rel=1e-6)

    report = svc.get_investigation_report("inv-budget")
    assert report.status == GovernanceStatus.STOPPED
    assert report.stop_events[-1].reason == StopReason.BUDGET_EXCEEDED

    # Subsequent calls are blocked once stopped
    with pytest.raises(StopConditionTriggeredError):
        svc.record_model_usage(
            investigation_id="inv-budget",
            system_id="frontier",
            model_name="ollama/llama3",
            prompt_tokens=10,
            completion_tokens=10,
            latency_ms=10.0,
            cost_usd=0.0,
        )


def test_stop_conditions_tokens_steps_failure_rate_and_latency() -> None:
    svc = NetworkObservabilityService()

    # 1. Token limit
    svc.set_budget(
        InvestigationBudget(investigation_id="inv-tok", max_cost_usd=10.0, max_tokens=500)
    )
    with pytest.raises(StopConditionTriggeredError) as tok_exc:
        svc.record_model_usage(
            investigation_id="inv-tok",
            system_id="pattern",
            model_name="gemini-hydrogen-low",
            prompt_tokens=400,
            completion_tokens=200,
            latency_ms=40.0,
        )
    assert tok_exc.value.reason == StopReason.TOKEN_LIMIT_EXCEEDED

    # 2. Failure rate stop condition (only after min_samples_for_failure_rate)
    svc.set_budget(
        InvestigationBudget(
            investigation_id="inv-fail",
            max_cost_usd=10.0,
            max_failure_rate=0.5,
            min_samples_for_failure_rate=3,
        )
    )
    svc.record_model_usage(
        investigation_id="inv-fail",
        system_id="ghost",
        model_name="gemini-hydrogen-low",
        prompt_tokens=50,
        completion_tokens=50,
        latency_ms=30.0,
        success=False,
    )
    svc.record_model_usage(
        investigation_id="inv-fail",
        system_id="ghost",
        model_name="gemini-hydrogen-low",
        prompt_tokens=50,
        completion_tokens=50,
        latency_ms=30.0,
        success=False,
    )
    with pytest.raises(StopConditionTriggeredError) as fail_exc:
        svc.record_model_usage(
            investigation_id="inv-fail",
            system_id="ghost",
            model_name="gemini-hydrogen-low",
            prompt_tokens=50,
            completion_tokens=50,
            latency_ms=30.0,
            success=True,
        )
    assert fail_exc.value.reason == StopReason.FAILURE_RATE_EXCEEDED

    # 3. Latency SLO stop condition
    svc.set_budget(
        InvestigationBudget(
            investigation_id="inv-lat",
            max_cost_usd=10.0,
            max_p95_latency_ms=100.0,
        )
    )
    with pytest.raises(StopConditionTriggeredError) as lat_exc:
        svc.record_model_usage(
            investigation_id="inv-lat",
            system_id="evidence",
            model_name="gemini-neon-low",
            prompt_tokens=50,
            completion_tokens=50,
            latency_ms=250.0,
        )
    assert lat_exc.value.reason == StopReason.LATENCY_SLO_BREACHED

    # 4. Max steps stop condition
    svc.set_budget(
        InvestigationBudget(investigation_id="inv-steps", max_cost_usd=10.0, max_steps=1)
    )
    svc.record_model_usage(
        investigation_id="inv-steps",
        system_id="frontier",
        model_name="gemini-hydrogen-low",
        prompt_tokens=10,
        completion_tokens=10,
        latency_ms=10.0,
    )
    ok, _ = svc.can_continue("inv-steps")
    assert not ok
    with pytest.raises(StopConditionTriggeredError) as step_exc:
        svc.record_model_usage(
            investigation_id="inv-steps",
            system_id="frontier",
            model_name="gemini-hydrogen-low",
            prompt_tokens=10,
            completion_tokens=10,
            latency_ms=10.0,
        )
    assert step_exc.value.reason == StopReason.MAX_STEPS_EXCEEDED


def test_soft_stop_and_manual_stop_and_network_snapshot() -> None:
    svc = NetworkObservabilityService()
    svc.set_budget(
        InvestigationBudget(
            investigation_id="inv-soft",
            max_cost_usd=0.01,
            enforce_hard_stop=False,
        )
    )
    svc.record_model_usage(
        investigation_id="inv-soft",
        system_id="frontier",
        model_name="gemini-neon-low",
        prompt_tokens=100,
        completion_tokens=100,
        latency_ms=60.0,
        cost_usd=0.05,
    )
    assert svc.get_investigation_report("inv-soft").status == GovernanceStatus.STOPPED

    svc.record_model_usage(
        investigation_id="inv-manual",
        system_id="evidence",
        model_name="gemini-hydrogen-low",
        prompt_tokens=100,
        completion_tokens=100,
        latency_ms=40.0,
        cost_usd=0.01,
    )
    stop_ev = svc.trigger_manual_stop("inv-manual", details="Operator paused run")
    assert stop_ev.reason == StopReason.MANUAL_STOP
    assert stop_ev.measured_cost_usd == pytest.approx(0.01, rel=1e-6)

    svc.record_queue_depth("frontier", 3)
    svc.record_system_quality("frontier", 0.92)

    snap = svc.get_network_snapshot()
    assert snap.total_investigations == 2
    assert snap.stopped_investigations == 2
    assert snap.active_investigations == 0
    assert snap.total_cost_usd == pytest.approx(0.06, rel=1e-6)
    assert snap.queue_depths["frontier"] == 3
    assert snap.system_quality["frontier"] == pytest.approx(0.92, abs=1e-4)


def test_observability_fastapi_router_end_to_end() -> None:
    svc = NetworkObservabilityService()
    app = FastAPI()
    app.include_router(create_observability_router(svc))
    client = TestClient(app)

    r = client.put(
        "/api/v1/network/observability/budgets/inv-api",
        json={"investigation_id": "inv-api", "max_cost_usd": 0.05},
    )
    assert r.status_code == 200

    r = client.post(
        "/api/v1/network/observability/usage",
        json={
            "investigation_id": "inv-api",
            "system_id": "frontier",
            "model_name": "gemini-neon-low",
            "prompt_tokens": 1000,
            "completion_tokens": 500,
            "latency_ms": 95.0,
            "cost_usd": 0.02,
        },
    )
    assert r.status_code == 200

    r = client.post(
        "/api/v1/network/observability/queue-depth",
        json={"system_id": "frontier", "depth": 5},
    )
    assert r.status_code == 200

    r = client.post(
        "/api/v1/network/observability/quality",
        json={"system_id": "frontier", "quality_score": 0.88, "investigation_id": "inv-api"},
    )
    assert r.status_code == 200

    # Exceed budget -> HTTP 402 Payment Required
    r = client.post(
        "/api/v1/network/observability/usage",
        json={
            "investigation_id": "inv-api",
            "system_id": "frontier",
            "model_name": "gemini-neon-low",
            "prompt_tokens": 1000,
            "completion_tokens": 500,
            "latency_ms": 110.0,
            "cost_usd": 0.04,
        },
    )
    assert r.status_code == 402

    # Subsequent call -> HTTP 409 Conflict (already stopped)
    r = client.post(
        "/api/v1/network/observability/usage",
        json={
            "investigation_id": "inv-api",
            "system_id": "frontier",
            "model_name": "ollama/llama3",
            "prompt_tokens": 10,
            "completion_tokens": 10,
            "latency_ms": 10.0,
            "cost_usd": 0.0,
        },
    )
    assert r.status_code == 409

    report = client.get("/api/v1/network/observability/investigations/inv-api/report")
    assert report.status_code == 200
    body = report.json()
    assert body["status"] == "stopped"
    assert body["total_cost_usd"] == pytest.approx(0.06, rel=1e-6)

    snap = client.get("/api/v1/network/observability/snapshot")
    assert snap.status_code == 200
    assert snap.json()["stopped_investigations"] == 1
