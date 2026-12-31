"""FastAPI Control Plane API routes for PR IA-05 — Qwen Model Registry & Capability Profiles."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.qwen_model_registry import (
    L3_VERIFIED_CAPABILITIES,
    AvailabilityUpdateRequest,
    BenchmarkRecord,
    HardwareCompatibilityRequest,
    HardwareProfile,
    QwenModelProfile,
)
from workers.intelligence.qwen_model_registry import (
    QwenModelRegistry,
    build_default_qwen_registry,
)

router = APIRouter(
    prefix="/api/v1/models/qwen",
    tags=["qwen-model-registry"],
)

_REGISTRY: QwenModelRegistry = build_default_qwen_registry()


def get_qwen_model_registry() -> QwenModelRegistry:
    """Return the active in-process QwenModelRegistry."""
    return _REGISTRY


def reset_qwen_model_registry(instance: QwenModelRegistry | None = None) -> None:
    """Reset the in-process QwenModelRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = instance or build_default_qwen_registry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by PR IA-05."""
    return L3_VERIFIED_CAPABILITIES


@router.get("")
def discover_qwen_models(
    qwen_family: str | None = Query(default=None),
    quantization: str | None = Query(default=None),
    runtime: str | None = Query(default=None),
    tier: str | None = Query(default=None),
    min_context_capacity: int | None = Query(default=None, gt=0),
    task_capability: str | None = Query(default=None),
    require_verified_tool_calling: bool = Query(default=False),
    require_verified_structured_output: bool = Query(default=False),
    runtime_available_only: bool = Query(default=False),
    available_ram_gb: float | None = Query(default=None, gt=0.0),
    total_ram_gb: float | None = Query(default=None, gt=0.0),
) -> list[dict[str, Any]]:
    """Discover registered Qwen model profiles with capability, runtime, and hardware filters."""
    hardware: HardwareProfile | None = None
    if available_ram_gb is not None:
        total = max(available_ram_gb, total_ram_gb or available_ram_gb)
        hardware = HardwareProfile(
            name="query-hardware",
            total_ram_gb=total,
            available_ram_gb=available_ram_gb,
            is_integrated_gpu=True,
        )

    profiles = get_qwen_model_registry().discover(
        qwen_family=qwen_family,
        quantization=quantization,
        runtime=runtime,
        tier=tier,
        min_context_capacity=min_context_capacity,
        task_capability=task_capability,
        require_verified_tool_calling=require_verified_tool_calling,
        require_verified_structured_output=require_verified_structured_output,
        runtime_available_only=runtime_available_only,
        hardware=hardware,
    )
    return [
        {
            **p.model_dump(mode="json"),
            "capability_summary": p.to_public_capability_summary(),
        }
        for p in profiles
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
def register_qwen_model(
    profile: QwenModelProfile,
    allow_overwrite_same_version: bool = Query(default=False),
) -> dict[str, Any]:
    """Register a new Qwen model profile or version."""
    try:
        stored = get_qwen_model_registry().register(
            profile,
            allow_overwrite_same_version=allow_overwrite_same_version,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "profile_version_conflict", "message": str(exc)},
        ) from exc
    return {
        **stored.model_dump(mode="json"),
        "capability_summary": stored.to_public_capability_summary(),
    }


@router.post("/{model_id:path}/availability")
def update_model_availability(
    model_id: str,
    payload: AvailabilityUpdateRequest,
) -> dict[str, Any]:
    """Update live runtime availability independently of registry presence."""
    try:
        updated = get_qwen_model_registry().update_runtime_availability(
            model_id,
            runtime_reachable=payload.runtime_reachable,
            installed=payload.installed,
            loaded=payload.loaded,
            runtime=payload.runtime,
            error=payload.error,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "model_not_found", "message": str(exc)},
        ) from exc
    return {
        "model_id": updated.model_id,
        "availability": updated.availability.model_dump(mode="json"),
        "is_runtime_available": updated.availability.is_runtime_available,
    }


@router.post("/{model_id:path}/benchmarks", status_code=status.HTTP_201_CREATED)
def add_model_benchmark(
    model_id: str,
    record: BenchmarkRecord,
) -> dict[str, Any]:
    """Attach a benchmark measurement to a registered Qwen model profile."""
    try:
        updated = get_qwen_model_registry().record_benchmark(model_id, record)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "model_not_found", "message": str(exc)},
        ) from exc
    return {
        "model_id": updated.model_id,
        "benchmark_count": len(updated.benchmark_results),
        "latest_benchmark": updated.benchmark_results[-1].model_dump(mode="json"),
    }


@router.post("/{model_id:path}/compatibility")
def evaluate_hardware_compatibility(
    model_id: str,
    payload: HardwareCompatibilityRequest,
) -> dict[str, Any]:
    """Evaluate hardware compatibility for a registered Qwen model profile."""
    profile = get_qwen_model_registry().get(model_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "model_not_found",
                "message": f"Qwen model '{model_id}' not found.",
            },
        )
    compatible, reasons = profile.check_hardware_compatibility(
        payload.hardware,
        context_tokens=payload.context_tokens,
    )
    return {
        "model_id": profile.model_id,
        "profile_version": profile.profile_version,
        "hardware": payload.hardware.name,
        "compatible": compatible,
        "reasons": reasons,
    }


@router.get("/{model_id:path}")
def get_qwen_model(
    model_id: str,
    version: str | None = Query(default=None),
) -> dict[str, Any]:
    """Get a registered Qwen model profile, its versions, and safe capability summary."""
    registry = get_qwen_model_registry()
    profile = registry.get(model_id, version=version)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "model_not_found",
                "message": f"Qwen model '{model_id}' not found.",
            },
        )
    return {
        **profile.model_dump(mode="json"),
        "available_versions": registry.list_versions(model_id),
        "capability_summary": profile.to_public_capability_summary(),
    }
