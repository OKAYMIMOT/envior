"""Tests for PR 1.22 — 9.4 Monitoring and incident response."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.monitoring import (
    REDACTED,
    monitoring_service,
    redact_text,
    redact_value,
    sanitize_correlation_id,
)


@pytest.fixture(autouse=True)
def reset_monitoring():
    monitoring_service.reset()
    yield
    monitoring_service.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_liveness_readiness_and_dependency_health(client: TestClient) -> None:
    live_resp = client.get("/api/v1/monitoring/health/live")
    assert live_resp.status_code == 200
    assert live_resp.json()["status"] == "alive"
    assert "X-Correlation-ID" in live_resp.headers

    ready_resp = client.get("/api/v1/monitoring/health/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json()["ready"] is True

    # Non-critical dependency down should keep readiness 200
    upd_non_crit = client.put(
        "/api/v1/monitoring/dependencies/delivery_provider",
        json={"status": "down", "latency_ms": 0.0, "detail": "SMTP timeout"},
    )
    assert upd_non_crit.status_code == 200
    ready_still = client.get("/api/v1/monitoring/health/ready")
    assert ready_still.status_code == 200
    assert ready_still.json()["ready"] is True

    # Critical dependency down must return 503 not_ready
    upd_crit = client.put(
        "/api/v1/monitoring/dependencies/database",
        json={"status": "down", "latency_ms": 0.0, "detail": "Connection pool exhausted"},
    )
    assert upd_crit.status_code == 200
    not_ready = client.get("/api/v1/monitoring/health/ready")
    assert not_ready.status_code == 503
    body = not_ready.json()
    assert body["ready"] is False
    assert "database" in body["critical_failures"]


def test_structured_logs_correlation_id_and_redaction(client: TestClient) -> None:
    assert sanitize_correlation_id("req-abc-1234") == "req-abc-1234"
    assert sanitize_correlation_id("bad\nheader\rvalue").startswith("corr-")

    cleaned = redact_text(
        "Failed for jane.doe@example.com phone 555-123-4567 Bearer secretTok123 api_key=sk_live_999"
    )
    assert "jane.doe@example.com" not in cleaned
    assert "555-123-4567" not in cleaned
    assert "secretTok123" not in cleaned
    assert "sk_live_999" not in cleaned

    nested = redact_value(
        {"password": "hunter2", "nested": {"phone": "555-222-3333", "ok": "safe"}}
    )
    assert nested["password"] == REDACTED
    assert nested["nested"]["phone"] == REDACTED
    assert nested["nested"]["ok"] == "safe"

    log_resp = client.post(
        "/api/v1/monitoring/logs",
        headers={"X-Correlation-ID": "trace-ops-001"},
        json={
            "level": "error",
            "event": "intake.submit_failed",
            "message": "Error saving household maria@example.com token=xyz123",
            "context": {
                "email": "maria@example.com",
                "authorization": "Bearer abcdef",
                "location": "big-bear-main",
            },
        },
    )
    assert log_resp.status_code == 201
    assert log_resp.headers["X-Correlation-ID"] == "trace-ops-001"
    entry = log_resp.json()["log"]
    assert entry["correlation_id"] == "trace-ops-001"
    assert "maria@example.com" not in entry["message"]
    assert "xyz123" not in entry["message"]
    assert entry["context"]["email"] == REDACTED
    assert entry["context"]["authorization"] == REDACTED
    assert entry["context"]["location"] == "big-bear-main"

    fetched = client.get("/api/v1/monitoring/logs?correlation_id=trace-ops-001")
    assert fetched.status_code == 200
    assert len(fetched.json()["logs"]) == 1

    safe_err = client.post(
        "/api/v1/monitoring/errors/safe-report",
        headers={"X-Correlation-ID": "trace-ops-001"},
        json={
            "error_code": "DB_UNAVAILABLE",
            "public_message": "Service temporarily unavailable for user@example.com",
            "internal_detail": "psycopg2.OperationalError: password=supersecret",
        },
    )
    assert safe_err.status_code == 200
    err_body = safe_err.json()
    assert err_body["correlation_id"] == "trace-ops-001"
    assert "supersecret" not in str(err_body)
    assert "user@example.com" not in err_body["message"]
    assert err_body["internal_detail_redacted"] is True


def test_alerts_for_all_five_categories_and_lifecycle(client: TestClient) -> None:
    eval_resp = client.post(
        "/api/v1/monitoring/alerts/evaluate",
        headers={"X-Correlation-ID": "sig-eval-100"},
        json={
            "app_error_rate_pct": 8.5,
            "db_pool_utilization_pct": 92.0,
            "backup_failed": True,
            "failed_auth_attempts_5m": 14,
            "delivery_failure_rate_pct": 22.0,
        },
    )
    assert eval_resp.status_code == 200
    data = eval_resp.json()
    assert data["triggered_count"] == 5
    categories = {a["category"] for a in data["alerts"]}
    assert categories == {
        "app_failure",
        "database_exhaustion",
        "backup_failure",
        "unusual_auth_activity",
        "delivery_failure",
    }

    first_id = data["alerts"][0]["alert_id"]
    ack_resp = client.post(
        f"/api/v1/monitoring/alerts/{first_id}/acknowledge",
        json={"actor": "ops-lead"},
    )
    assert ack_resp.status_code == 200
    assert ack_resp.json()["alert"]["state"] == "acknowledged"

    res_resp = client.post(
        f"/api/v1/monitoring/alerts/{first_id}/resolve",
        json={"actor": "ops-lead", "resolution_note": "Mitigated and verified"},
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["alert"]["state"] == "resolved"


def test_runbooks_incidents_and_ownership(client: TestClient) -> None:
    rb_resp = client.get("/api/v1/monitoring/runbooks")
    assert rb_resp.status_code == 200
    rb_ids = {rb["runbook_id"] for rb in rb_resp.json()["runbooks"]}
    assert {
        "rb-incident-response",
        "rb-credential-rotation",
        "rb-breach-escalation",
        "rb-service-recovery",
    }.issubset(rb_ids)

    inc_resp = client.post(
        "/api/v1/monitoring/incidents",
        json={
            "title": "Suspected credential leak on delivery webhook",
            "severity": "critical",
            "runbook_id": "rb-credential-rotation",
            "commander": "Harborlight Operations Lead",
            "summary": "Rotating webhook signing secret and auditing access logs.",
        },
    )
    assert inc_resp.status_code == 201
    inc_id = inc_resp.json()["incident"]["incident_id"]

    upd_resp = client.patch(
        f"/api/v1/monitoring/incidents/{inc_id}",
        json={
            "actor": "Harborlight Operations Lead",
            "state": "mitigating",
            "credentials_rotated": True,
            "breach_escalated": True,
            "note": "Secret rotated and security escalation contact notified.",
        },
    )
    assert upd_resp.status_code == 200
    inc = upd_resp.json()["incident"]
    assert inc["state"] == "mitigating"
    assert inc["credentials_rotated"] is True
    assert inc["breach_escalated"] is True
    assert len(inc["timeline"]) == 2

    own_resp = client.get("/api/v1/monitoring/ownership")
    assert own_resp.status_code == 200
    assert own_resp.json()["ownership"]["primary_owner_name"]

    put_own = client.put(
        "/api/v1/monitoring/ownership",
        json={"primary_owner_name": "Elena Vance (Big Bear Ops Lead)"},
    )
    assert put_own.status_code == 200
    assert put_own.json()["ownership"]["primary_owner_name"] == "Elena Vance (Big Bear Ops Lead)"


def test_monitoring_ui_renders(client: TestClient) -> None:
    resp = client.get("/ui/monitoring")
    assert resp.status_code == 200
    assert "PR 1.22" in resp.text
    assert "Operational Owner &amp; Support Process" in resp.text
    assert "Dependency Health" in resp.text
    assert "Incident Runbooks" in resp.text
