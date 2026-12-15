"""Unit and API tests for PR IA-09 — Hardware-Aware Resource Scheduler."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.hardware_scheduler import (
    AcceleratorInfo,
    AcceleratorType,
    ExecutionBackend,
    HardwareThresholds,
    MemoryEstimate,
    MemoryPressureLevel,
    RequestPriority,
    ScheduleDecisionStatus,
    ScheduledInferenceRequest,
)
from workers.intelligence.hardware_scheduler import (
    HardwareAwareResourceScheduler,
    HardwareProbe,
    classify_memory_pressure,
    get_default_hardware_scheduler,
    reset_default_hardware_scheduler,
)


def _make_probe(
    *,
    total_gb: float = 32.0,
    avail_gb: float = 18.0,
    cpu_pct: float = 25.0,
    accel: AcceleratorInfo | None = None,
) -> HardwareProbe:
    info = accel or AcceleratorInfo(
        accelerator_type=AcceleratorType.NONE,
        name="CPU-only",
        available=False,
        total_vram_gb=0.0,
        available_vram_gb=0.0,
        supports_offload=False,
    )
    return HardwareProbe(
        memory_probe=lambda: (total_gb, avail_gb, cpu_pct),
        accelerator_probe=lambda: info,
    )


def test_hardware_thresholds_validation() -> None:
    with pytest.raises(ValueError, match="elevated < high < critical"):
        HardwareThresholds(
            elevated_memory_ratio=0.85,
            high_memory_ratio=0.80,
            critical_memory_ratio=0.90,
        )


def test_memory_pressure_classification_and_adaptive_concurrency() -> None:
    thresholds = HardwareThresholds(
        max_concurrent_requests=4,
        elevated_memory_ratio=0.70,
        high_memory_ratio=0.82,
        critical_memory_ratio=0.90,
        min_available_ram_gb=2.0,
    )

    assert classify_memory_pressure(0.50, 16.0, thresholds) == MemoryPressureLevel.NORMAL
    assert classify_memory_pressure(0.75, 8.0, thresholds) == MemoryPressureLevel.ELEVATED
    assert classify_memory_pressure(0.84, 5.0, thresholds) == MemoryPressureLevel.HIGH
    assert classify_memory_pressure(0.92, 2.5, thresholds) == MemoryPressureLevel.CRITICAL
    assert classify_memory_pressure(0.50, 0.8, thresholds) == MemoryPressureLevel.CRITICAL

    sched_normal = HardwareAwareResourceScheduler(
        thresholds=thresholds, probe=_make_probe(total_gb=32.0, avail_gb=16.0)
    )
    assert sched_normal.compute_effective_concurrency(sched_normal.get_hardware_snapshot()) == 4

    sched_elevated = HardwareAwareResourceScheduler(
        thresholds=thresholds, probe=_make_probe(total_gb=32.0, avail_gb=8.0)
    )
    assert sched_elevated.compute_effective_concurrency(sched_elevated.get_hardware_snapshot()) == 2

    sched_high = HardwareAwareResourceScheduler(
        thresholds=thresholds, probe=_make_probe(total_gb=32.0, avail_gb=5.0)
    )
    assert sched_high.compute_effective_concurrency(sched_high.get_hardware_snapshot()) == 1

    sched_critical = HardwareAwareResourceScheduler(
        thresholds=thresholds, probe=_make_probe(total_gb=32.0, avail_gb=1.0)
    )
    assert sched_critical.compute_effective_concurrency(sched_critical.get_hardware_snapshot()) == 0


def test_critical_pressure_queues_request_instead_of_loading() -> None:
    sched = HardwareAwareResourceScheduler(
        thresholds=HardwareThresholds(max_queue_size=4),
        probe=_make_probe(total_gb=32.0, avail_gb=1.5),
    )
    decision = sched.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-crit-1",
            agent_id="engineer",
            model_id="qwen2.5:7b",
        )
    )
    assert decision.status == ScheduleDecisionStatus.QUEUED
    assert decision.memory_pressure == MemoryPressureLevel.CRITICAL
    assert decision.queue_position == 1
    assert len(sched.list_loaded_models()) == 0


def test_configured_memory_limits_respected_when_loading_model() -> None:
    # 16 GB total, 5.5 GB available -> loading 14B (~10 GB) would violate min_available_ram_gb
    sched = HardwareAwareResourceScheduler(
        thresholds=HardwareThresholds(
            max_memory_utilization_ratio=0.85,
            min_available_ram_gb=2.0,
        ),
        probe=_make_probe(total_gb=16.0, avail_gb=5.5),
    )
    decision = sched.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-big",
            agent_id="architect",
            model_id="qwen2.5:14b",
        )
    )
    assert decision.status == ScheduleDecisionStatus.QUEUED
    assert "exceed configured memory thresholds" in decision.reason
    assert len(sched.list_loaded_models()) == 0


def test_priority_based_scheduling_and_queue_capacity() -> None:
    sched = HardwareAwareResourceScheduler(
        thresholds=HardwareThresholds(
            max_loaded_models=1,
            max_concurrent_requests=1,
            max_queue_size=2,
        ),
        probe=_make_probe(total_gb=32.0, avail_gb=20.0),
    )

    d1 = sched.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-1",
            agent_id="agent-a",
            model_id="qwen2.5:7b",
            priority=RequestPriority.NORMAL,
        )
    )
    assert d1.status == ScheduleDecisionStatus.DISPATCHED

    # Next two requests queue (concurrency limit = 1)
    d_low = sched.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-low",
            agent_id="agent-b",
            model_id="qwen2.5:7b",
            priority=RequestPriority.LOW,
        )
    )
    d_crit = sched.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-crit",
            agent_id="agent-c",
            model_id="qwen2.5:7b",
            priority=RequestPriority.CRITICAL,
        )
    )
    assert d_low.status == ScheduleDecisionStatus.QUEUED
    assert d_crit.status == ScheduleDecisionStatus.QUEUED
    assert d_crit.queue_position == 1  # CRITICAL jumps ahead of LOW

    # Third queued request exceeds max_queue_size=2 -> REJECTED
    d_reject = sched.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-overflow",
            agent_id="agent-d",
            model_id="qwen2.5:7b",
            priority=RequestPriority.NORMAL,
        )
    )
    assert d_reject.status == ScheduleDecisionStatus.REJECTED
    assert "Queue capacity" in d_reject.reason

    # Complete req-1 and drain queue -> CRITICAL dispatches first
    sched.complete_request("req-1", success=True, latency_ms=250.0, tokens_generated=50)
    drained = sched.drain_queue()
    assert len(drained) == 1
    assert drained[0].request_id == "req-crit"
    assert [r.request_id for r in sched.list_queue()] == ["req-low"]


def test_safe_model_unloading_protects_active_and_evicts_idle() -> None:
    unloaded_callbacks: list[str] = []
    sched = HardwareAwareResourceScheduler(
        thresholds=HardwareThresholds(max_loaded_models=1, max_concurrent_requests=2),
        probe=_make_probe(total_gb=32.0, avail_gb=20.0),
        unload_callback=unloaded_callbacks.append,
    )

    # Load and run qwen2.5:3b
    d1 = sched.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-3b",
            agent_id="agent-1",
            model_id="qwen2.5:3b",
        )
    )
    assert d1.status == ScheduleDecisionStatus.DISPATCHED

    # Attempt to unload while active -> skipped
    res_active = sched.unload_model("qwen2.5:3b")
    assert res_active.unloaded_models == []
    assert res_active.skipped_active_models == ["qwen2.5:3b"]

    # Requesting a different model while qwen2.5:3b is active queues safely
    d2 = sched.schedule_request(
        ScheduledInferenceRequest(
            request_id="req-7b",
            agent_id="agent-2",
            model_id="qwen2.5:7b",
        )
    )
    assert d2.status == ScheduleDecisionStatus.QUEUED

    # Complete req-3b so qwen2.5:3b becomes idle; drain_queue safely unloads 3b and loads 7b
    sched.complete_request("req-3b", success=True, latency_ms=100.0, tokens_generated=20)
    drained = sched.drain_queue()
    assert len(drained) == 1
    assert drained[0].request_id == "req-7b"
    assert drained[0].unloaded_models == ["qwen2.5:3b"]
    assert unloaded_callbacks == ["qwen2.5:3b"]
    assert [m.model_id for m in sched.list_loaded_models()] == ["qwen2.5:7b"]


def test_gpu_hybrid_and_cpu_fallback_reporting() -> None:
    # 1. Dedicated CUDA GPU with plenty of VRAM -> GPU execution
    cuda_gpu = AcceleratorInfo(
        accelerator_type=AcceleratorType.CUDA,
        name="RTX 4090",
        available=True,
        total_vram_gb=24.0,
        available_vram_gb=20.0,
        utilization_percent=12.0,
        supports_offload=True,
    )
    sched_gpu = HardwareAwareResourceScheduler(
        probe=_make_probe(total_gb=32.0, avail_gb=20.0, accel=cuda_gpu)
    )
    d_gpu = sched_gpu.schedule_request(
        ScheduledInferenceRequest(request_id="r-gpu", agent_id="a", model_id="qwen2.5:7b")
    )
    assert d_gpu.status == ScheduleDecisionStatus.DISPATCHED
    assert d_gpu.execution_backend == ExecutionBackend.GPU
    assert d_gpu.cpu_fallback_used is False

    # 2. Integrated GPU with partial VRAM & offload -> HYBRID execution
    igpu = AcceleratorInfo(
        accelerator_type=AcceleratorType.INTEGRATED_GPU,
        name="Radeon 840M",
        available=True,
        total_vram_gb=4.0,
        available_vram_gb=3.0,
        supports_offload=True,
    )
    sched_hybrid = HardwareAwareResourceScheduler(
        probe=_make_probe(total_gb=32.0, avail_gb=20.0, accel=igpu)
    )
    d_hybrid = sched_hybrid.schedule_request(
        ScheduledInferenceRequest(request_id="r-hyb", agent_id="a", model_id="qwen2.5:7b")
    )
    assert d_hybrid.status == ScheduleDecisionStatus.DISPATCHED
    assert d_hybrid.execution_backend == ExecutionBackend.HYBRID
    assert d_hybrid.cpu_fallback_used is False

    # 3. CPU-only host -> CPU fallback accurately reported
    sched_cpu = HardwareAwareResourceScheduler(
        probe=_make_probe(total_gb=32.0, avail_gb=20.0)
    )
    d_cpu = sched_cpu.schedule_request(
        ScheduledInferenceRequest(request_id="r-cpu", agent_id="a", model_id="qwen2.5:7b")
    )
    assert d_cpu.status == ScheduleDecisionStatus.DISPATCHED
    assert d_cpu.execution_backend == ExecutionBackend.CPU
    assert d_cpu.cpu_fallback_used is True
    assert d_cpu.cpu_fallback_reason is not None

    # 4. require_gpu=True on CPU-only host -> REJECTED
    d_req_gpu = sched_cpu.schedule_request(
        ScheduledInferenceRequest(
            request_id="r-need-gpu",
            agent_id="a",
            model_id="qwen2.5:7b",
            require_gpu=True,
        )
    )
    assert d_req_gpu.status == ScheduleDecisionStatus.REJECTED


def test_performance_telemetry_and_gateway_snapshot() -> None:
    sched = HardwareAwareResourceScheduler(
        probe=_make_probe(total_gb=32.0, avail_gb=20.0)
    )
    sched.register_model_memory_estimate(
        "qwen2.5:custom",
        MemoryEstimate(
            weights_ram_gb=3.0,
            kv_cache_gb_per_8k_ctx=0.4,
            recommended_system_ram_gb=12.0,
        ),
    )

    d = sched.schedule_request(
        ScheduledInferenceRequest(
            request_id="r-tel-1",
            agent_id="engineer",
            model_id="qwen2.5:custom",
        )
    )
    assert d.status == ScheduleDecisionStatus.DISPATCHED

    rec = sched.complete_request(
        "r-tel-1",
        success=True,
        latency_ms=500.0,
        load_time_ms=1200.0,
        tokens_generated=100,
    )
    assert rec is not None
    assert rec.tokens_per_second == 200.0

    telemetry = sched.get_performance_telemetry()
    assert telemetry.total_dispatched == 1
    assert telemetry.total_completed == 1
    assert telemetry.total_failed == 0
    assert telemetry.cpu_executions == 1
    assert telemetry.cpu_fallback_count == 1
    assert telemetry.avg_load_time_ms == 1200.0
    assert telemetry.avg_inference_latency_ms == 500.0
    assert telemetry.avg_tokens_per_second == 200.0

    gw_payload = sched.gateway_telemetry_snapshot()
    assert gw_payload["hardware"]["total_ram_gb"] == 32.0
    assert gw_payload["avg_tokens_per_second"] == 200.0
    assert gw_payload["cpu_executions"] == 1


def test_control_plane_routes() -> None:
    import importlib.util
    from pathlib import Path

    reset_default_hardware_scheduler()
    route_path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "hardware_scheduler_routes.py"
    )
    spec = importlib.util.spec_from_file_location("hardware_scheduler_routes", route_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    app = FastAPI()
    app.include_router(mod.router)
    client = TestClient(app)

    hw_resp = client.get("/api/v1/hardware-scheduler/hardware")
    assert hw_resp.status_code == 200
    assert hw_resp.json()["total_ram_gb"] > 0

    tel_resp = client.get("/api/v1/hardware-scheduler/telemetry")
    assert tel_resp.status_code == 200
    assert "effective_max_concurrency" in tel_resp.json()

    th_resp = client.get("/api/v1/hardware-scheduler/thresholds")
    assert th_resp.status_code == 200
    assert th_resp.json()["max_loaded_models"] == 1

    # Ensure singleton accessor works
    assert get_default_hardware_scheduler() is not None
    reset_default_hardware_scheduler()
