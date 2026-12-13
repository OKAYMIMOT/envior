"""Tests for PR 2.1 — RBAC, Sliding-Window Rate Limiter & Secret Redaction."""

from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.security import rate_limiter, redact_secrets, safe_resolve_path


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    db_file = str(tmp_path / "test_pr2_1.db")
    monkeypatch.setenv("ENVIOR_DB_PATH", db_file)
    monkeypatch.setenv("ENVIOR_APP_DB_PATH", db_file)
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", db_file, raising=False)
    monkeypatch.setattr(db, "DB_PATH", db_file, raising=False)
    db.init_db(db_file)
    rate_limiter.reset()
    yield
    rate_limiter.reset()


def test_viewer_cannot_post_discrepancy_returns_403():
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/discrepancies",
            headers={"X-Tenant-ID": "tenant-a", "X-Role": "viewer"},
            json={
                "tenant_id": "tenant-a",
                "title": "Unauthorized write attempt",
                "severity": "medium",
            },
        )
    assert resp.status_code == 403
    assert resp.json()["code"] == "http_error"


def test_rate_limiter_triggers_429_after_threshold():
    with TestClient(app) as client:
        for i in range(60):
            resp = client.get(
                "/api/v1/discrepancies",
                headers={"X-Tenant-ID": "tenant-rate", "X-Role": "viewer"},
                params={"tenant_id": "tenant-rate"},
            )
            assert resp.status_code == 200, f"Request {i} failed unexpectedly"

        blocked = client.get(
            "/api/v1/discrepancies",
            headers={"X-Tenant-ID": "tenant-rate", "X-Role": "viewer"},
            params={"tenant_id": "tenant-rate"},
        )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    assert blocked.json()["code"] == "rate_limit_exceeded"


def test_bearer_token_redacted_from_logs():
    raw = "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secret.sig api_key=supersecret123"
    cleaned = redact_secrets(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
    assert "supersecret123" not in cleaned
    assert "Bearer [REDACTED]" in cleaned
    assert "api_key=[REDACTED]" in cleaned


def test_path_traversal_blocked(tmp_path: Path):
    base = tmp_path / "sandbox"
    base.mkdir()
    safe = safe_resolve_path(base, "subdir/file.txt")
    assert safe.is_relative_to(base.resolve())

    with pytest.raises(HTTPException) as exc_info:
        safe_resolve_path(base, "../../etc/passwd")
    assert exc_info.value.status_code == 400
