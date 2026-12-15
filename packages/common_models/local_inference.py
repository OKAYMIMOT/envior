"""PR IA-06 — Data models for Local Qwen Inference Adapter."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class InferenceErrorCode(StrEnum):
    """Normalized error codes returned by local inference adapters."""

    CONNECTION_ERROR = "connection_error"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    MODEL_NOT_FOUND = "model_not_found"
    INVALID_REQUEST = "invalid_request"
    INVALID_STRUCTURED_OUTPUT = "invalid_structured_output"
    PROVIDER_ERROR = "provider_error"
    UNAVAILABLE = "unavailable"


class InferenceError(BaseModel):
    """Structured, provider-normalized inference error."""

    code: InferenceErrorCode
    message: str
    provider: str = "ollama"
    model: str | None = None
    retryable: bool = False
    status_code: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class LocalInferenceConfig(BaseModel):
    """Configuration for a local inference runtime (no hardcoded endpoints required)."""

    provider: str = "ollama"
    base_url: str = "http://localhost:11434"
    default_model: str = "qwen2.5-coder:14b"
    timeout_seconds: float = Field(default=60.0, gt=0.0)
    qwen_family_prefixes: tuple[str, ...] = ("qwen",)

    @classmethod
    def from_env(
        cls,
        *,
        base_url: str | None = None,
        default_model: str | None = None,
        timeout_seconds: float | None = None,
    ) -> LocalInferenceConfig:
        """Build configuration from environment variables with optional overrides."""
        resolved_url = (
            base_url
            or os.environ.get("OLLAMA_HOST")
            or os.environ.get("ENVIOR_LOCAL_INFERENCE_URL")
            or "http://localhost:11434"
        ).rstrip("/")
        resolved_model = (
            default_model
            or os.environ.get("ENVIOR_LOCAL_MODEL")
            or "qwen2.5-coder:14b"
        ).strip()
        if timeout_seconds is not None:
            resolved_timeout = float(timeout_seconds)
        else:
            raw_timeout = os.environ.get("ENVIOR_LOCAL_TIMEOUT_S", "60")
            try:
                resolved_timeout = max(1.0, float(raw_timeout))
            except ValueError:
                resolved_timeout = 60.0
        return cls(
            base_url=resolved_url,
            default_model=resolved_model,
            timeout_seconds=resolved_timeout,
        )


class DiscoveredModel(BaseModel):
    """A model discovered from the local inference runtime."""

    model_id: str
    family: str = "unknown"
    is_qwen: bool = False
    size_bytes: int | None = None
    parameter_size: str | None = None
    quantization_level: str | None = None
    digest: str | None = None
    modified_at: str | None = None


class InferenceRequest(BaseModel):
    """Normalized request payload for local inference."""

    prompt: str = Field(min_length=1)
    model: str | None = None
    system: str | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, gt=0)
    timeout_seconds: float | None = Field(default=None, gt=0.0)
    response_schema: dict[str, Any] | str | None = None
    options: dict[str, Any] = Field(default_factory=dict)


class InferenceResponse(BaseModel):
    """Normalized response payload from local inference."""

    model: str
    provider: str = "ollama"
    text: str
    structured_output: Any | None = None
    latency_ms: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    done_reason: str | None = None
    error: InferenceError | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


class StreamChunk(BaseModel):
    """Single streaming chunk emitted by a local inference adapter."""

    model: str
    delta: str
    done: bool = False
    done_reason: str | None = None
    error: InferenceError | None = None


class AdapterHealthReport(BaseModel):
    """Runtime health report for the local inference adapter."""

    provider: str = "ollama"
    base_url: str
    healthy: bool
    latency_ms: float = 0.0
    default_model: str
    default_model_available: bool = False
    discovered_models_count: int = 0
    qwen_models: list[str] = Field(default_factory=list)
    checked_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    error: InferenceError | None = None


class ModelAvailabilityReport(BaseModel):
    """Availability report distinguishing configured vs. runtime-present Qwen models."""

    provider: str = "ollama"
    base_url: str
    runtime_reachable: bool
    default_model: str
    default_model_available: bool
    qwen_models: list[DiscoveredModel] = Field(default_factory=list)
    other_models: list[DiscoveredModel] = Field(default_factory=list)
    requested_models: dict[str, bool] = Field(default_factory=dict)
    checked_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    error: InferenceError | None = None
