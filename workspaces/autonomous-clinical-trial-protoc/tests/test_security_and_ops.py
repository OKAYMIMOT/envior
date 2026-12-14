"""Unit and API tests for PR 4.1 — rate limiting, secret redaction, backup/restore & security report."""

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
    resolve_safe_path,
)


def test_sliding_window_rate_limiter_enforces_and_expires() -> None:
    now = [100.0]
    limiter = SlidingWindowRateLimiter(max_requests=3, window_seconds=10.0, clock=lambda: now[0])

    d1 = limiter.allow("client-a")
    d2 = limiter.allow("client-a")
    d3 = limiter.allow("client-a")
    d4 = limiter.allow("client-a")

    assert d1.allowed is True and d1.remaining == 2
    assert d2.allowed is True and d2.remaining == 1
    assert d3.allowed is True and d3.remaining == 0
    assert d4.allowed is False and d4.remaining == 0
    assert d4.reset_after_seconds > 0

    # Independent key is not affected
    other = limiter.allow("client-b")
    assert other.allowed is True and other.remaining == 2

    # Advance clock past the 10s window
    now[0] += 10.1
    d5 = limiter.allow("client-a")
    assert d5.allowed is True and d5.remaining == 2

    stats = limiter.stats()
    assert stats["total_allowed"] == 5
    assert stats["total_blocked"] == 1
    assert stats["active_keys"] == 2


def test_secret_redaction_bearer_and_nested_mappings() -> None:
    raw = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc123 "
        "with key sk-live_9876543210abcdef and api_key=supersecretvalue"
    )
    sanitized = redact_secrets(raw)
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in sanitized
    assert "sk-live_9876543210abcdef" not in sanitized
    assert "supersecretvalue" not in sanitized
    assert f"Bearer {REDACTED}" in sanitized

    payload = {
        "headers": {
            "Authorization": "Bearer secret-jwt-token-xyz",
            "X-API-Key": "my-api-key",
            "Content-Type": "application/json",
        },
        "nested": [
            {"password": "hunter2", "note": "Bearer another-token-999999"},
        ],
    }
    clean = redact_mapping(payload)
    assert clean["headers"]["Authorization"] == f"Bearer {REDACTED}"
    assert clean["headers"]["X-API-Key"] == REDACTED
    assert clean["headers"]["Content-Type"] == "application/json"
    assert clean["nested"][0]["password"] == REDACTED
    assert "another-token-999999" not in clean["nested"][0]["note"]


def test_path_traversal_guard(tmp_path: Path) -> None:
    safe = resolve_safe_path(tmp_path, "snapshots/trial_backup.db")
    assert safe == (tmp_path / "snapshots" / "trial_backup.db").resolve()

    for bad_path in [
        "../outside.db",
        "snapshots/../../etc/passwd",
        "/etc/passwd",
        "\\windows\\system32\\config",
        "bad\x00name.db",
        "",
        ".",
    ]:
        with pytest.raises(PathTraversalError):
            resolve_safe_path(tmp_path, bad_path)


def test_api_rate_limiting_middleware_returns_429(tmp_path: Path) -> None:
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60.0)
    app = create_app(store=TenantStore(":memory:"), rate_limiter=limiter, backup_dir=tmp_path)
    client = TestClient(app)

    r1 = client.get("/api/v1/connectors")
    r2 = client.get("/api/v1/connectors")
    r3 = client.get("/api/v1/connectors")

    assert r1.status_code == 200
    assert r1.headers["X-RateLimit-Limit"] == "2"
    assert r1.headers["X-RateLimit-Remaining"] == "1"
    assert r2.status_code == 200
    assert r2.headers["X-RateLimit-Remaining"] == "0"
    assert r3.status_code == 429
    assert int(r3.headers["Retry-After"]) >= 1

    # /health is exempt from API rate limiting
    health = client.get("/health")
    assert health.status_code == 200


def test_api_backup_restore_and_traversal_protection(tmp_path: Path) -> None:
    store = TenantStore(":memory:")
    app = create_app(store=store, backup_dir=tmp_path)
    client = TestClient(app)

    ingest = client.post(
        "/api/v1/signals/ingest",
        json={"tenant_id": "tenant-ops", "connector": "edc", "use_synthetic_fallback": True},
    )
    assert ingest.status_code == 200
    initial_count = ingest.json()["ingested_count"]
    assert initial_count > 0

    backup = client.post("/api/v1/ops/backup", json={"filename": "pre_failover.db"})
    assert backup.status_code == 200
    backup_body = backup.json()
    assert backup_body["filename"] == "pre_failover.db"
    assert backup_body["size_bytes"] > 0
    assert len(backup_body["sha256"]) == 64

    # Delete all signals to simulate data loss
    for sig in store.list_signals("tenant-ops"):
        store.delete_record("tenant-ops", "signals", sig["id"], actor="chaos-test")
    assert len(store.list_signals("tenant-ops")) == 0

    # Restore from backup
    restore = client.post("/api/v1/ops/restore", json={"filename": "pre_failover.db"})
    assert restore.status_code == 200
    assert restore.json()["restored"] is True
    assert len(store.list_signals("tenant-ops")) == initial_count

    # Path traversal rejected with 400
    bad_backup = client.post("/api/v1/ops/backup", json={"filename": "../../evil.db"})
    assert bad_backup.status_code == 400

    bad_restore = client.post("/api/v1/ops/restore", json={"filename": "../evil.db"})
    assert bad_restore.status_code == 400

    # Missing backup file returns 404
    missing = client.post("/api/v1/ops/restore", json={"filename": "nonexistent.db"})
    assert missing.status_code == 404


def test_security_report_endpoint(tmp_path: Path) -> None:
    app = create_app(store=TenantStore(":memory:"), backup_dir=tmp_path)
    client = TestClient(app)

    resp = client.get("/api/v1/ops/security-report", params={"tenant_id": "tenant-default"})
    assert resp.status_code == 200
    body = resp.json()

    assert body["service"] == "autonomous-clinical-trial-protoc"
    assert body["status"] == "hardened"
    assert body["findings"] == []
    assert body["controls"]["rate_limiting"]["enabled"] is True
    assert body["controls"]["secret_redaction"]["enabled"] is True
    assert body["controls"]["path_traversal_guard"]["enabled"] is True
    assert body["controls"]["immutable_audit_ledger"]["verified"] is True
    assert body["audit_integrity"]["valid"] is True
    assert "instructor-api-subsystem" in body["wired_capabilities"]
    assert body["rate_limiter"]["total_allowed"] >= 1
