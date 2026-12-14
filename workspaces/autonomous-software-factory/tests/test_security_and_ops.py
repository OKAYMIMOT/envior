"""Tests for PR 4.1 — Rate limiting, secret redaction, backup/restore & security report."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.config import Settings
from app.store import PersistentStore
from fastapi.testclient import TestClient

from app.main import create_app
from app.security import (
    REDACTED,
    PathTraversalError,
    SlidingWindowRateLimiter,
    redact_payload,
    redact_secrets,
    validate_safe_path,
)


def test_sliding_window_rate_limiter_unit() -> None:
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=10.0)

    allowed1, rem1, retry1 = limiter.allow("client-a", now=100.0)
    assert (allowed1, rem1, retry1) == (True, 1, 0.0)

    allowed2, rem2, retry2 = limiter.allow("client-a", now=101.0)
    assert (allowed2, rem2, retry2) == (True, 0, 0.0)

    # Third request within 10s window is blocked
    allowed3, rem3, retry3 = limiter.allow("client-a", now=102.0)
    assert allowed3 is False
    assert rem3 == 0
    assert retry3 == pytest.approx(8.0, abs=0.01)

    # Different client is unaffected
    allowed_b, rem_b, _ = limiter.allow("client-b", now=102.0)
    assert (allowed_b, rem_b) == (True, 1)

    # After window slides past 110.0, client-a is allowed again
    allowed4, rem4, _ = limiter.allow("client-a", now=110.5)
    assert (allowed4, rem4) == (True, 0)

    stats = limiter.stats()
    assert stats["total_allowed"] == 4
    assert stats["total_blocked"] == 1


def test_http_rate_limiting_and_health_exemption(tmp_path: Path) -> None:
    cfg = Settings(
        db_path=":memory:",
        backup_dir=str(tmp_path / "backups"),
        rate_limit_max_requests=2,
        rate_limit_window_seconds=60.0,
    )
    app = create_app(settings=cfg, store=PersistentStore(":memory:"))
    client = TestClient(app)

    headers = {"X-Forwarded-For": "10.0.0.42"}
    r1 = client.get("/api/v1/ops/security-report", headers=headers)
    assert r1.status_code == 200
    assert r1.headers["X-RateLimit-Limit"] == "2"
    assert r1.headers["X-RateLimit-Remaining"] == "1"

    r2 = client.get("/api/v1/ops/security-report", headers=headers)
    assert r2.status_code == 200
    assert r2.headers["X-RateLimit-Remaining"] == "0"

    r3 = client.get("/api/v1/ops/security-report", headers=headers)
    assert r3.status_code == 429
    assert "Retry-After" in r3.headers
    assert r3.headers["X-RateLimit-Remaining"] == "0"

    # Health endpoint remains exempt from rate limiting
    rh = client.get("/health", headers=headers)
    assert rh.status_code == 200


def test_bearer_token_and_secret_redaction() -> None:
    raw = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secretpayload.sig "
        "api_key=my_super_secret_123 token:tok_abc sk-proj-1234567890abcdef"
    )
    redacted = redact_secrets(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "my_super_secret_123" not in redacted
    assert "tok_abc" not in redacted
    assert "sk-proj-1234567890abcdef" not in redacted
    assert f"Bearer {REDACTED}" in redacted

    payload = {
        "authorization": "Bearer top-secret-jwt",
        "nested": {
            "api_key": "live-key-999",
            "note": "sent with Bearer another-secret-token",
            "safe": "hello",
        },
        "items": ["password=hunter2", 42],
    }
    clean = redact_payload(payload)
    assert clean["authorization"] == f"Bearer {REDACTED}"
    assert clean["nested"]["api_key"] == REDACTED
    assert clean["nested"]["note"] == f"sent with Bearer {REDACTED}"
    assert clean["nested"]["safe"] == "hello"
    assert clean["items"] == [f"password={REDACTED}", 42]


def test_path_traversal_guard(tmp_path: Path) -> None:
    base = tmp_path / "sandbox"
    base.mkdir()

    safe = validate_safe_path(base, "snap-1.sqlite3")
    assert safe == (base / "snap-1.sqlite3").resolve()

    nested = validate_safe_path(base, "daily/snap-2.sqlite3")
    assert nested == (base / "daily" / "snap-2.sqlite3").resolve()

    with pytest.raises(PathTraversalError):
        validate_safe_path(base, "../escape.sqlite3")

    with pytest.raises(PathTraversalError):
        validate_safe_path(base, "nested/../../escape.sqlite3")

    with pytest.raises(PathTraversalError):
        validate_safe_path(base, str(tmp_path / "outside.sqlite3"))

    with pytest.raises(PathTraversalError):
        validate_safe_path(base, "bad\x00name.sqlite3")

    with pytest.raises(PathTraversalError):
        validate_safe_path(base, "   ")


def test_backup_and_restore_roundtrip_and_guards(tmp_path: Path) -> None:
    backup_dir = tmp_path / "backups"
    cfg = Settings(db_path=":memory:", backup_dir=str(backup_dir))
    store = PersistentStore(":memory:")
    app = create_app(settings=cfg, store=store)
    client = TestClient(app)

    # Ingest a signal before backup
    ingest = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "tenant-alpha",
            "source": "webhook",
            "use_synthetic_fallback": True,
        },
    )
    assert ingest.status_code == 200
    initial_count = ingest.json()["ingested"]
    assert initial_count >= 1

    # Create backup
    b_resp = client.post("/api/v1/ops/backup", json={"filename": "checkpoint.sqlite3"})
    assert b_resp.status_code == 200
    b_data = b_resp.json()
    assert b_data["filename"] == "checkpoint.sqlite3"
    assert len(b_data["sha256"]) == 64
    assert b_data["size_bytes"] > 0

    # Mutate store by ingesting another batch
    client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "tenant-alpha",
            "source": "webhook",
            "records": [{"id": "extra-sig-1", "event": "post_backup_event"}],
        },
    )
    after_mut = client.get("/api/v1/signals", params={"tenant_id": "tenant-alpha"}).json()
    assert after_mut["count"] == initial_count + 1

    # Restore rejects bad checksum
    bad_chk = client.post(
        "/api/v1/ops/restore",
        json={"filename": "checkpoint.sqlite3", "expected_sha256": "0" * 64},
    )
    assert bad_chk.status_code == 400

    # Restore rejects path traversal
    bad_path = client.post(
        "/api/v1/ops/restore",
        json={"filename": "../../etc/passwd"},
    )
    assert bad_path.status_code == 400

    # Backup rejects path traversal
    bad_backup = client.post(
        "/api/v1/ops/backup",
        json={"filename": "../escape.sqlite3"},
    )
    assert bad_backup.status_code == 400

    # Restore succeeds with valid checksum and reverts store state
    r_resp = client.post(
        "/api/v1/ops/restore",
        json={"filename": "checkpoint.sqlite3", "expected_sha256": b_data["sha256"]},
    )
    assert r_resp.status_code == 200
    assert r_resp.json()["restored"] is True

    restored_signals = client.get("/api/v1/signals", params={"tenant_id": "tenant-alpha"}).json()
    assert restored_signals["count"] == initial_count


def test_security_report_endpoint(tmp_path: Path) -> None:
    cfg = Settings(db_path=":memory:", backup_dir=str(tmp_path / "backups"))
    app = create_app(settings=cfg, store=PersistentStore(":memory:"))
    client = TestClient(app)

    resp = client.get("/api/v1/ops/security-report")
    assert resp.status_code == 200
    data = resp.json()
    assert data["service"] == "autonomous-software-factory"
    assert data["posture"] == "hardened"
    assert data["controls"]["rate_limiting"]["enabled"] is True
    assert data["controls"]["secret_redaction"]["bearer_token_redaction"] is True
    assert data["controls"]["path_traversal_guard"]["enabled"] is True
    assert data["controls"]["cors_and_iframe_csp"]["private_network_header"] is True
    assert data["findings"] == {"critical": 0, "high": 0, "medium": 0, "low": 0}
    assert "instructor-api-subsystem" in data["wired_l3_capabilities"]
