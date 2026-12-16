"""Unit and API tests for PR 1.1 — 5.1 CI and security."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security_transport import (
    ALLOWED_GEMINI_HOSTS,
    UnsafeTransportError,
    build_gemini_endpoint,
    deterministic_fallback,
    redact_secrets,
    validate_ai_response_payload,
    validate_https_url,
    validate_model_name,
)

client = TestClient(app)


def test_health_endpoint_and_security_headers() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["cache-control"] == "no-store"


def test_ui_security_dashboard_renders() -> None:
    response = client.get("/ui/security")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Harborlight" in response.text
    assert "bandit-b310-transport" in response.text


def test_security_status_and_checks_api() -> None:
    status_resp = client.get("/api/v1/security/status")
    assert status_resp.status_code == 200
    data = status_resp.json()
    assert data["pr"] == "PR 1.1"
    assert data["gate_status"] == "pass"
    assert data["bandit_b310_remediated"] is True
    assert data["ai_advisory_only"] is True
    assert len(data["checks"]) >= 4

    checks_resp = client.get("/api/v1/security/checks")
    assert checks_resp.status_code == 200
    assert len(checks_resp.json()) == len(data["checks"])


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://generativelanguage.googleapis.com/v1beta/models",
        "file:///etc/passwd",
        "ftp://example.com/data",
        "javascript:alert(1)",
        "https://user:pass@generativelanguage.googleapis.com/v1",
        "",
    ],
)
def test_validate_https_url_blocks_unsafe_schemes_and_credentials(bad_url: str) -> None:
    with pytest.raises(UnsafeTransportError):
        validate_https_url(bad_url, allowed_hosts=ALLOWED_GEMINI_HOSTS)


def test_validate_https_url_blocks_unlisted_host() -> None:
    with pytest.raises(UnsafeTransportError):
        validate_https_url("https://evil.example.com/v1", allowed_hosts=ALLOWED_GEMINI_HOSTS)


def test_build_gemini_endpoint_valid_and_invalid_models() -> None:
    endpoint = build_gemini_endpoint("gemini-2.0-flash")
    assert endpoint == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"

    with pytest.raises(UnsafeTransportError):
        validate_model_name("../secret")
    with pytest.raises(UnsafeTransportError):
        validate_model_name("model?key=leaked")


def test_redact_secrets_and_deterministic_fallback() -> None:
    raw = "Error calling API with api_key=AIzaSyDummyKey1234567890 and x-goog-api-key: supersecret"
    redacted = redact_secrets(raw, secrets=["supersecret"])
    assert "AIzaSyDummyKey1234567890" not in redacted
    assert "supersecret" not in redacted
    assert "[REDACTED]" in redacted

    fb = deterministic_fallback("summarize case", reason="network_unavailable")
    assert fb.ok is True
    assert fb.advisory_only is True
    assert fb.source == "deterministic_fallback"
    assert fb.fallback_reason == "network_unavailable"


def test_validate_ai_response_payload() -> None:
    valid = {"candidates": [{"content": {"parts": [{"text": "Advisory summary."}]}}]}
    assert validate_ai_response_payload(valid) == "Advisory summary."

    with pytest.raises(UnsafeTransportError):
        validate_ai_response_payload({"candidates": []})


def test_validate_url_and_gemini_endpoint_api() -> None:
    ok_resp = client.post(
        "/api/v1/security/validate-url",
        json={"url": "https://generativelanguage.googleapis.com/v1beta", "enforce_gemini_host": True},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["valid"] is True

    bad_resp = client.post(
        "/api/v1/security/validate-url",
        json={"url": "file:///etc/hosts", "enforce_gemini_host": False},
    )
    assert bad_resp.status_code == 200
    assert bad_resp.json()["valid"] is False
    assert "HTTPS" in bad_resp.json()["error"]

    gem_resp = client.post("/api/v1/security/gemini-endpoint", json={"model": "gemini-2.0-flash"})
    assert gem_resp.status_code == 200
    assert gem_resp.json()["valid"] is True
    assert "gemini-2.0-flash" in gem_resp.json()["endpoint"]
