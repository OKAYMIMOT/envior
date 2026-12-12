"""Tests for PR 1.16: Core security and operational readiness."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app
from packages.discovery_core.security_ops import (
    AuditLogStore,
    BackupManager,
    QuotaManager,
    RateLimiter,
    TelemetryCollector,
    redact_secrets,
    run_security_self_check,
    validate_safe_path,
)


def test_threat_model_and_security_controls() -> None:
    assert redact_secrets("api_key=abc123456") == "api_key=[REDACTED]"
    assert redact_secrets("token: my_secret_token") == "token=[REDACTED]"
    assert validate_safe_path("reports/summary.json") is True
    assert validate_safe_path("../../etc/passwd") is False
    assert validate_safe_path("bad\x00path.txt") is False

    report = run_security_self_check()
    assert report["status"] == "pass"
    assert report["critical_unmitigated_issues"] == 0


def test_rate_limiter_sliding_window() -> None:
    limiter = RateLimiter(max_requests=2, window_seconds=60)
    assert limiter.check("tenant-a", now=100.0).allowed is True
    assert limiter.check("tenant-a", now=110.0).allowed is True
    denied = limiter.check("tenant-a", now=120.0)
    assert denied.allowed is False
    assert denied.retry_after_seconds >= 1
    # Different tenant is unaffected
    assert limiter.check("tenant-b", now=120.0).allowed is True
    # Window expires
    assert limiter.check("tenant-a", now=161.0).allowed is True


def test_quota_manager_enforces_limits() -> None:
    qm = QuotaManager(default_max_requests=2, default_max_storage_bytes=100, default_max_records=1)
    assert qm.consume("t1", "requests", 1) == (True, "ok")
    assert qm.consume("t1", "requests", 1) == (True, "ok")
    assert qm.consume("t1", "requests", 1)[0] is False

    assert qm.consume("t1", "storage_bytes", 80) == (True, "ok")
    assert qm.consume("t1", "storage_bytes", 30)[0] is False

    assert qm.consume("t1", "records", 1) == (True, "ok")
    assert qm.consume("t1", "records", 1)[0] is False


def test_audit_log_and_retention_purge() -> None:
    store = AuditLogStore(retention_days=30)
    now = datetime.now(UTC)
    store.record(
        actor="alice",
        tenant_id="t1",
        action="source.create",
        resource="src-1",
        timestamp=now - timedelta(days=45),
    )
    store.record(
        actor="bob",
        tenant_id="t1",
        action="experiment.create",
        resource="exp-1",
        timestamp=now - timedelta(days=5),
    )
    assert len(store.query(tenant_id="t1")) == 2
    purged = store.purge_expired(now=now)
    assert purged == 1
    remaining = store.query(tenant_id="t1")
    assert len(remaining) == 1
    assert remaining[0].action == "experiment.create"


def test_backup_and_restore_drill() -> None:
    mgr = BackupManager()
    bundle = mgr.create_backup({"sources": ["s1", "s2"], "experiments": ["e1"]})
    restored = mgr.restore_backup(bundle)
    assert restored["restored"] is True
    assert restored["keys"] == ["experiments", "sources"]

    # Tampered payload must fail checksum verification
    tampered = dict(bundle)
    tampered["payload"] = {"sources": ["hacked"]}
    try:
        mgr.restore_backup(tampered)
        raise AssertionError("Expected ValueError on tampered backup")
    except ValueError as exc:
        assert "checksum mismatch" in str(exc).lower()


def test_telemetry_and_cost_snapshot() -> None:
    tc = TelemetryCollector(cost_per_request_unit=0.01)
    tc.record_request(tenant_id="t1", endpoint="/health", status_code=200, latency_ms=12.0)
    tc.record_request(tenant_id="t1", endpoint="/fail", status_code=500, latency_ms=28.0)
    snap = tc.snapshot()
    assert snap["total_requests"] == 2
    assert snap["total_errors"] == 1
    assert snap["error_rate"] == 0.5
    assert snap["avg_latency_ms"] == 20.0
    assert snap["tenant_estimated_cost_usd"]["t1"] == 0.02


def test_ops_api_endpoints_and_security_headers() -> None:
    app = create_app()
    client = TestClient(app)

    sec_resp = client.get("/api/v1/ops/security-report")
    assert sec_resp.status_code == 200
    assert sec_resp.json()["status"] == "pass"
    assert sec_resp.headers["X-Content-Type-Options"] == "nosniff"
    assert sec_resp.headers["X-Frame-Options"] == "DENY"

    backup_resp = client.post("/api/v1/ops/backup", json={"stores_payload": {"k": "v"}})
    assert backup_resp.status_code == 200
    bundle = backup_resp.json()

    restore_resp = client.post("/api/v1/ops/restore", json={"bundle": bundle})
    assert restore_resp.status_code == 200
    assert restore_resp.json()["restored"] is True

    audit_resp = client.get("/api/v1/ops/audit?action=backup.restore")
    assert audit_resp.status_code == 200
    assert len(audit_resp.json()) >= 1

    quota_resp = client.get("/api/v1/ops/quotas/default")
    assert quota_resp.status_code == 200
    assert quota_resp.json()["max_requests"] > 0

    telemetry_resp = client.get("/api/v1/ops/telemetry")
    assert telemetry_resp.status_code == 200
    assert "total_requests" in telemetry_resp.json()
