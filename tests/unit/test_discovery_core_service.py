"""Unit tests for Discovery Core service skeleton (PR 1.1)."""

from __future__ import annotations

import json
import logging

from fastapi import HTTPException
from fastapi.testclient import TestClient

from packages.discovery_contracts.api_contracts import API_VERSION, APIError, APIErrorCode
from packages.discovery_contracts.models import SCHEMA_VERSION
from packages.discovery_core.app import create_app
from packages.discovery_core.config import DiscoveryCoreSettings
from packages.discovery_core.errors import DiscoveryServiceError
from packages.discovery_core.observability import JsonLogFormatter


def test_health_and_version_endpoints() -> None:
    app = create_app(DiscoveryCoreSettings(environment="test"))
    client = TestClient(app)

    for path in ("/health", f"/api/{API_VERSION}/health"):
        resp = client.get(path)
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["service"] == "discovery-core"
        assert body["schema_version"] == SCHEMA_VERSION
        assert body["environment"] == "test"
        assert body["uptime_seconds"] >= 0
        assert "X-Trace-Id" in resp.headers

    for path in ("/version", f"/api/{API_VERSION}/version"):
        resp = client.get(path)
        assert resp.status_code == 200
        body = resp.json()
        assert body["service"] == "discovery-core"
        assert body["api_version"] == API_VERSION
        assert body["schema_version"] == SCHEMA_VERSION
        assert body["envior_control_plane_url"] == "https://enviorlab.app"


def test_readiness_ok_and_degraded() -> None:
    ready_app = create_app(DiscoveryCoreSettings(environment="test"))
    ready_client = TestClient(ready_app)
    resp = ready_client.get("/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"
    assert resp.json()["checks"]["config"] == "ok"

    degraded_app = create_app(
        DiscoveryCoreSettings(environment="test"),
        readiness_checks={"upstream": lambda: (False, "unreachable")},
    )
    degraded_client = TestClient(degraded_app)
    resp = degraded_client.get(f"/api/{API_VERSION}/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "not_ready"
    assert body["checks"]["upstream"] == "unreachable"


def test_trace_id_propagation_and_json_logging() -> None:
    app = create_app(DiscoveryCoreSettings(environment="test"))
    client = TestClient(app)

    resp = client.get("/health", headers={"X-Trace-Id": "trace-abc-123"})
    assert resp.status_code == 200
    assert resp.headers["X-Trace-Id"] == "trace-abc-123"

    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="discovery_core",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    parsed = json.loads(formatter.format(record))
    assert parsed["level"] == "INFO"
    assert parsed["message"] == "hello world"
    assert "timestamp" in parsed


def test_canonical_error_handlers() -> None:
    app = create_app(DiscoveryCoreSettings(environment="test"))

    @app.get("/_test/service-error")
    def _service_error() -> None:
        raise DiscoveryServiceError(
            APIErrorCode.CONFLICT,
            "Duplicate source identifier",
            status_code=409,
            details={"field": "source_id"},
        )

    @app.get("/_test/http-error")
    def _http_error() -> None:
        raise HTTPException(status_code=404, detail="Record not found")

    @app.get("/_test/validation/{item_id}")
    def _validation(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    @app.get("/_test/boom")
    def _boom() -> None:
        raise RuntimeError("unexpected failure")

    client = TestClient(app, raise_server_exceptions=False)

    r1 = client.get("/_test/service-error", headers={"X-Trace-Id": "t-1"})
    assert r1.status_code == 409
    err1 = APIError.model_validate(r1.json())
    assert err1.code == APIErrorCode.CONFLICT
    assert err1.trace_id == "t-1"
    assert err1.details == {"field": "source_id"}

    r2 = client.get("/_test/http-error")
    assert r2.status_code == 404
    err2 = APIError.model_validate(r2.json())
    assert err2.code == APIErrorCode.NOT_FOUND

    r3 = client.get("/_test/validation/not-an-int")
    assert r3.status_code == 422
    err3 = APIError.model_validate(r3.json())
    assert err3.code == APIErrorCode.INVALID_REQUEST

    r4 = client.get("/_test/boom")
    assert r4.status_code == 500
    err4 = APIError.model_validate(r4.json())
    assert err4.code == APIErrorCode.INTERNAL_ERROR
    assert err4.retryable is True


def test_settings_env_override(monkeypatch) -> None:
    monkeypatch.setenv("DISCOVERY_ENVIRONMENT", "staging")
    monkeypatch.setenv("DISCOVERY_PORT", "9091")
    monkeypatch.setenv("DISCOVERY_LOG_LEVEL", "DEBUG")

    cfg = DiscoveryCoreSettings()
    assert cfg.environment == "staging"
    assert cfg.port == 9091
    assert cfg.log_level == "DEBUG"
