"""FastAPI API routes for P3-04 Adapter and Integration Synthesis."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.adapter_synthesis import AdapterSynthesisRequest
from workers.foundry.adapter_synthesis import (
    L3_VERIFIED_CAPABILITIES,
    AdapterMappingError,
    AdapterSynthesisRegistry,
    SecretLeakError,
)

router = APIRouter(
    prefix="/api/v1/foundry/adapters",
    tags=["adapter-synthesis"],
)

_REGISTRY = AdapterSynthesisRegistry()


def get_adapter_registry() -> AdapterSynthesisRegistry:
    """Return the active in-process AdapterSynthesisRegistry."""
    return _REGISTRY


def reset_adapter_registry() -> None:
    """Reset the in-process AdapterSynthesisRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = AdapterSynthesisRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities available for reuse-first adapter synthesis."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/validate", status_code=status.HTTP_200_OK)
def validate_adapter_contract(request: AdapterSynthesisRequest) -> dict[str, Any]:
    """Validate an adapter synthesis request pre-runtime without generating code."""
    result = get_adapter_registry().validate(request)
    return result.model_dump(mode="json")


@router.post("/synthesize", status_code=status.HTTP_201_CREATED)
def synthesize_adapter_endpoint(request: AdapterSynthesisRequest) -> dict[str, Any]:
    """Synthesize a typed adapter, unit/contract tests, and cost/maintenance report."""
    try:
        synthesized = get_adapter_registry().synthesize_and_record(request)
    except AdapterMappingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "adapter_mapping_invalid",
                "message": str(exc),
                "validation": exc.validation.model_dump(mode="json"),
            },
        ) from exc
    except SecretLeakError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "secret_leak_detected",
                "message": str(exc),
                "findings": exc.findings,
            },
        ) from exc
    return synthesized.model_dump(mode="json")


@router.get("")
def list_synthesized_adapters() -> list[dict[str, Any]]:
    """List summaries and recorded maintenance burden for all synthesized adapters."""
    adapters = get_adapter_registry().list_all()
    return [
        {
            "adapter_name": a.adapter_name,
            "adapter_kind": a.adapter_kind.value,
            "source_component": a.source_component,
            "target_component": a.target_component,
            "reused_capabilities": a.reused_capabilities,
            "maintenance_burden": a.cost_report.maintenance_burden.value,
            "complexity_score": a.cost_report.complexity_score,
            "contract_hash": a.contract_hash,
        }
        for a in adapters
    ]


@router.get("/{adapter_name}")
def get_synthesized_adapter(adapter_name: str) -> dict[str, Any]:
    """Retrieve a synthesized adapter artifact by name."""
    adapter = get_adapter_registry().get(adapter_name)
    if adapter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Synthesized adapter '{adapter_name}' not found.",
        )
    return adapter.model_dump(mode="json")


@router.get("/{adapter_name}/cost")
def get_adapter_cost_report(adapter_name: str) -> dict[str, Any]:
    """Retrieve the recorded cost and maintenance burden report for an adapter."""
    adapter = get_adapter_registry().get(adapter_name)
    if adapter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Synthesized adapter '{adapter_name}' not found.",
        )
    return adapter.cost_report.model_dump(mode="json")
