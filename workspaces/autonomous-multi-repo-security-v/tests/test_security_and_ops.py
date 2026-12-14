"""Unit and API tests for PR 4.1: rate limiting, secret redaction, backup/restore & security report."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.store import TenantStore
from fastapi.testclient import TestClient

from app.main import create_app
from app.security import (
    REDACTED,
    PathTraversalError,
    SlidingWindowRateLimiter,
    redact_mapping,
    redact_secrets,
    safe_resolve_path,
)


def test_sliding_window_rate_limiter_enforces_and_slides() -> None:
    now = [100.0]
    limiter = SlidingWindowRateLimiter(
        max_requests=3,
        window_seconds=10.0,
        clock=lambda: now[0],
    )

    assert limiter.allow("tenant-a").allowed is True
    assert limiter.allow("tenant-a").allowed is True
    third = limiter.allow("tenant-a")
    assert third.allowed is True
    assert third.remaining == 0

    blocked = limiter.allow("tenant-a")
    assert blocked.allowed is False
    assert blocked.remaining == 0
    assert blocked.reset_after > 0

    # Independent key is unaffected
    assert limiter.allow("tenant-b").allowed is True

    # Advance clock past the sliding window
    now[0] += 10.1
    after_window = limiter.allow("tenant-a")
    assert after_window.allowed is True
    assert after_window.remaining == 2

    stats = limiter.stats()
    assert stats["total_allowed"] == 5
    assert stats["total_blocked"] == 1
    assert stats["active_keys"] == 2


def test_secret_redaction_strings_and_mappings() -> None:
    raw = (
        "Authorization: Bearer super_secret_token_12345 "
        "ghp_abcdefghijklmnopqrstuvwxyz123456 "
        "sk_live_abcdefghijklmnopqrstuv "
        "AKIAIOSFODNN7EXAMPLE "
        "api_key=my-secret-key"
    )
    redacted = redact_secrets(raw)
    assert "super_secret_token_12345" not in redacted
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in redacted
    assert "sk_live_abcdefghijklmnopqrstuv" not in redacted
    assert "AKIAIOSFODNN7EXAMPLE" not in redacted
    assert "my-secret-key" not in redacted
    assert f"Bearer {REDACTED}" in redacted

    payload = {
        "Authorization": "Bearer top-secret-bearer",
        "x-api-key": "raw-api-key",
        "nested": {
            "password": "hunter2",
            "note": "Token is Bearer another-secret-999",
        },
        "items": ["safe-value", "token=inline-secret"],
    }
    cleaned = redact_mapping(payload)
    assert cleaned["Authorization"] == f"Bearer {REDACTED}"
    assert cleaned["x-api-key"] == REDACTED
    assert cleaned["nested"]["password"] == REDACTED
    assert "another-secret-999" not in cleaned["nested"]["note"]
    assert cleaned["items"][0] == "safe-value"
    assert "inline-secret" not in cleaned["items"][1]


def test_path_traversal_guard(tmp_path: Path) -> None:
    allowed = safe_resolve_path(tmp_path, "daily/backup-01.sqlite3")
    assert allowed == (tmp_path / "daily" / "backup-01.sqlite3").resolve()

    for bad_path in [
        "",
        "   ",
        "../outside.sqlite3",
        "sub/../../outside.sqlite3",
        "..\\windows-escape.sqlite3",
        "/etc/passwd",
        "\\server\\share\\file.db",
        "C:\\temp\\escape.db",
        "backup.sqlite3\x00.txt",
    ]:
        with pytest.raises(PathTraversalError):
            safe_resolve_path(tmp_path, bad_path)


def test_http_rate_limit_middleware_returns_429(tmp_path: Path) -> None:
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60.0)
    app = create_app(store=TenantStore(":memory:"), rate_limiter=limiter, backup_dir=tmp_path)
    client = TestClient(app)

    headers = {"X-Tenant-Id": "burst-tenant"}
    r1 = client.get("/api/v1/connectors", headers=headers)
    assert r1.status_code == 200
    assert r1.headers["X-RateLimit-Limit"] == "2"
    assert r1.headers["X-RateLimit-Remaining"] == "1"

    r2 = client.get("/api/v1/connectors", headers=headers)
    assert r2.status_code == 200
    assert r2.headers["X-RateLimit-Remaining"] == "0"

    r3 = client.get("/api/v1/connectors", headers=headers)
    assert r3.status_code == 429
    assert "Retry-After" in r3.headers
    assert r3.headers["X-RateLimit-Remaining"] == "0"

    # Health endpoint remains accessible
    assert client.get("/health").status_code == 200


def test_ops_backup_restore_and_traversal_blocking(tmp_path: Path) -> None:
    store = TenantStore(":memory:")
    app = create_app(store=store, backup_dir=tmp_path)
    client = TestClient(app)

    # Ingest a signal so there is state to back up
    ingest_res = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "sec-ops",
            "source": "github_security",
            "records": [],
            "use_synthetic_fallback": True,
        },
    )
    assert ingest_res.status_code == 200
    original_count = ingest_res.json()["ingested_count"]
    assert original_count >= 1

    # Path traversal must be rejected with 400
    bad_backup = client.post(
        "/api/v1/ops/backup",
        json={"filename": "../escape.sqlite3", "tenant_id": "sec-ops"},
    )
    assert bad_backup.status_code == 400

    # Create valid backup
    backup_res = client.post(
        "/api/v1/ops/backup",
        json={"filename": "snapshot.sqlite3", "tenant_id": "sec-ops"},
    )
    assert backup_res.status_code == 200
    backup_body = backup_res.json()
    assert backup_body["status"] == "ok"
    assert backup_body["size_bytes"] > 0
    assert len(backup_body["sha256"]) == 64

    # Delete all signals to simulate data loss
    signals = store.list_signals("sec-ops")
    for sig in signals:
        store.delete_record("sec-ops", "signals", sig["id"])
    assert store.list_signals("sec-ops") == []

    # Missing backup returns 404
    missing_restore = client.post(
        "/api/v1/ops/restore",
        json={"filename": "does-not-exist.sqlite3", "tenant_id": "sec-ops"},
    )
    assert missing_restore.status_code == 404

    # Restore from valid backup recovers all signals
    restore_res = client.post(
        "/api/v1/ops/restore",
        json={"filename": "snapshot.sqlite3", "tenant_id": "sec-ops"},
    )
    assert restore_res.status_code == 200
    assert restore_res.json()["status"] == "ok"
    assert len(store.list_signals("sec-ops")) == original_count


def test_security_report_endpoint_and_header_redaction(tmp_path: Path) -> None:
    app = create_app(store=TenantStore(":memory:"), backup_dir=tmp_path)
    client = TestClient(app)

    res = client.get(
        "/api/v1/ops/security-report",
        params={"tenant_id": "default"},
        headers={"Authorization": "Bearer live-secret-token-98765"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["service"] == "autonomous-multi-repo-security-v"
    assert body["status"] == "hardened"
    assert body["controls"]["rate_limiting"]["enabled"] is True
    assert body["controls"]["secret_redaction"]["enabled"] is True
    assert body["controls"]["path_traversal_guard"]["enabled"] is True
    assert body["controls"]["audit_ledger"]["chain_valid"] is True
    assert len(body["wired_capabilities"]) >= 8

    # Verify Bearer token was redacted in echoed telemetry
    redacted_auth = body["redacted_headers"].get("authorization", "")
    assert "live-secret-token-98765" not in redacted_auth
    assert redacted_auth == f"Bearer {REDACTED}"
