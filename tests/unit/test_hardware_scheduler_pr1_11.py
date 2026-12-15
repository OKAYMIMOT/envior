"""PR 1.11 (LM-06) — Hardware-Aware Inference Scheduler unit & API tests."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import workers.intelligence.hardware_scheduler as hw_sched_mod
from packages.common_models.hardware_scheduler import (
    AcceleratorInfo,
    AcceleratorType,
    ExecutionBackend,
    HardwareThresholds,
    RequestPriority,
    ResourceHeadroomConfig,
    ScheduleDecisionStatus,
    ScheduledInferenceRequest,
)
from workers.intelligence.hardware_scheduler import (
    HardwareAwareResourceScheduler,
    HardwareProbe,
    reset_default_hardware_scheduler,
)


def _make_scheduler(
    *,
    total_ram_gb: float = 32.0,
    avail_ram_gb: float = 20.0,
    accel: AcceleratorInfo | None = None,
    thresholds: HardwareThresholds | None = None,
) -> HardwareAwareResourceScheduler:
    probe = HardwareProbe(
        memory_probe=lambda: (total_ram_gb, avail_ram_gb, 25.0),
        accelerator_probe=lambda: accel or AcceleratorInfo(),
    )
    return HardwareAwareResourceScheduler(
        thresholds=thresholds or HardwareThresholds(),
        probe=probe,
    )


def test_configurable_resource_headroom_blocks_unsafe_load() -> None:
    """OS + app headroom must prevent loading a model that leaves too little RAM."""
    headroom = ResourceHeadroomConfig(os_reserve_ram_gb=6.0, app_reserve_ram_gb=4.0)
    scheduler = _make_scheduler(
        total_ram_gb=32.0,
        avail_ram_gb=14.0,
        thresholds=HardwareThresholds(headroom=headroom),
    )
    assert scheduler.effective_ram_headroom_gb() == 10.0

    # qwen2.5:7b (~5.3 GB) would leave 8.7 GB < 10.0 GB headroom -> must queue
    decision = scheduler.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-headroom-1",
            agent_id="agent-coder",
            model_id="qwen2.5:7b",
            priority=RequestPriority.HIGH,
        )
    )
    assert decision.status == ScheduleDecisionStatus.QUEUED
    assert "memory thresholds" in decision.reason

    # Lowering headroom allows the queued request to dispatch
    scheduler.update_headroom(ResourceHeadroomConfig(os_reserve_ram_gb=2.0, app_reserve_ram_gb=1.0))
    dispatched = scheduler.drain_queue()
    assert len(dispatched) == 1
    assert dispatched[0].request_id == "req-headroom-1"
    assert dispatched[0].status == ScheduleDecisionStatus.DISPATCHED


def test_prevent_unsafe_concurrent_model_loading() -> None:
    """Only max_concurrent_model_loads models may load simultaneously."""
    scheduler = _make_scheduler(
        total_ram_gb=32.0,
        avail_ram_gb=24.0,
        thresholds=HardwareThresholds(max_loaded_models=2, max_concurrent_model_loads=1),
    )

    assert scheduler.begin_model_load("qwen2.5:7b") is True
    assert scheduler.begin_model_load("qwen2.5:14b") is False

    # Request for a different model while qwen2.5:7b is loading must be queued safely
    decision = scheduler.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-concurrent-load",
            agent_id="agent-reviewer",
            model_id="qwen2.5:14b",
        )
    )
    assert decision.status == ScheduleDecisionStatus.QUEUED
    assert "Unsafe concurrent model loading prevented" in decision.reason

    telemetry = scheduler.get_performance_telemetry()
    assert telemetry.loading_models == ["qwen2.5:7b"]

    # Once load finishes, queued model can be drained and dispatched
    scheduler.finish_model_load("qwen2.5:7b", measured_memory_gb=5.1)
    assert scheduler.estimate_model_memory_gb("qwen2.5:7b") == 5.1

    dispatched = scheduler.drain_queue()
    assert len(dispatched) == 1
    assert dispatched[0].model_id == "qwen2.5:14b"
    assert dispatched[0].status == ScheduleDecisionStatus.DISPATCHED


def test_session_reuse_and_device_recording() -> None:
    """Shared sessions and actual execution device must be recorded on decisions & telemetry."""
    gpu = AcceleratorInfo(
        accelerator_type=AcceleratorType.CUDA,
        name="NVIDIA RTX 4090",
        available=True,
        total_vram_gb=24.0,
        available_vram_gb=20.0,
        supports_offload=True,
    )
    scheduler = _make_scheduler(
        total_ram_gb=32.0,
        avail_ram_gb=24.0,
        accel=gpu,
        thresholds=HardwareThresholds(max_concurrent_requests=4),
    )

    d1 = scheduler.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-s1",
            agent_id="agent-1",
            model_id="qwen2.5:7b",
            session_id="sess-shared-1",
        )
    )
    assert d1.status == ScheduleDecisionStatus.DISPATCHED
    assert d1.execution_backend == ExecutionBackend.GPU
    assert d1.device_name == "NVIDIA RTX 4090"
    assert d1.session_reused is False

    d2 = scheduler.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-s2",
            agent_id="agent-2",
            model_id="qwen2.5:7b",
            session_id="sess-shared-1",
        )
    )
    assert d2.status == ScheduleDecisionStatus.DISPATCHED
    assert d2.session_reused is True
    assert d2.device_name == "NVIDIA RTX 4090"

    rec = scheduler.complete_request("req-s1", latency_ms=200.0, tokens_generated=50)
    assert rec is not None
    assert rec.device_name == "NVIDIA RTX 4090"

    telemetry = scheduler.get_performance_telemetry()
    assert telemetry.active_sessions == 1
    assert telemetry.active_requests == 1


def test_control_plane_headroom_and_measured_memory_routes() -> None:
    """FastAPI Control Plane exposes headroom and measured-memory endpoints."""
    import importlib.util
    from pathlib import Path

    route_path = Path("apps/control-plane/app/hardware_scheduler_routes.py").resolve()
    spec = importlib.util.spec_from_file_location("hw_sched_routes_pr1_11", route_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    scheduler = _make_scheduler(total_ram_gb=32.0, avail_ram_gb=24.0)
    hw_sched_mod._DEFAULT_SCHEDULER = scheduler
    try:
        app = FastAPI()
        app.include_router(mod.router)
        client = TestClient(app)

        r_get = client.get("/api/v1/hardware-scheduler/headroom")
        assert r_get.status_code == 200
        assert r_get.json()["os_reserve_ram_gb"] == 2.0

        r_put = client.put(
            "/api/v1/hardware-scheduler/headroom",
            json={"os_reserve_ram_gb": 4.0, "app_reserve_ram_gb": 2.5, "vram_headroom_gb": 1.0},
        )
        assert r_put.status_code == 200
        assert r_put.json()["os_reserve_ram_gb"] == 4.0

        r_mem = client.post(
            "/api/v1/hardware-scheduler/models/qwen2.5:7b/measured-memory",
            json={"measured_gb": 5.4},
        )
        assert r_mem.status_code == 200
        assert r_mem.json() == {"model_id": "qwen2.5:7b", "measured_gb": 5.4}

        r_tel = client.get("/api/v1/hardware-scheduler/telemetry")
        assert r_tel.status_code == 200
        body = r_tel.json()
        assert body["reserved_ram_headroom_gb"] == 6.5
        assert body["measured_memory_models"]["qwen2.5:7b"] == 5.4
    finally:
        reset_default_hardware_scheduler()
