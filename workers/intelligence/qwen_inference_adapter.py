"""PR IA-06 — Local Qwen Inference Adapter (Ollama-backed, provider-replaceable)."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any, Protocol, runtime_checkable

from packages.common_models.local_inference import (
    AdapterHealthReport,
    DiscoveredModel,
    InferenceError,
    InferenceErrorCode,
    InferenceRequest,
    InferenceResponse,
    LocalInferenceConfig,
    ModelAvailabilityReport,
    StreamChunk,
)


class CancellationToken:
    """Thread-safe cooperative cancellation token for inference and streaming."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._reason: str | None = None

    def cancel(self, reason: str = "Request cancelled by caller.") -> None:
        self._reason = reason
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str:
        return self._reason or "Request cancelled."


class LocalInferenceException(RuntimeError):
    """Exception carrying a structured, provider-normalized InferenceError."""

    def __init__(self, error: InferenceError) -> None:
        self.error = error
        super().__init__(f"[{error.code}] {error.message}")


@runtime_checkable
class LocalInferenceAdapter(Protocol):
    """Replaceable interface for local model inference runtimes."""

    @property
    def config(self) -> LocalInferenceConfig: ...

    def discover_models(self, *, qwen_only: bool = False) -> list[DiscoveredModel]: ...

    def health_check(self) -> AdapterHealthReport: ...

    def report_model_availability(
        self,
        requested_models: list[str] | None = None,
    ) -> ModelAvailabilityReport: ...

    def infer(
        self,
        request: InferenceRequest,
        *,
        cancel_token: CancellationToken | None = None,
    ) -> InferenceResponse: ...

    def stream(
        self,
        request: InferenceRequest,
        *,
        cancel_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]: ...

    def as_gateway_callable(self, *, model: str | None = None) -> Callable[[str], str]: ...


def _is_qwen_model(model_id: str, family: str, prefixes: tuple[str, ...]) -> bool:
    mid = model_id.lower()
    fam = family.lower()
    return any(mid.startswith(p) or p in fam for p in prefixes)


def _model_matches(target: str, discovered_names: set[str]) -> bool:
    if target in discovered_names:
        return True
    return ":" not in target and f"{target}:latest" in discovered_names


