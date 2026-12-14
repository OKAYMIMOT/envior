"""Unit tests for PR 9.1: ENVIOR integration adapter and service identity."""

from __future__ import annotations

import json

import httpx
import pytest

from packages.envior_integration import (
    AuditLogger,
    CredentialProvider,
    EnviorIntegrationAdapter,
    EnviorIntegrationError,
    PermissionDeniedError,
    PermissionScope,
    RetryPolicy,
    ServiceIdentity,
)


def _make_adapter(
    handler,
    scopes: frozenset[PermissionScope] | None = None,
    max_attempts: int = 3,
    secret_token: str = "super-secret-envior-token-123",
) -> tuple[EnviorIntegrationAdapter, AuditLogger, CredentialProvider]:
    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    creds = CredentialProvider(token=secret_token, token_ref="envior-prod-ref")
    identity = ServiceIdentity(
        service_id="discovery-network",
        tenant_id="tenant-alpha",
        allowed_scopes=scopes
        if scopes is not None
        else frozenset({PermissionScope.HEALTH_READ, PermissionScope.CAPABILITY_READ}),
        token_ref=creds.token_ref,
    )
    audit_logger = AuditLogger()
    adapter = EnviorIntegrationAdapter(
        base_url="https://enviorlab.app",
        identity=identity,
        credentials=creds,
        retry_policy=RetryPolicy(max_attempts=max_attempts, backoff_seconds=0.0),
        audit_logger=audit_logger,
        http_client=client,
        sleep_fn=lambda _: None,
    )
    return adapter, audit_logger, creds


def test_authenticated_health_and_capability_checks_without_exposing_credentials():
    seen_auth_headers: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth_headers.append(request.headers.get("Authorization"))
        if request.url.path == "/api/v1/health":
            return httpx.Response(200, json={"status": "ok", "version": "1.2.3"})
        if request.url.path == "/api/v1/capabilities":
            return httpx.Response(
                200,
                json={"capabilities": ["instructor-api-subsystem", "qdrant-client-data-models"]},
            )
        return httpx.Response(404, json={"detail": "not found"})

    secret = "super-secret-envior-token-123"
    adapter, audit_logger, creds = _make_adapter(handler, secret_token=secret)

    health = adapter.health_check()
    caps = adapter.check_capabilities(required_capabilities=["instructor-api-subsystem"])

    assert health.status == "ok"
    assert health.authenticated is True
    assert caps.all_satisfied is True
    assert caps.missing_capabilities == []
    assert seen_auth_headers == [f"Bearer {secret}", f"Bearer {secret}"]

    # Credentials must never leak in repr/str, results, or audit logs
    assert secret not in repr(creds)
    assert secret not in str(creds)
    assert secret not in health.model_dump_json()
    assert secret not in caps.model_dump_json()
    for event in audit_logger.events:
        assert secret not in json.dumps(event.model_dump(mode="json"))


def test_permission_denied_when_scope_missing():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"status": "ok"})

    adapter, audit_logger, _ = _make_adapter(
        handler, scopes=frozenset({PermissionScope.HEALTH_READ})
    )

    with pytest.raises(PermissionDeniedError):
        adapter.check_capabilities()

    assert called is False
    assert len(audit_logger.events) == 1
    assert audit_logger.events[0].status == "denied"
    assert audit_logger.events[0].scope == PermissionScope.CAPABILITY_READ


def test_retries_on_transient_503_and_succeeds():
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503, json={"detail": "unavailable"})
        return httpx.Response(200, json={"status": "ok"})

    adapter, audit_logger, _ = _make_adapter(handler, max_attempts=3)
    result = adapter.health_check()

    assert result.status == "ok"
    assert attempts == 3
    assert audit_logger.events[-1].status == "success"
    assert audit_logger.events[-1].attempt == 3


def test_idempotency_key_returns_cached_result_without_repeat_http_call():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.headers.get("Idempotency-Key") == "idem-9-1"
        return httpx.Response(200, json={"status": "ok"})

    adapter, audit_logger, _ = _make_adapter(handler)
    first = adapter.health_check(idempotency_key="idem-9-1")
    second = adapter.health_check(idempotency_key="idem-9-1")

    assert first == second
    assert calls == 1
    assert [e.status for e in audit_logger.events] == ["success", "idempotent_hit"]


def test_non_retryable_error_fails_immediately():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, json={"detail": "unauthorized"})

    adapter, audit_logger, _ = _make_adapter(handler, max_attempts=3)
    with pytest.raises(EnviorIntegrationError):
        adapter.health_check()

    assert calls == 1
    assert audit_logger.events[-1].status == "error"
