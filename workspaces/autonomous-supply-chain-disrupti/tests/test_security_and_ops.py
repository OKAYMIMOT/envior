"""Unit and API tests for PR 4.1 — rate limiting, secret redaction, backup/restore & security report."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import (
    REDACTED_VALUE,
    PathTraversalError,
    SlidingWindowRateLimiter,
    redact_mapping,
    redact_secrets,
    safe_resolve_path,
)
from app.store import TenantStore


def test_sliding_window_rate_limiter_enforces_and_resets_window() -> None:
    now = [100.0]
    limiter = SlidingWindowRateLimiter(max_requests=3, window_seconds=10.0, clock=lambda: now[0])

    assert limiter.check("client-a").allowed is True
    assert limiter.check("client-a").remaining == 1
    assert limiter.check("client-a").remaining == 0

    blocked = limiter.check("client-a")
    assert blocked.allowed is False
    assert blocked.remaining == 0
    assert blocked.reset_after_seconds > 0

    # Other keys are isolated
    assert limiter.check("client-b").allowed is True

    # Advance past the sliding window
    now[0] += 10.1
    recovered = limiter.check("client-a")
    assert recovered.allowed is True
    assert recovered.remaining == 2

    stats = limiter.stats()
    assert stats["total_requests"] == 6
    assert stats["blocked_requests"] == 1


def test_api_rate_limit_middleware_returns_429_and_exempts_health(tmp_path: Path) -> None:
    settings = Settings(
        db_path=str(tmp_path / "rl.sqlite"),
        backup_dir=str(tmp_path / "backups"),
        rate_limit_requests=2,
        rate_limit_window_seconds=60.0,
    )
    app = create_app(settings=settings)
    client = TestClient(app)

    r1 = client.get("/api/v1/connectors")
    assert r1.status_code == 200
    assert r1.headers["X-RateLimit-Limit"] == "2"
    assert r1.headers["X-RateLimit-Remaining"] == "1"
    assert r1.headers["X-Content-Type-Options"] == "nosniff"

    r2 = client.get("/api/v1/connectors")
    assert r2.status_code == 200
    assert r2.headers["X-RateLimit-Remaining"] == "0"

    r3 = client.get("/api/v1/connectors")
    assert r3.status_code == 429
    assert int(r3.headers["Retry-After"]) >= 1

    # Health endpoints remain exempt from rate limiting
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/version").status_code == 200


def test_bearer_token_and_secret_redaction() -> None:
    raw = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secret_payload.sig "
        "stripe=sk_live_1234567890abcdef gh=ghp_1234567890abcdef1234 "
        "aws=AKIAIOSFODNN7EXAMPLE"
    )
    cleaned = redact_secrets(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
    assert "sk_live_1234567890abcdef" not in cleaned
    assert "ghp_1234567890abcdef1234" not in cleaned
    assert "AKIAIOSFODNN7EXAMPLE" not in cleaned
    assert f"Bearer {REDACTED_VALUE}" in cleaned

    nested = {
        "headers": {
            "Authorization": "Bearer super-secret-token-123",
            "X-Trace-Id": "trace-42",
        },
        "config": {
            "api_key": "sk-supersecretkey1234567890",
            "password": "hunter2",
            "notes": ["ok", "leaked Bearer abc.def.ghi"],
        },
    }
    redacted = redact_mapping(nested)
    assert redacted["headers"]["Authorization"] == f"Bearer {REDACTED_VALUE}"
    assert redacted["headers"]["X-Trace-Id"] == "trace-42"
    assert redacted["config"]["api_key"] == REDACTED_VALUE
    assert redacted["config"]["password"] == REDACTED_VALUE
    assert redacted["config"]["notes"][1] == f"leaked Bearer {REDACTED_VALUE}"


def test_path_traversal_guard_blocks_escapes_and_allows_safe_paths(tmp_path: Path) -> None:
    safe = safe_resolve_path(tmp_path, "daily/snap-01.sqlite")
    assert safe.is_relative_to(tmp_path.resolve())
    assert safe.name == "snap-01.sqlite"

    for bad in (
        "../outside.sqlite",
        "subdir/../../outside.sqlite",
        "..\\outside.sqlite",
        "/etc/passwd",
        "C:\\Windows\\System32\\cmd.exe",
        "snap\x00.sqlite",
        "",
    ):
        with pytest.raises(PathTraversalError):
            safe_resolve_path(tmp_path, bad)


def test_backup_restore_and_security_report_api(tmp_path: Path) -> None:
    db_file = tmp_path / "main.sqlite"
    backup_dir = tmp_path / "backups"
    settings = Settings(
        db_path=str(db_file),
        backup_dir=str(backup_dir),
        rate_limit_requests=50,
        rate_limit_window_seconds=60.0,
    )
    store = TenantStore(db_path=db_file)
    app = create_app(settings=settings, store=store)
    client = TestClient(app)

    # Seed data via ingestion API
    ingest = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "tenant-ops",
            "source": "erp",
            "records": [],
            "use_synthetic_fallback": True,
            "fallback_limit": 2,
        },
    )
    assert ingest.status_code == 201
    initial_signals = client.get("/api/v1/signals", params={"tenant_id": "tenant-ops"}).json()
    assert initial_signals["count"] == 2
    first_id = initial_signals["signals"][0]["id"]

    # Create backup
    backup_resp = client.post("/api/v1/ops/backup", json={"filename": "snap-1.sqlite"})
    assert backup_resp.status_code == 201
    backup_data = backup_resp.json()
    assert backup_data["filename"] == "snap-1.sqlite"
    assert backup_data["size_bytes"] > 0
    assert len(backup_data["sha256"]) == 64

    # Path traversal rejected on backup & restore
    assert client.post("/api/v1/ops/backup", json={"filename": "../escape.sqlite"}).status_code == 400
    assert client.post("/api/v1/ops/restore", json={"filename": "../escape.sqlite"}).status_code == 400
    assert client.post("/api/v1/ops/restore", json={"filename": "missing.sqlite"}).status_code == 404

    # Mutate store by deleting a signal
    assert store.delete_record("tenant-ops", "signals", first_id, actor="chaos-test") is True
    after_delete = client.get("/api/v1/signals", params={"tenant_id": "tenant-ops"}).json()
    assert after_delete["count"] == 1

    # Restore from backup and verify original state + audit chain
    restore_resp = client.post("/api/v1/ops/restore", json={"filename": "snap-1.sqlite"})
    assert restore_resp.status_code == 200
    assert restore_resp.json()["sha256"] == backup_data["sha256"]

    after_restore = client.get("/api/v1/signals", params={"tenant_id": "tenant-ops"}).json()
    assert after_restore["count"] == 2

    # Security report with tenant audit verification
    report_resp = client.get("/api/v1/ops/security-report", params={"tenant_id": "tenant-ops"})
    assert report_resp.status_code == 200
    report = report_resp.json()
    assert report["service"] == settings.service_name
    assert report["rate_limiter"]["enabled"] is True
    assert report["rate_limiter"]["total_requests"] >= 1
    assert report["secret_redaction"]["enabled"] is True
    assert "bearer_token" in report["secret_redaction"]["patterns_active"]
    assert report["path_traversal_guard"]["enabled"] is True
    assert report["audit_chain_verified"] is True
    assert report["audit_chain_errors"] == []
    assert report["wired_capabilities_count"] == 8
