"""Unit and live-smoke tests for PR IA-06 — Local Qwen Inference Adapter."""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any

import pytest

from packages.common_models.local_inference import (
    InferenceErrorCode,
    InferenceRequest,
    LocalInferenceConfig,
)
from workers.intelligence.model_gateway import ModelGateway
from workers.intelligence.qwen_inference_adapter import (
    CancellationToken,
    LocalInferenceAdapter,
    LocalInferenceException,
    OllamaQwenAdapter,
    get_default_qwen_adapter,
)


class _FakeHTTPResponse:
    def __init__(self, body: bytes | list[bytes]) -> None:
        self._body = body

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def read(self) -> bytes:
        if isinstance(self._body, list):
            return b"".join(self._body)
        return self._body

    def __iter__(self):
        if isinstance(self._body, list):
            return iter(self._body)
        return iter(self._body.splitlines(keepends=True))


def _make_tags_payload() -> bytes:
    return json.dumps(
        {
            "models": [
                {
                    "name": "qwen2.5-coder:14b",
                    "size": 9_000_000_000,
                    "digest": "abc123",
                    "details": {
                        "family": "qwen2",
                        "parameter_size": "14.8B",
                        "quantization_level": "Q4_K_M",
                    },
                },
                {
                    "name": "qwen4:latest",
                    "size": 4_000_000_000,
                    "details": {
                        "family": "qwen",
                        "parameter_size": "7B",
                        "quantization_level": "Q4_0",
                    },
                },
                {
                    "name": "llama3:8b",
                    "size": 4_500_000_000,
                    "details": {
                        "family": "llama",
                        "parameter_size": "8B",
                        "quantization_level": "Q4_K_M",
                    },
                },
            ]
        }
    ).encode("utf-8")


def test_config_from_env_uses_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:22434/")
    monkeypatch.setenv("ENVIOR_LOCAL_MODEL", "qwen2.5:7b")
    monkeypatch.setenv("ENVIOR_LOCAL_TIMEOUT_S", "45")

    cfg = LocalInferenceConfig.from_env()
    assert cfg.base_url == "http://127.0.0.1:22434"
    assert cfg.default_model == "qwen2.5:7b"
    assert cfg.timeout_seconds == 45.0


def test_adapter_implements_replaceable_protocol() -> None:
    adapter = get_default_qwen_adapter(
        base_url="http://mock:11434", default_model="qwen2.5-coder:14b"
    )
    assert isinstance(adapter, LocalInferenceAdapter)


def test_discover_models_and_qwen_filter() -> None:
    def fake_opener(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        assert req.full_url.endswith("/api/tags")
        return _FakeHTTPResponse(_make_tags_payload())

    adapter = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen2.5-coder:14b"),
        opener=fake_opener,
    )
    all_models = adapter.discover_models(qwen_only=False)
    qwen_models = adapter.discover_models(qwen_only=True)

    assert len(all_models) == 3
    assert [m.model_id for m in qwen_models] == ["qwen2.5-coder:14b", "qwen4:latest"]
    assert all(m.is_qwen for m in qwen_models)


def test_health_check_healthy_and_unhealthy() -> None:
    healthy_adapter = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen2.5-coder:14b"),
        opener=lambda req, timeout=10.0: _FakeHTTPResponse(_make_tags_payload()),
    )
    report = healthy_adapter.health_check()
    assert report.healthy is True
    assert report.default_model_available is True
    assert report.discovered_models_count == 3
    assert "qwen2.5-coder:14b" in report.qwen_models
    assert report.error is None

    def failing_opener(req: Any, timeout: float = 10.0) -> Any:
        raise urllib.error.URLError("connection refused")

    unhealthy_adapter = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen2.5-coder:14b"),
        opener=failing_opener,
    )
    bad_report = unhealthy_adapter.health_check()
    assert bad_report.healthy is False
    assert bad_report.default_model_available is False
    assert bad_report.error is not None
    assert bad_report.error.code == InferenceErrorCode.CONNECTION_ERROR
    assert bad_report.error.retryable is True


def test_report_model_availability() -> None:
    adapter = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen4"),
        opener=lambda req, timeout=10.0: _FakeHTTPResponse(_make_tags_payload()),
    )
    availability = adapter.report_model_availability(
        requested_models=["qwen2.5-coder:14b", "qwen2.5:32b"]
    )
    assert availability.runtime_reachable is True
    assert availability.default_model_available is True  # matches qwen4:latest
    assert len(availability.qwen_models) == 2
    assert len(availability.other_models) == 1
    assert availability.requested_models == {
        "qwen2.5-coder:14b": True,
        "qwen2.5:32b": False,
    }


