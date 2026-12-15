"""Unit and API tests for PR IA-08 — Model Session Manager."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.model_session_manager import (
    L3_VERIFIED_CAPABILITIES,
    MemoryPressureLevel,
    QueuedRequestState,
    RequestPriority,
    SessionManagerPolicy,
    SessionState,
)
from workers.intelligence.model_session_manager import (
    MemoryPressureError,
    ModelSessionManager,
    SessionCapacityError,
)


class _ManualClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


def test_multiple_agents_reuse_single_model_instance() -> None:
    """Multiple logical agents must reuse the same loaded model instance."""
    loads: list[str] = []
    mgr = ModelSessionManager(
        policy=SessionManagerPolicy(max_concurrent_requests_per_session=3),
        loader_hook=lambda model_id, _rt: (loads.append(model_id) or True),
    )

    r1 = mgr.submit_request("agent-planner", "qwen2.5-coder:14b")
    r2 = mgr.submit_request("agent-builder", "qwen2.5-coder:14b")
    r3 = mgr.submit_request("agent-reviewer", "qwen2.5-coder:14b")

    assert r1.state == QueuedRequestState.RUNNING
    assert r2.state == QueuedRequestState.RUNNING
    assert r3.state == QueuedRequestState.RUNNING
    assert r1.assigned_session_id == r2.assigned_session_id == r3.assigned_session_id
    assert loads == ["qwen2.5-coder:14b"]

    session = mgr.get_session(r1.assigned_session_id or "")
    assert set(session.active_agents) == {
        "agent-planner",
        "agent-builder",
        "agent-reviewer",
    }
    assert session.reuse_count == 3


def test_duplicate_model_loading_is_prevented() -> None:
    """Calling load_model repeatedly for the same model reuses the existing session."""
    load_calls = 0

    def _loader(_model_id: str, _rt: str) -> bool:
        nonlocal load_calls
        load_calls += 1
        return True

    mgr = ModelSessionManager(loader_hook=_loader)
    s1 = mgr.load_model("qwen2.5-coder:14b")
    s2 = mgr.load_model("qwen2.5-coder:14b")

    assert s1.session_id == s2.session_id
    assert load_calls == 1
    assert mgr.get_metrics().duplicate_loads_prevented == 1


def test_default_single_model_policy_and_benchmark_gated_multi_model() -> None:
    """Default policy allows 1 active model; >1 requires benchmark verification."""
    # Unverified multi-model request still caps at 1.
    policy_unverified = SessionManagerPolicy(
        max_loaded_models=2,
        benchmark_verified_multi_model=False,
        benchmark_approved_max_models=2,
    )
    assert policy_unverified.effective_max_loaded_models() == 1

    mgr = ModelSessionManager(policy=policy_unverified)
    r1 = mgr.submit_request("agent-1", "qwen2.5-coder:14b")
    assert r1.state == QueuedRequestState.RUNNING

    # Loading a second model while the first is busy must fail with capacity error.
    with pytest.raises(SessionCapacityError):
        mgr.load_model("qwen2.5:7b")

    # Benchmark-verified policy permits 2 concurrent loaded models.
    policy_verified = SessionManagerPolicy(
        max_loaded_models=2,
        benchmark_verified_multi_model=True,
        benchmark_approved_max_models=2,
    )
    assert policy_verified.effective_max_loaded_models() == 2
    mgr.update_policy(policy_verified)
    s2 = mgr.load_model("qwen2.5:7b")
    assert s2.state == SessionState.READY
    assert len(mgr.list_sessions(active_only=True)) == 2


def test_priority_queue_and_concurrency_limits() -> None:
    """Requests exceeding concurrency queue safely and dispatch in priority order."""
    mgr = ModelSessionManager(
        policy=SessionManagerPolicy(max_concurrent_requests_per_session=1)
    )

    running = mgr.submit_request(
        "agent-0", "qwen2.5-coder:14b", priority=RequestPriority.NORMAL
    )
    low = mgr.submit_request(
        "agent-low", "qwen2.5-coder:14b", priority=RequestPriority.LOW
    )
    critical = mgr.submit_request(
        "agent-crit", "qwen2.5-coder:14b", priority=RequestPriority.CRITICAL
    )
    high = mgr.submit_request(
        "agent-high", "qwen2.5-coder:14b", priority=RequestPriority.HIGH
    )

    assert running.state == QueuedRequestState.RUNNING
    assert low.state == QueuedRequestState.QUEUED
    assert critical.state == QueuedRequestState.QUEUED
    assert high.state == QueuedRequestState.QUEUED
    # Still only one loaded session.
    assert len(mgr.list_sessions(active_only=True)) == 1

    mgr.complete_request(running.request_id)
    assert mgr.get_request(critical.request_id).state == QueuedRequestState.RUNNING
    assert mgr.get_request(high.request_id).state == QueuedRequestState.QUEUED

    mgr.complete_request(critical.request_id)
    assert mgr.get_request(high.request_id).state == QueuedRequestState.RUNNING

    mgr.complete_request(high.request_id)
    assert mgr.get_request(low.request_id).state == QueuedRequestState.RUNNING


def test_idle_eviction_unloads_idle_sessions_only() -> None:
    """Idle sessions past threshold are evicted; active sessions are kept."""
    clock = _ManualClock()
    mgr = ModelSessionManager(
        policy=SessionManagerPolicy(
            max_loaded_models=2,
            benchmark_verified_multi_model=True,
            benchmark_approved_max_models=2,
            idle_eviction_seconds=60.0,
        ),
        clock=clock,
    )

    idle_sess = mgr.load_model("qwen2.5:7b")
    busy_req = mgr.submit_request("agent-1", "qwen2.5-coder:14b")
    assert busy_req.state == QueuedRequestState.RUNNING

    clock.advance(61.0)
    evicted = mgr.evict_idle_sessions()

    assert evicted == [idle_sess.session_id]
    assert mgr.get_session(idle_sess.session_id).state == SessionState.UNLOADED
    assert mgr.get_session(busy_req.assigned_session_id or "").state in (
        SessionState.READY,
        SessionState.BUSY,
    )


def test_memory_pressure_evicts_idle_blocks_loads_and_sheds_low_priority() -> None:
    """High/Critical memory pressure triggers safe scheduling behavior."""
    mgr = ModelSessionManager(
        policy=SessionManagerPolicy(
            max_loaded_models=2,
            benchmark_verified_multi_model=True,
            benchmark_approved_max_models=2,
            max_concurrent_requests_per_session=1,
        )
    )

    idle_sess = mgr.load_model("qwen2.5:7b")
    active = mgr.submit_request("agent-1", "qwen2.5-coder:14b")
    queued_low = mgr.submit_request(
        "agent-bg", "qwen2.5-coder:14b", priority=RequestPriority.BACKGROUND
    )
    queued_high = mgr.submit_request(
        "agent-hi", "qwen2.5-coder:14b", priority=RequestPriority.HIGH
    )

    # Critical pressure: 95% used (1.6 GB available of 32 GB).
    snap = mgr.update_memory_pressure(total_ram_gb=32.0, available_ram_gb=1.6)
    assert snap.level == MemoryPressureLevel.CRITICAL
    assert idle_sess.session_id in snap.evicted_session_ids
    assert queued_low.request_id in snap.cancelled_request_ids
    assert mgr.get_request(queued_high.request_id).state == QueuedRequestState.QUEUED
    assert mgr.get_request(active.request_id).state == QueuedRequestState.RUNNING

    # New model load must be blocked under CRITICAL pressure.
    with pytest.raises(MemoryPressureError):
        mgr.load_model("qwen2.5:3b")


def test_timeouts_and_cancellation() -> None:
    """Timed-out and cancelled requests release slots and dispatch next queued."""
    clock = _ManualClock()
    mgr = ModelSessionManager(
        policy=SessionManagerPolicy(
            max_concurrent_requests_per_session=1,
            request_timeout_seconds=10.0,
        ),
        clock=clock,
    )

    r1 = mgr.submit_request("agent-1", "qwen2.5-coder:14b", timeout_seconds=5.0)
    r2 = mgr.submit_request("agent-2", "qwen2.5-coder:14b", timeout_seconds=30.0)
    r3 = mgr.submit_request("agent-3", "qwen2.5-coder:14b", timeout_seconds=30.0)

    # Cancel queued r2 cleanly.
    cancelled = mgr.cancel_request(r2.request_id, reason="User aborted")
    assert cancelled.state == QueuedRequestState.CANCELLED

    # Advance past r1's 5s timeout -> r1 times out and r3 starts running.
    clock.advance(6.0)
    timed_out = mgr.enforce_timeouts()
    assert timed_out == [r1.request_id]
    assert mgr.get_request(r1.request_id).state == QueuedRequestState.TIMED_OUT
    assert mgr.get_request(r3.request_id).state == QueuedRequestState.RUNNING


def test_session_recovery_and_health_monitoring() -> None:
    """Failed sessions recover up to max_recovery_attempts, then fail cleanly."""
    loader_results = [True, True, False]

    def _loader(_model_id: str, _rt: str) -> bool:
        return loader_results.pop(0)

    probe_ok = True
    mgr = ModelSessionManager(
        policy=SessionManagerPolicy(max_recovery_attempts=2),
        loader_hook=_loader,
        health_probe=lambda _s: probe_ok,
    )

    req = mgr.submit_request("agent-1", "qwen2.5-coder:14b")
    sid = req.assigned_session_id or ""

    # Healthy probe
    report_ok = mgr.check_session_health(sid)
    assert report_ok.healthy is True

    # Probe detects unhealthy session
    probe_ok = False
    report_bad = mgr.check_session_health(sid)
    assert report_bad.healthy is False
    assert report_bad.state == SessionState.DEGRADED

    # First failure triggers auto-recovery (loader returns True)
    recovered = mgr.record_session_failure(sid, "OOM transient", auto_recover=True)
    assert recovered.state == SessionState.READY
    assert recovered.recovery_attempts == 1
    assert mgr.get_request(req.request_id).state == QueuedRequestState.FAILED

    # Second failure triggers recovery attempt #2 (loader returns False) -> FAILED
    failed = mgr.record_session_failure(sid, "Runtime crash", auto_recover=True)
    assert failed.state == SessionState.FAILED
    assert failed.healthy is False
    assert mgr.get_active_session_for_model("qwen2.5-coder:14b") is None


def test_control_plane_api_routes() -> None:
    """FastAPI thin-client routes expose full Model Session Manager lifecycle."""
    routes_path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "model_session_manager_routes.py"
    )
    spec = importlib.util.spec_from_file_location(
        "model_session_manager_routes", routes_path
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.reset_model_session_manager()

    app = FastAPI()
    app.include_router(mod.router)
    client = TestClient(app)

    caps = client.get("/api/v1/model-sessions/capabilities/l3")
    assert caps.status_code == 200
    assert set(caps.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

    # Submit two agent requests -> same session reused
    r1 = client.post(
        "/api/v1/model-sessions/requests",
        json={"agent_id": "agent-a", "model_id": "qwen2.5-coder:14b"},
    )
    r2 = client.post(
        "/api/v1/model-sessions/requests",
        json={"agent_id": "agent-b", "model_id": "qwen2.5-coder:14b"},
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["assigned_session_id"] == r2.json()["assigned_session_id"]

    metrics = client.get("/api/v1/model-sessions/metrics").json()
    assert metrics["loaded_sessions"] == 1
    assert metrics["running_requests"] == 2
    assert metrics["total_session_reuses"] == 2

    # Complete request 1
    done = client.post(
        f"/api/v1/model-sessions/requests/{r1.json()['request_id']}/complete"
    )
    assert done.status_code == 200
    assert done.json()["state"] == "completed"

    # Health check
    health = client.get("/api/v1/model-sessions/health")
    assert health.status_code == 200
    assert len(health.json()) == 1
    assert health.json()[0]["healthy"] is True
