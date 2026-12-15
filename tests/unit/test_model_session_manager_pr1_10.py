"""PR 1.10 (LM-05) — Unit & API tests for Model Session Manager enhancements.

Covers:
- Configurable OS/application memory headroom enforcement
- Priority + wait-time aging fairness (anti-starvation)
- Model warm-up lifecycle and metrics
- Backend & device recording per session and request
- Per-model queue depth metrics and control-plane routes
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.model_session_manager import (
    QueuedRequestState,
    RequestPriority,
    SessionManagerPolicy,
)
from workers.intelligence.model_session_manager import (
    MemoryPressureError,
    ModelSessionManager,
    SessionManagerError,
)


class _ManualClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 12, 15, 9, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


def _load_routes_module():
    path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "model_session_manager_routes.py"
    )
    spec = importlib.util.spec_from_file_location(
        "model_session_manager_routes_pr1_10", path
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_memory_headroom_blocks_oversized_model_and_evicts_idle() -> None:
    policy = SessionManagerPolicy(
        max_loaded_models=2,
        benchmark_verified_multi_model=True,
        benchmark_approved_max_models=2,
        host_total_ram_gb=16.0,
        reserved_memory_gb=6.0,  # 10 GB = 10240 MB usable
    )
    mgr = ModelSessionManager(policy=policy)
    assert policy.available_model_memory_mb() == 10240

    s1 = mgr.load_model("qwen2.5-coder:7b", estimated_memory_mb=6144)
    # Second model (6144 MB) exceeds 10240 MB budget, so idle s1 is evicted first.
    s2 = mgr.load_model("qwen2.5-coder:14b", estimated_memory_mb=6144)
    assert s2.model_id == "qwen2.5-coder:14b"
    assert mgr.get_active_session_for_model("qwen2.5-coder:7b") is None
    assert s1.session_id != s2.session_id

    # Model larger than entire usable headroom fails cleanly with MemoryPressureError.
    with pytest.raises(MemoryPressureError):
        mgr.load_model("qwen2.5:72b", estimated_memory_mb=12000)


def test_fairness_aging_prevents_low_priority_starvation() -> None:
    clock = _ManualClock()
    policy = SessionManagerPolicy(
        max_concurrent_requests_per_session=1,
        fairness_aging_seconds=10.0,
    )
    mgr = ModelSessionManager(policy=policy, clock=clock)
    mgr.load_model("qwen2.5-coder:14b")

    # Fill the single concurrency slot.
    r_active = mgr.submit_request("agent-0", "qwen2.5-coder:14b")
    assert r_active.state == QueuedRequestState.RUNNING

    # Enqueue a LOW priority request and let it age 25s (+2 priority boost -> HIGH).
    r_low = mgr.submit_request(
        "agent-low", "qwen2.5-coder:14b", priority=RequestPriority.LOW
    )
    assert r_low.state == QueuedRequestState.QUEUED

    clock.advance(25.0)

    # Enqueue a fresh NORMAL priority request (rank 2 vs aged LOW effective rank 1).
    r_norm = mgr.submit_request(
        "agent-norm", "qwen2.5-coder:14b", priority=RequestPriority.NORMAL
    )
    assert r_norm.state == QueuedRequestState.QUEUED

    # Completing active request should dispatch the aged LOW request first.
    mgr.complete_request(r_active.request_id)
    assert mgr.get_request(r_low.request_id).state == QueuedRequestState.RUNNING
    assert mgr.get_request(r_norm.request_id).state == QueuedRequestState.QUEUED


def test_model_warmup_and_backend_device_recording() -> None:
    warmed_ids: list[str] = []
    mgr = ModelSessionManager(
        warmup_hook=lambda sess: (warmed_ids.append(sess.session_id) or True)
    )
    sess = mgr.load_model(
        "qwen2.5-coder:14b",
        runtime="ollama",
        backend="ollama-rocm",
        device="radeon-igpu",
        warm_up=True,
    )
    assert sess.warmed_up is True
    assert sess.last_warmed_up_at is not None
    assert sess.backend == "ollama-rocm"
    assert sess.device == "radeon-igpu"
    assert warmed_ids == [sess.session_id]

    req = mgr.submit_request("agent-coder", "qwen2.5-coder:14b")
    assert req.state == QueuedRequestState.RUNNING
    assert req.backend == "ollama-rocm"
    assert req.device == "radeon-igpu"

    metrics = mgr.get_metrics()
    assert metrics.warmed_up_sessions == 1


def test_warmup_hook_failure_raises_session_manager_error() -> None:
    mgr = ModelSessionManager(warmup_hook=lambda _sess: False)
    sess = mgr.load_model("qwen2.5-coder:7b")
    with pytest.raises(SessionManagerError):
        mgr.warm_up_session(sess.session_id)


def test_per_model_queue_depth_and_api_routes() -> None:
    routes = _load_routes_module()
    policy = SessionManagerPolicy(max_concurrent_requests_per_session=1)
    routes.reset_model_session_manager(ModelSessionManager(policy=policy))

    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)

    load_resp = client.post(
        "/api/v1/model-sessions/load",
        json={
            "model_id": "qwen2.5-coder:14b",
            "runtime": "ollama",
            "backend": "ollama",
            "device": "cpu",
            "estimated_memory_mb": 4096,
            "warm_up": False,
        },
    )
    assert load_resp.status_code == 201
    session_id = load_resp.json()["session_id"]
    assert load_resp.json()["warmed_up"] is False

    warm_resp = client.post(f"/api/v1/model-sessions/{session_id}/warm-up")
    assert warm_resp.status_code == 200
    assert warm_resp.json()["warmed_up"] is True

    # Submit 2 requests: 1 running, 1 queued for qwen2.5-coder:14b.
    r1 = client.post(
        "/api/v1/model-sessions/requests",
        json={"agent_id": "a1", "model_id": "qwen2.5-coder:14b"},
    )
    r2 = client.post(
        "/api/v1/model-sessions/requests",
        json={"agent_id": "a2", "model_id": "qwen2.5-coder:14b"},
    )
    assert r1.status_code == 201 and r1.json()["device"] == "cpu"
    assert r2.status_code == 201 and r2.json()["state"] == "queued"

    queues_resp = client.get("/api/v1/model-sessions/queues")
    assert queues_resp.status_code == 200
    assert queues_resp.json() == {"qwen2.5-coder:14b": 1}

    metrics_resp = client.get("/api/v1/model-sessions/metrics")
    assert metrics_resp.status_code == 200
    data = metrics_resp.json()
    assert data["warmed_up_sessions"] == 1
    assert data["per_model_queue_depth"] == {"qwen2.5-coder:14b": 1}
