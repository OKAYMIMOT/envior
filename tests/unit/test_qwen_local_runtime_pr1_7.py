"""Unit and API tests for PR 1.7 (LM-03) — Qwen Local Runtime Adapter and Health Checks."""

from __future__ import annotations

import io
import json
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.qwen_local_runtime_routes import (  # noqa: E402
    L3_REUSED_CAPABILITIES,
    reset_qwen_runtime_adapter,
)
from app.qwen_local_runtime_routes import (  # noqa: E402
    router as qwen_local_runtime_router,
)

from packages.common_models.local_inference import (  # noqa: E402
    InferenceError,
    InferenceErrorCode,
    LocalInferenceConfig,
)
from workers.intelligence.model_gateway import ModelGateway  # noqa: E402
from workers.intelligence.qwen_inference_adapter import (  # noqa: E402
    CancellationToken,
    LocalInferenceException,
    OllamaQwenAdapter,
)


class _FakeHTTPResponse:
    def __init__(self, payload: bytes | list[bytes]) -> None:
        self._payload = payload

    def read(self) -> bytes:
        if isinstance(self._payload, list):
            return b"".join(self._payload)
        return self._payload

    def __iter__(self):
        if isinstance(self._payload, list):
            return iter(self._payload)
        return iter(self._payload.splitlines(keepends=True))

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: Any) -> None:
        return None


def _build_test_client(adapter: OllamaQwenAdapter) -> TestClient:
    app = FastAPI()
    app.include_router(qwen_local_runtime_router)
    reset_qwen_runtime_adapter(adapter)
    return TestClient(app)


def _sample_tags_payload() -> bytes:
    return json.dumps(
        {
            "models": [
                {
                    "name": "qwen2.5-coder:14b",
                    "size": 9_000_000_000,
                    "details": {
                        "family": "qwen2",
                        "parameter_size": "14B",
                        "quantization_level": "Q4_K_M",
                    },
                },
                {
                    "name": "qwen2.5:7b",
                    "size": 4_700_000_000,
                    "details": {
                        "family": "qwen2",
                        "parameter_size": "7B",
                        "quantization_level": "Q4_K_M",
                    },
                },
                {
                    "name": "llama3.2:3b",
                    "size": 2_000_000_000,
                    "details": {"family": "llama", "parameter_size": "3B"},
                },
            ]
        }
    ).encode("utf-8")


@pytest.fixture(autouse=True)
def _cleanup_adapter() -> Any:
    yield
    reset_qwen_runtime_adapter(None)


def test_l3_capabilities_and_config_endpoints() -> None:
    cfg = LocalInferenceConfig(
        base_url="http://127.0.0.1:11434",
        default_model="qwen2.5-coder:14b",
        timeout_seconds=45.0,
    )
    client = _build_test_client(OllamaQwenAdapter(config=cfg))

    l3_resp = client.get("/api/v1/local-runtime/qwen/capabilities/l3")
    assert l3_resp.status_code == 200
    assert set(l3_resp.json().keys()) == set(L3_REUSED_CAPABILITIES.keys())

    cfg_resp = client.get("/api/v1/local-runtime/qwen/config")
    assert cfg_resp.status_code == 200
    body = cfg_resp.json()
    assert body["default_model"] == "qwen2.5-coder:14b"
    assert body["timeout_seconds"] == 45.0