def test_infer_and_structured_output() -> None:
    captured: list[dict[str, Any]] = []

    def fake_opener(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        payload = json.loads(req.data.decode("utf-8"))
        captured.append(payload)
        if payload.get("format"):
            body = json.dumps(
                {
                    "model": payload["model"],
                    "response": json.dumps({"status": "ok", "score": 0.95}),
                    "prompt_eval_count": 12,
                    "eval_count": 8,
                    "done_reason": "stop",
                }
            ).encode("utf-8")
        else:
            body = json.dumps(
                {
                    "model": payload["model"],
                    "response": "Hello from Qwen",
                    "prompt_eval_count": 5,
                    "eval_count": 4,
                    "done_reason": "stop",
                }
            ).encode("utf-8")
        return _FakeHTTPResponse(body)

    adapter = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen2.5-coder:14b"),
        opener=fake_opener,
    )

    resp = adapter.infer(InferenceRequest(prompt="Say hi", temperature=0.1, max_tokens=32))
    assert resp.ok is True
    assert resp.text == "Hello from Qwen"
    assert resp.prompt_tokens == 5
    assert resp.completion_tokens == 4
    assert captured[0]["options"] == {"temperature": 0.1, "num_predict": 32}

    schema = {"type": "object", "properties": {"status": {"type": "string"}}}
    sresp = adapter.infer_structured("Return JSON", response_schema=schema)
    assert sresp.structured_output == {"status": "ok", "score": 0.95}
    assert captured[1]["format"] == schema


def test_structured_output_invalid_json_raises_normalized_error() -> None:
    def fake_opener(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        return _FakeHTTPResponse(
            json.dumps({"model": "qwen2.5-coder:14b", "response": "not-json"}).encode("utf-8")
        )

    adapter = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen2.5-coder:14b"),
        opener=fake_opener,
    )
    with pytest.raises(LocalInferenceException) as exc_info:
        adapter.infer_structured("Return JSON")
    assert exc_info.value.error.code == InferenceErrorCode.INVALID_STRUCTURED_OUTPUT


def test_streaming_and_cancellation() -> None:
    chunks = [
        json.dumps({"model": "qwen2.5-coder:14b", "response": "Hel", "done": False}).encode("utf-8")
        + b"\n",
        json.dumps(
            {"model": "qwen2.5-coder:14b", "response": "lo", "done": True, "done_reason": "stop"}
        ).encode("utf-8")
        + b"\n",
    ]
    adapter = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen2.5-coder:14b"),
        opener=lambda req, timeout=10.0: _FakeHTTPResponse(chunks),
    )

    collected = list(adapter.stream(InferenceRequest(prompt="Hi")))
    assert "".join(c.delta for c in collected) == "Hello"
    assert collected[-1].done is True

    token = CancellationToken()
    stream_iter = adapter.stream(InferenceRequest(prompt="Hi"), cancel_token=token)
    first = next(stream_iter)
    assert first.delta == "Hel"
    token.cancel("stop streaming")
    with pytest.raises(LocalInferenceException) as exc_info:
        next(stream_iter)
    assert exc_info.value.error.code == InferenceErrorCode.CANCELLED


def test_error_normalization_http_and_timeout() -> None:
    def http_404(req: Any, timeout: float = 10.0) -> Any:
        raise urllib.error.HTTPError(
            req.full_url,
            404,
            "Not Found",
            hdrs={},
            fp=io.BytesIO(b'{"error":"model not found"}'),
        )

    adapter_404 = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen-missing"),
        opener=http_404,
    )
    with pytest.raises(LocalInferenceException) as exc_404:
        adapter_404.infer(InferenceRequest(prompt="hello"))
    assert exc_404.value.error.code == InferenceErrorCode.MODEL_NOT_FOUND
    assert exc_404.value.error.status_code == 404

    def timeout_opener(req: Any, timeout: float = 10.0) -> Any:
        raise TimeoutError("timed out")

    adapter_timeout = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen2.5-coder:14b"),
        opener=timeout_opener,
    )
    with pytest.raises(LocalInferenceException) as exc_to:
        adapter_timeout.infer(InferenceRequest(prompt="hello", timeout_seconds=1.0))
    assert exc_to.value.error.code == InferenceErrorCode.TIMEOUT
    assert exc_to.value.error.retryable is True


def test_model_gateway_integration_with_local_adapter() -> None:
    def fake_opener(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        return _FakeHTTPResponse(
            json.dumps({"model": "qwen2.5-coder:14b", "response": "gateway-ok"}).encode("utf-8")
        )

    adapter = OllamaQwenAdapter(
        LocalInferenceConfig(base_url="http://mock:11434", default_model="qwen2.5-coder:14b"),
        opener=fake_opener,
    )
    gateway = ModelGateway(local_adapter=adapter)
    result = gateway.invoke(task_type="code_review", prompt="Check this function")
    assert result["provider"] == "local"
    assert result["output"] == "gateway-ok"


def test_live_local_qwen_inference_if_ollama_running() -> None:
    """Real inference test against local Ollama Qwen model when runtime is available."""
    adapter = get_default_qwen_adapter(timeout_seconds=10.0)
    health = adapter.health_check()
    if not health.healthy or not health.qwen_models:
        pytest.skip("Local Ollama runtime with Qwen models is not running.")

    target_model = health.qwen_models[0]
    live_adapter = get_default_qwen_adapter(default_model=target_model, timeout_seconds=90.0)
    try:
        resp = live_adapter.infer(
            InferenceRequest(prompt="Reply with OK.", max_tokens=4, temperature=0.0)
        )
    except LocalInferenceException as exc:
        if exc.error.code == InferenceErrorCode.TIMEOUT:
            pytest.skip(f"Local Ollama model '{target_model}' timed out under load.")
        raise

    assert resp.ok is True
    assert resp.provider == "ollama"
    assert isinstance(resp.text, str)
    assert len(resp.text.strip()) > 0