class OllamaQwenAdapter:
    """Local Qwen inference adapter backed by the Ollama HTTP API."""

    def __init__(
        self,
        config: LocalInferenceConfig | None = None,
        *,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        self._config = config or LocalInferenceConfig.from_env()
        self._opener = opener or urllib.request.urlopen

    @property
    def config(self) -> LocalInferenceConfig:
        return self._config

    def _normalize_error(
        self,
        exc: Exception,
        *,
        model: str | None = None,
    ) -> InferenceError:
        if isinstance(exc, LocalInferenceException):
            return exc.error
        if isinstance(exc, urllib.error.HTTPError):
            status = exc.code
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                body = str(exc.reason)
            lower_body = body.lower()
            if status == 404 or "not found" in lower_body:
                return InferenceError(
                    code=InferenceErrorCode.MODEL_NOT_FOUND,
                    message=f"Model '{model or self._config.default_model}' not found in Ollama.",
                    provider=self._config.provider,
                    model=model,
                    retryable=False,
                    status_code=status,
                    details={"raw": body[:500]},
                )
            if status == 400:
                return InferenceError(
                    code=InferenceErrorCode.INVALID_REQUEST,
                    message=f"Invalid inference request: {body[:300] or exc.reason}",
                    provider=self._config.provider,
                    model=model,
                    retryable=False,
                    status_code=status,
                    details={"raw": body[:500]},
                )
            return InferenceError(
                code=InferenceErrorCode.PROVIDER_ERROR,
                message=f"Ollama HTTP {status}: {body[:300] or exc.reason}",
                provider=self._config.provider,
                model=model,
                retryable=status >= 500,
                status_code=status,
                details={"raw": body[:500]},
            )
        if isinstance(exc, (TimeoutError, socket.timeout)):
            return InferenceError(
                code=InferenceErrorCode.TIMEOUT,
                message=f"Local inference request timed out: {exc}",
                provider=self._config.provider,
                model=model,
                retryable=True,
            )
        if isinstance(exc, urllib.error.URLError):
            reason = exc.reason
            if isinstance(reason, (TimeoutError, socket.timeout)):
                return InferenceError(
                    code=InferenceErrorCode.TIMEOUT,
                    message=f"Local inference request timed out: {reason}",
                    provider=self._config.provider,
                    model=model,
                    retryable=True,
                )
            return InferenceError(
                code=InferenceErrorCode.CONNECTION_ERROR,
                message=f"Unable to reach Ollama at {self._config.base_url}: {reason}",
                provider=self._config.provider,
                model=model,
                retryable=True,
            )
        return InferenceError(
            code=InferenceErrorCode.PROVIDER_ERROR,
            message=str(exc),
            provider=self._config.provider,
            model=model,
            retryable=False,
        )

    def _build_generate_payload(
        self,
        request: InferenceRequest,
        *,
        stream: bool,
    ) -> tuple[str, dict[str, Any]]:
        model_id = (request.model or self._config.default_model).strip()
        payload: dict[str, Any] = {
            "model": model_id,
            "prompt": request.prompt,
            "stream": stream,
        }
        if request.system:
            payload["system"] = request.system
        if request.response_schema is not None:
            payload["format"] = request.response_schema
        options = dict(request.options)
        if request.temperature is not None:
            options["temperature"] = request.temperature
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens
        if options:
            payload["options"] = options
        return model_id, payload

    def discover_models(self, *, qwen_only: bool = False) -> list[DiscoveredModel]:
        """Discover models installed in the local Ollama runtime via /api/tags."""
        req = urllib.request.Request(
            f"{self._config.base_url}/api/tags",
            headers={"Accept": "application/json"},
            method="GET",
        )
        discovery_timeout = min(self._config.timeout_seconds, 2.5)
        try:
            with self._opener(req, timeout=discovery_timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            raise LocalInferenceException(self._normalize_error(exc)) from exc

        models: list[DiscoveredModel] = []
        for item in raw.get("models", []):
            name = str(item.get("name") or item.get("model") or "").strip()
            if not name:
                continue
            details = item.get("details") or {}
            family = str(details.get("family") or "unknown")
            is_qwen = _is_qwen_model(name, family, self._config.qwen_family_prefixes)
            if qwen_only and not is_qwen:
                continue
            models.append(
                DiscoveredModel(
                    model_id=name,
                    family=family,
                    is_qwen=is_qwen,
                    size_bytes=item.get("size"),
                    parameter_size=details.get("parameter_size"),
                    quantization_level=details.get("quantization_level"),
                    digest=item.get("digest"),
                    modified_at=item.get("modified_at"),
                )
            )
        return models

    def health_check(self) -> AdapterHealthReport:
        """Check actual runtime availability and installed Qwen models."""
        t0 = time.perf_counter()
        try:
            discovered = self.discover_models(qwen_only=False)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            names = {m.model_id for m in discovered}
            qwen_names = [m.model_id for m in discovered if m.is_qwen]
            return AdapterHealthReport(
                provider=self._config.provider,
                base_url=self._config.base_url,
                healthy=True,
                latency_ms=latency_ms,
                default_model=self._config.default_model,
                default_model_available=_model_matches(self._config.default_model, names),
                discovered_models_count=len(discovered),
                qwen_models=qwen_names,
            )
        except LocalInferenceException as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return AdapterHealthReport(
                provider=self._config.provider,
                base_url=self._config.base_url,
                healthy=False,
                latency_ms=latency_ms,
                default_model=self._config.default_model,
                default_model_available=False,
                discovered_models_count=0,
                qwen_models=[],
                error=exc.error,
            )

    def report_model_availability(
        self,
        requested_models: list[str] | None = None,
    ) -> ModelAvailabilityReport:
        """Report which Qwen and requested models are actually available in the runtime."""
        requested = requested_models or []
        try:
            discovered = self.discover_models(qwen_only=False)
            names = {m.model_id for m in discovered}
            return ModelAvailabilityReport(
                provider=self._config.provider,
                base_url=self._config.base_url,
                runtime_reachable=True,
                default_model=self._config.default_model,
                default_model_available=_model_matches(self._config.default_model, names),
                qwen_models=[m for m in discovered if m.is_qwen],
                other_models=[m for m in discovered if not m.is_qwen],
                requested_models={m: _model_matches(m, names) for m in requested},
            )
        except LocalInferenceException as exc:
            return ModelAvailabilityReport(
                provider=self._config.provider,
                base_url=self._config.base_url,
                runtime_reachable=False,
                default_model=self._config.default_model,
                default_model_available=False,
                requested_models={m: False for m in requested},
                error=exc.error,
            )

    def infer(
        self,
        request: InferenceRequest,
        *,
        cancel_token: CancellationToken | None = None,
    ) -> InferenceResponse:
        """Execute a synchronous local inference request with normalized errors."""
        model_id, payload = self._build_generate_payload(request, stream=False)
        if cancel_token is not None and cancel_token.is_cancelled:
            err = InferenceError(
                code=InferenceErrorCode.CANCELLED,
                message=cancel_token.reason,
                provider=self._config.provider,
                model=model_id,
                retryable=False,
            )
            raise LocalInferenceException(err)

        timeout = request.timeout_seconds or self._config.timeout_seconds
        req = urllib.request.Request(
            f"{self._config.base_url}/api/generate",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with self._opener(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            raise LocalInferenceException(self._normalize_error(exc, model=model_id)) from exc

        if cancel_token is not None and cancel_token.is_cancelled:
            err = InferenceError(
                code=InferenceErrorCode.CANCELLED,
                message=cancel_token.reason,
                provider=self._config.provider,
                model=model_id,
                retryable=False,
            )
            raise LocalInferenceException(err)

        text = str(data.get("response", ""))
        structured: Any | None = None
        if request.response_schema is not None:
            try:
                structured = json.loads(text)
            except json.JSONDecodeError as exc:
                err = InferenceError(
                    code=InferenceErrorCode.INVALID_STRUCTURED_OUTPUT,
                    message=f"Model returned invalid JSON for structured output: {exc}",
                    provider=self._config.provider,
                    model=model_id,
                    retryable=True,
                    details={"raw_output": text[:500]},
                )
                raise LocalInferenceException(err) from exc

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return InferenceResponse(
            model=str(data.get("model") or model_id),
            provider=self._config.provider,
            text=text,
            structured_output=structured,
            latency_ms=latency_ms,
            prompt_tokens=data.get("prompt_eval_count"),
            completion_tokens=data.get("eval_count"),
            done_reason=data.get("done_reason"),
        )

    def infer_structured(
        self,
        prompt: str,
        *,
        response_schema: dict[str, Any] | str = "json",
        model: str | None = None,
        system: str | None = None,
        timeout_seconds: float | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> InferenceResponse:
        """Convenience wrapper for structured JSON / JSON-Schema inference."""
        req = InferenceRequest(
            prompt=prompt,
            model=model,
            system=system,
            response_schema=response_schema,
            timeout_seconds=timeout_seconds,
        )
        return self.infer(req, cancel_token=cancel_token)

    def stream(
        self,
        request: InferenceRequest,
        *,
        cancel_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]:
        """Stream NDJSON inference chunks from Ollama with cooperative cancellation."""
        model_id, payload = self._build_generate_payload(request, stream=True)
        if cancel_token is not None and cancel_token.is_cancelled:
            err = InferenceError(
                code=InferenceErrorCode.CANCELLED,
                message=cancel_token.reason,
                provider=self._config.provider,
                model=model_id,
                retryable=False,
            )
            raise LocalInferenceException(err)

        timeout = request.timeout_seconds or self._config.timeout_seconds
        req = urllib.request.Request(
            f"{self._config.base_url}/api/generate",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            resp = self._opener(req, timeout=timeout)
        except Exception as exc:
            raise LocalInferenceException(self._normalize_error(exc, model=model_id)) from exc

        try:
            with resp:
                for raw_line in resp:
                    if cancel_token is not None and cancel_token.is_cancelled:
                        err = InferenceError(
                            code=InferenceErrorCode.CANCELLED,
                            message=cancel_token.reason,
                            provider=self._config.provider,
                            model=model_id,
                            retryable=False,
                        )
                        raise LocalInferenceException(err)
                    line = (
                        raw_line.decode("utf-8").strip()
                        if isinstance(raw_line, bytes)
                        else str(raw_line).strip()
                    )
                    if not line:
                        continue
                    chunk_data = json.loads(line)
                    yield StreamChunk(
                        model=str(chunk_data.get("model") or model_id),
                        delta=str(chunk_data.get("response", "")),
                        done=bool(chunk_data.get("done", False)),
                        done_reason=chunk_data.get("done_reason"),
                    )
        except LocalInferenceException:
            raise
        except Exception as exc:
            raise LocalInferenceException(self._normalize_error(exc, model=model_id)) from exc

    def as_gateway_callable(self, *, model: str | None = None) -> Callable[[str], str]:
        """Return a ModelGateway-compatible `Callable[[str], str]` backed by this adapter."""

        def _call(prompt: str) -> str:
            response = self.infer(InferenceRequest(prompt=prompt, model=model))
            return response.text

        return _call


def get_default_qwen_adapter(
    *,
    base_url: str | None = None,
    default_model: str | None = None,
    timeout_seconds: float | None = None,
) -> OllamaQwenAdapter:
    """Create an OllamaQwenAdapter configured from environment variables."""
    cfg = LocalInferenceConfig.from_env(
        base_url=base_url,
        default_model=default_model,
        timeout_seconds=timeout_seconds,
    )
    return OllamaQwenAdapter(config=cfg)