def test_health_discovery_and_availability_endpoints() -> None:
    def _opener(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        assert req.full_url.endswith("/api/tags")
        return _FakeHTTPResponse(_sample_tags_payload())

    cfg = LocalInferenceConfig(default_model="qwen2.5-coder:14b")
    client = _build_test_client(OllamaQwenAdapter(config=cfg, opener=_opener))

    health = client.get("/api/v1/local-runtime/qwen/health")
    assert health.status_code == 200
    hdata = health.json()
    assert hdata["healthy"] is True
    assert hdata["default_model_available"] is True
    assert hdata["discovered_models_count"] == 3
    assert "qwen2.5-coder:14b" in hdata["qwen_models"]

    qwen_only = client.get("/api/v1/local-runtime/qwen/models?qwen_only=true")
    assert qwen_only.status_code == 200
    assert qwen_only.json()["count"] == 2

    avail = client.post(
        "/api/v1/local-runtime/qwen/availability",
        json={"requested_models": ["qwen2.5-coder:14b", "qwen2.5:32b"]},
    )
    assert avail.status_code == 200
    adata = avail.json()
    assert adata["runtime_reachable"] is True
    assert adata["requested_models"]["qwen2.5-coder:14b"] is True
    assert adata["requested_models"]["qwen2.5:32b"] is False


def test_health_reports_degraded_when_runtime_unreachable() -> None:
    def _opener(req: Any, timeout: float = 10.0) -> Any:
        raise urllib.error.URLError("connection refused")

    client = _build_test_client(OllamaQwenAdapter(opener=_opener))
    resp = client.get("/api/v1/local-runtime/qwen/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["healthy"] is False
    assert data["error"]["code"] == InferenceErrorCode.CONNECTION_ERROR


def test_infer_structured_and_stream_endpoints() -> None:
    def _opener(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        payload = json.loads(req.data.decode("utf-8"))
        if payload.get("stream"):
            return _FakeHTTPResponse(
                [
                    json.dumps(
                        {"model": payload["model"], "response": "Hello ", "done": False}
                    ).encode("utf-8")
                    + b"\n",
                    json.dumps(
                        {
                            "model": payload["model"],
                            "response": "Qwen",
                            "done": True,
                            "done_reason": "stop",
                        }
                    ).encode("utf-8")
                    + b"\n",
                ]
            )
        if payload.get("format") is not None:
            return _FakeHTTPResponse(
                json.dumps(
                    {
                        "model": payload["model"],
                        "response": json.dumps({"status": "ok", "score": 0.98}),
                        "prompt_eval_count": 12,
                        "eval_count": 9,
                        "done_reason": "stop",
                    }
                ).encode("utf-8")
            )
        return _FakeHTTPResponse(
            json.dumps(
                {
                    "model": payload["model"],
                    "response": "plain reply",
                    "done_reason": "stop",
                }
            ).encode("utf-8")
        )

    cfg = LocalInferenceConfig(default_model="qwen2.5-coder:14b")
    client = _build_test_client(OllamaQwenAdapter(config=cfg, opener=_opener))

    infer_resp = client.post(
        "/api/v1/local-runtime/qwen/infer",
        json={"prompt": "Return JSON", "response_schema": "json"},
    )
    assert infer_resp.status_code == 200
    idata = infer_resp.json()
    assert idata["structured_output"] == {"status": "ok", "score": 0.98}
    assert idata["prompt_tokens"] == 12

    stream_resp = client.post(
        "/api/v1/local-runtime/qwen/stream",
        json={"prompt": "Say hello"},
    )
    assert stream_resp.status_code == 200
    lines = [json.loads(line) for line in stream_resp.text.strip().splitlines()]
    assert "".join(c["delta"] for c in lines) == "Hello Qwen"
    assert lines[-1]["done"] is True


def test_normalized_error_status_mapping() -> None:
    def _not_found_opener(req: Any, timeout: float = 10.0) -> Any:
        raise urllib.error.HTTPError(
            req.full_url, 404, "Not Found", {}, io.BytesIO(b"model 'missing' not found")
        )

    client = _build_test_client(OllamaQwenAdapter(opener=_not_found_opener))
    resp = client.post(
        "/api/v1/local-runtime/qwen/infer",
        json={"prompt": "hi", "model": "missing"},
    )
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == InferenceErrorCode.MODEL_NOT_FOUND

    def _timeout_opener(req: Any, timeout: float = 10.0) -> Any:
        raise TimeoutError("read timed out")

    client = _build_test_client(OllamaQwenAdapter(opener=_timeout_opener))
    resp = client.post("/api/v1/local-runtime/qwen/infer", json={"prompt": "hi"})
    assert resp.status_code == 504
    assert resp.json()["detail"]["code"] == InferenceErrorCode.TIMEOUT


def test_gateway_integration_and_cancellation() -> None:
    def _opener(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        return _FakeHTTPResponse(
            json.dumps({"model": "qwen2.5-coder:14b", "response": "gateway-ok"}).encode("utf-8")
        )

    adapter = OllamaQwenAdapter(
        config=LocalInferenceConfig(default_model="qwen2.5-coder:14b"),
        opener=_opener,
    )
    gateway = ModelGateway(
        local_provider=adapter.as_gateway_callable(model="qwen2.5-coder:14b"),
        local_adapter=adapter,
    )
    assert gateway.local_provider is not None
    assert gateway.local_provider("ping") == "gateway-ok"

    token = CancellationToken()
    token.cancel("caller aborted")
    with pytest.raises(LocalInferenceException) as exc_info:
        adapter.infer(
            __import__(
                "packages.common_models.local_inference", fromlist=["InferenceRequest"]
            ).InferenceRequest(prompt="should not run"),
            cancel_token=token,
        )
    assert isinstance(exc_info.value.error, InferenceError)
    assert exc_info.value.error.code == InferenceErrorCode.CANCELLED
