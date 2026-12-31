"""FastAPI Control Plane API routes for PR 1.7 (LM-03) — Qwen Local Runtime Adapter & Health Checks.

Thin Control Plane router delegating directly to ``workers.intelligence.qwen_inference_adapter``
(``OllamaQwenAdapter`` / ``LocalInferenceAdapter``) without duplicating inference business logic.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from packages.common_models.local_inference import (
    InferenceErrorCode,
    InferenceRequest,
)
from workers.intelligence.qwen_inference_adapter import (
    LocalInferenceAdapter,
    LocalInferenceException,
    get_default_qwen_adapter,
)

L3_REUSED_CAPABILITIES: dict[str, str] = {
    "instructor-container-blueprint": "Containerized structured-output runtime pattern",
    "instructor-data-models": "Structured Pydantic response schema contracts",
    "instructor-api-subsystem": "Structured inference API route conventions",
    "resend-python-container-blueprint": "HTTP client container & retry envelope",
    "openai-swarm-data-models": "Agent-to-model invocation request/response contracts",
    "qdrant-client-data-models": "Local runtime discovery & health payload models",
    "unleash-client-python-container-blueprint": "Feature-flag & runtime config pattern",
    "stripe-python-api-subsystem": "Normalized provider error code mapping",
}

_ERROR_HTTP_STATUS: dict[InferenceErrorCode, int] = {
    InferenceErrorCode.MODEL_NOT_FOUND: 404,
    InferenceErrorCode.INVALID_REQUEST: 400,
    InferenceErrorCode.INVALID_STRUCTURED_OUTPUT: 422,
    InferenceErrorCode.TIMEOUT: 504,
    InferenceErrorCode.CONNECTION_ERROR: 503,
    InferenceErrorCode.CANCELLED: 499,
    InferenceErrorCode.PROVIDER_ERROR: 502,
}

router = APIRouter(
    prefix="/api/v1/local-runtime/qwen",
    tags=["qwen-local-runtime"],
)

_ADAPTER: LocalInferenceAdapter | None = None


def get_qwen_runtime_adapter() -> LocalInferenceAdapter:
    """Return the active in-process LocalInferenceAdapter (defaulting to OllamaQwenAdapter)."""
    global _ADAPTER
    if _ADAPTER is None:
        _ADAPTER = get_default_qwen_adapter()
    return _ADAPTER


def reset_qwen_runtime_adapter(instance: LocalInferenceAdapter | None = None) -> None:
    """Override or reset the in-process LocalInferenceAdapter (used in tests and runtime wiring)."""
    global _ADAPTER
    _ADAPTER = instance


def _raise_http_for_inference_error(exc: LocalInferenceException) -> None:
    status_code = _ERROR_HTTP_STATUS.get(exc.error.code, 502)
    raise HTTPException(
        status_code=status_code,
        detail=exc.error.model_dump(mode="json"),
    ) from exc


class AvailabilityCheckRequest(BaseModel):
    """Request payload for checking availability of specific Qwen / local models."""

    requested_models: list[str] = Field(default_factory=list)


@router.get("/capabilities/l3")
def list_l3_reused_capabilities() -> dict[str, str]:
    """Return L3-verified ENVIOR capabilities reused by PR 1.7 (LM-03)."""
    return L3_REUSED_CAPABILITIES


@router.get("/config")
def get_runtime_config() -> dict[str, Any]:
    """Return active local Qwen runtime adapter configuration."""
    adapter = get_qwen_runtime_adapter()
    return adapter.config.model_dump(mode="json")


@router.get("/health")
def check_runtime_health() -> dict[str, Any]:
    """Run a live health check against the configured local Qwen runtime."""
    adapter = get_qwen_runtime_adapter()
    return adapter.health_check().model_dump(mode="json")


@router.get("/models")
def discover_runtime_models(
    qwen_only: bool = Query(
        default=False, description="Filter results to Qwen-family models only."
    ),
) -> dict[str, Any]:
    """Discover models installed in the local runtime."""
    adapter = get_qwen_runtime_adapter()
    try:
        models = adapter.discover_models(qwen_only=qwen_only)
    except LocalInferenceException as exc:
        _raise_http_for_inference_error(exc)
    return {
        "provider": adapter.config.provider,
        "base_url": adapter.config.base_url,
        "qwen_only": qwen_only,
        "count": len(models),
        "models": [m.model_dump(mode="json") for m in models],
    }


@router.post("/availability")
def check_model_availability(payload: AvailabilityCheckRequest) -> dict[str, Any]:
    """Report which Qwen and requested models are currently available in the local runtime."""
    adapter = get_qwen_runtime_adapter()
    report = adapter.report_model_availability(requested_models=payload.requested_models)
    return report.model_dump(mode="json")


@router.post("/infer")
def run_local_inference(request: InferenceRequest) -> dict[str, Any]:
    """Execute a synchronous local Qwen inference request (including structured JSON output)."""
    adapter = get_qwen_runtime_adapter()
    try:
        response = adapter.infer(request)
    except LocalInferenceException as exc:
        _raise_http_for_inference_error(exc)
    return response.model_dump(mode="json")


@router.post("/stream")
def stream_local_inference(request: InferenceRequest) -> StreamingResponse:
    """Stream NDJSON inference chunks from the local Qwen runtime."""
    adapter = get_qwen_runtime_adapter()
    try:
        chunk_iter = adapter.stream(request)
    except LocalInferenceException as exc:
        _raise_http_for_inference_error(exc)

    def _ndjson_stream() -> Iterator[str]:
        try:
            for chunk in chunk_iter:
                yield json.dumps(chunk.model_dump(mode="json")) + "\n"
        except LocalInferenceException as exc:
            yield json.dumps({"error": exc.error.model_dump(mode="json")}) + "\n"

    return StreamingResponse(_ndjson_stream(), media_type="application/x-ndjson")
