"""PR IA-09 — FastAPI Control Plane routes for Hardware-Aware Resource Scheduler."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from packages.common_models.hardware_scheduler import (
    HardwareSnapshot,
    HardwareThresholds,
    LoadedModelRecord,
    ResourceHeadroomConfig,
    ScheduleDecision,
    ScheduledInferenceRequest,
    SchedulerPerformanceTelemetry,
    UnloadResult,
)
from workers.intelligence.hardware_scheduler import get_default_hardware_scheduler

router = APIRouter(
    prefix="/api/v1/hardware-scheduler",
    tags=["hardware-scheduler"],
)


class CompleteRequestPayload(BaseModel):
    """Payload for marking an active scheduled request complete."""

    success: bool = True
    latency_ms: float = Field(default=0.0, ge=0.0)
    load_time_ms: float = Field(default=0.0, ge=0.0)
    tokens_generated: int = Field(default=0, ge=0)
    error: str | None = None


@router.get("/hardware", response_model=HardwareSnapshot)
def get_hardware_snapshot() -> HardwareSnapshot:
    """Return current host RAM, CPU, and GPU/accelerator snapshot."""
    return get_default_hardware_scheduler().get_hardware_snapshot()


@router.get("/telemetry", response_model=SchedulerPerformanceTelemetry)
def get_scheduler_telemetry() -> SchedulerPerformanceTelemetry:
    """Return aggregated hardware and inference performance telemetry for the gateway."""
    return get_default_hardware_scheduler().get_performance_telemetry()


@router.get("/thresholds", response_model=HardwareThresholds)
def get_thresholds() -> HardwareThresholds:
    """Return active hardware resource thresholds."""
    return get_default_hardware_scheduler().thresholds


@router.put("/thresholds", response_model=HardwareThresholds)
def update_thresholds(payload: HardwareThresholds) -> HardwareThresholds:
    """Update hardware resource thresholds."""
    return get_default_hardware_scheduler().update_thresholds(payload)


@router.post("/schedule", response_model=ScheduleDecision)
def schedule_request(request: ScheduledInferenceRequest) -> ScheduleDecision:
    """Schedule an inference request against current hardware capacity."""
    return get_default_hardware_scheduler().schedule_request(request)


@router.post("/requests/{request_id}/complete")
def complete_request(request_id: str, payload: CompleteRequestPayload) -> dict[str, Any]:
    """Complete an active request and record performance telemetry."""
    record = get_default_hardware_scheduler().complete_request(
        request_id,
        success=payload.success,
        latency_ms=payload.latency_ms,
        load_time_ms=payload.load_time_ms,
        tokens_generated=payload.tokens_generated,
        error=payload.error,
    )
    if record is None:
        raise HTTPException(status_code=404, detail=f"Active request '{request_id}' not found.")
    return record.model_dump(mode="json")


@router.post("/queue/drain", response_model=list[ScheduleDecision])
def drain_queue() -> list[ScheduleDecision]:
    """Attempt to dispatch queued requests in priority order."""
    return get_default_hardware_scheduler().drain_queue()


@router.get("/models", response_model=list[LoadedModelRecord])
def list_loaded_models() -> list[LoadedModelRecord]:
    """List models currently tracked as loaded by the scheduler."""
    return get_default_hardware_scheduler().list_loaded_models()


@router.post("/models/unload-idle", response_model=UnloadResult)
def unload_idle_models(reason: str = "manual_reclaim") -> UnloadResult:
    """Safely unload idle models without interrupting active requests."""
    return get_default_hardware_scheduler().unload_idle_models(reason=reason)


class MeasuredMemoryPayload(BaseModel):
    """Payload for recording measured model memory usage in GB."""

    measured_gb: float = Field(gt=0.0)


@router.get("/headroom", response_model=ResourceHeadroomConfig)
def get_headroom() -> ResourceHeadroomConfig:
    """Return active OS/app/VRAM resource headroom configuration."""
    return get_default_hardware_scheduler().thresholds.headroom


@router.put("/headroom", response_model=ResourceHeadroomConfig)
def update_headroom(payload: ResourceHeadroomConfig) -> ResourceHeadroomConfig:
    """Update configurable OS/app/VRAM resource headroom."""
    return get_default_hardware_scheduler().update_headroom(payload)


@router.post("/models/{model_id}/measured-memory")
def record_measured_memory(model_id: str, payload: MeasuredMemoryPayload) -> dict[str, Any]:
    """Record measured memory footprint (GB) for a local model."""
    recorded = get_default_hardware_scheduler().record_measured_memory(
        model_id, payload.measured_gb
    )
    return {"model_id": model_id, "measured_gb": recorded}


@router.post("/models/{model_id}/unload", response_model=UnloadResult)
def unload_model(model_id: str, force: bool = False) -> UnloadResult:
    """Safely unload a specific model (or force-unload if requested)."""
    return get_default_hardware_scheduler().unload_model(model_id, force=force)
