"""Unit, API, PII-redaction, and UI tests for PR QA-36 — Operational Monitoring and Alerting."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.monitoring_models import HealthStatus
from app.monitoring_service import monitoring_service, sanitize_metadata, sanitize_text


@pytest.fixture(autouse=True)
def reset_monitoring() -> None:
    monitoring_service.reset()


client = TestClient(app)


def test_application_and_database_health_endpoints() -> None:
    res = client.get("/api/v1/monitoring/health")
    assert res.status_code == 200
    body = res.json()
    assert body["overall_status"] == "healthy"
    assert body["open_alert_count"] == 0
    domains = {c["domain"] for c in body["components"]}
    assert {
        "application",
        "database",
        "api_errors",
        "background_tasks",
        "auth_failures",
        "backups",
        "resources",
        "integrations",
        "latency",
    }.issubset(domains)

    db_res = client.get("/api/v1/monitoring/health/database")
    assert db_res.status_code == 200
    assert db_res.json()["status"] == "healthy"


def test_database_failure_triggers_critical_alert_and_health() -> None:
    monitoring_service.set_database_health_override(
        HealthStatus.CRITICAL, "Primary SQLite volume unavailable"
    )
    health = client.get("/api/v1/monitoring/health").json()
    assert health["overall_status"] == "critical"
    assert health["critical_alert_count"] >= 1

    alerts = client.get("/api/v1/monitoring/alerts?domain=database").json()
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "critical"


def test_api_error_monitoring_and_5xx_alerting() -> None:
    r1 = client.post(
        "/api/v1/monitoring/api-errors",
        json={
            "endpoint": "/api/v1/intake",
            "method": "POST",
            "status_code": 500,
            "error_type": "DatabaseTimeoutError",
            "message": "Timeout saving record for client_name=Jane Doe, jane.doe@example.com, 555-123-4567",
        },
    )
    assert r1.status_code == 201
    err = r1.json()
    assert "Jane Doe" not in err["message"]
    assert "jane.doe@example.com" not in err["message"]
    assert "555-123-4567" not in err["message"]
    assert "[REDACTED_EMAIL]" in err["message"]
    assert "[REDACTED_PHONE]" in err["message"]

    alerts = client.get("/api/v1/monitoring/alerts?domain=api_errors").json()
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "critical"
    assert "Jane Doe" not in alerts[0]["message"]


def test_background_task_monitoring() -> None:
    r1 = client.post(
        "/api/v1/monitoring/background-tasks",
        json={
            "task_name": "nightly_inventory_reconcile",
            "status": "failed",
            "duration_ms": 420.5,
            "error_summary": "Lock timeout on lot reconciliation",
        },
    )
    assert r1.status_code == 201
    tasks = client.get("/api/v1/monitoring/background-tasks").json()
    assert len(tasks) == 1
    assert tasks[0]["status"] == "failed"

    alerts = client.get("/api/v1/monitoring/alerts?domain=background_tasks").json()
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "critical"


def test_auth_failure_burst_monitoring_and_ip_masking() -> None:
    for idx in range(5):
        res = client.post(
            "/api/v1/monitoring/auth-failures",
            json={
                "actor_hint": f"staff_{idx}",
                "source_ip": "192.168.10.42",
                "endpoint": "/api/v1/auth/login",
                "reason": "invalid_credentials",
            },
        )
        assert res.status_code == 201
        assert res.json()["source_ip_masked"] == "192.168.10.xxx"

    failures = client.get("/api/v1/monitoring/auth-failures").json()
    assert len(failures) == 5

    alerts = client.get("/api/v1/monitoring/alerts?domain=auth_failures").json()
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "warning"


def test_backup_monitoring_failed_and_unverified() -> None:
    r_unverified = client.post(
        "/api/v1/monitoring/backups",
        json={
            "backup_id": "BKP-001",
            "target": "primary-db",
            "status": "succeeded",
            "size_bytes": 102400,
            "verified": False,
            "details": "Backup uploaded",
        },
    )
    assert r_unverified.status_code == 201

    r_failed = client.post(
        "/api/v1/monitoring/backups",
        json={
            "backup_id": "BKP-002",
            "target": "primary-db",
            "status": "failed",
            "size_bytes": 0,
            "verified": False,
            "details": "Disk full on backup target",
        },
    )
    assert r_failed.status_code == 201

    alerts = client.get("/api/v1/monitoring/alerts?domain=backups").json()
    assert len(alerts) == 2
    severities = {a["severity"] for a in alerts}
    assert severities == {"warning", "critical"}


def test_resource_utilization_monitoring_thresholds() -> None:
    r_warn = client.post(
        "/api/v1/monitoring/resources",
        json={
            "cpu_percent": 88.0,
            "memory_percent": 60.0,
            "disk_percent": 50.0,
            "active_connections": 12,
        },
    )
    assert r_warn.status_code == 201

    r_crit = client.post(
        "/api/v1/monitoring/resources",
        json={
            "cpu_percent": 70.0,
            "memory_percent": 96.5,
            "disk_percent": 55.0,
            "active_connections": 40,
        },
    )
    assert r_crit.status_code == 201

    alerts = client.get("/api/v1/monitoring/alerts?domain=resources").json()
    assert len(alerts) == 2
    assert {a["severity"] for a in alerts} == {"warning", "critical"}


def test_integration_failure_monitoring() -> None:
    res = client.post(
        "/api/v1/monitoring/integrations",
        json={
            "integration_name": "sms_notification_gateway",
            "status": "failed",
            "latency_ms": 5000.0,
            "error_code": "HTTP_503",
            "details": "Gateway unavailable",
        },
    )
    assert res.status_code == 201
    items = client.get("/api/v1/monitoring/integrations").json()
    assert len(items) == 1
    assert items[0]["status"] == "failed"

    alerts = client.get("/api/v1/monitoring/alerts?domain=integrations").json()
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "critical"


def test_latency_monitoring_summary_and_alerts() -> None:
    for ms in (50.0, 120.0, 1500.0, 3500.0):
        res = client.post(
            "/api/v1/monitoring/latency",
            json={
                "endpoint": "/api/v1/distributions",
                "method": "GET",
                "duration_ms": ms,
                "status_code": 200,
            },
        )
        assert res.status_code == 201

    summary = client.get("/api/v1/monitoring/latency").json()
    assert summary["sample_count"] == 4
    assert summary["slow_request_count"] == 2
    assert summary["max_ms"] == 3500.0

    alerts = client.get("/api/v1/monitoring/alerts?domain=latency").json()
    assert len(alerts) == 2
    assert {a["severity"] for a in alerts} == {"warning", "critical"}


def test_alert_lifecycle_and_strict_pii_redaction() -> None:
    create_res = client.post(
        "/api/v1/monitoring/alerts",
        json={
            "domain": "application",
            "severity": "warning",
            "title": "Intake form error for beneficiary_name=Maria Gomez",
            "message": "Failed for maria@example.org SSN 123-45-6789 phone (909) 555-0199",
            "metadata": {
                "client_name": "Maria Gomez",
                "ssn": "123-45-6789",
                "dob": "1985-04-12",
                "address": "123 Pine St, Big Bear Lake",
                "request_id": "REQ-999",
            },
        },
    )
    assert create_res.status_code == 201
    alert = create_res.json()
    alert_id = alert["alert_id"]

    # Verify zero beneficiary PII leaked into alert title, message, or metadata.
    serialized = str(alert)
    for forbidden in (
        "Maria Gomez",
        "maria@example.org",
        "123-45-6789",
        "555-0199",
        "1985-04-12",
        "123 Pine St",
    ):
        assert forbidden not in serialized

    assert alert["metadata"]["client_name"] == "[REDACTED_PII]"
    assert alert["metadata"]["ssn"] == "[REDACTED_PII]"
    assert alert["metadata"]["request_id"] == "REQ-999"

    # Acknowledge & resolve lifecycle
    ack_res = client.post(
        f"/api/v1/monitoring/alerts/{alert_id}/acknowledge",
        json={"actor": "ops_admin"},
    )
    assert ack_res.status_code == 200
    assert ack_res.json()["status"] == "acknowledged"
    assert ack_res.json()["acknowledged_by"] == "ops_admin"

    res_res = client.post(
        f"/api/v1/monitoring/alerts/{alert_id}/resolve",
        json={"actor": "ops_admin", "resolution_note": "Cleared transient lock"},
    )
    assert res_res.status_code == 200
    assert res_res.json()["status"] == "resolved"
    assert res_res.json()["resolved_by"] == "ops_admin"


def test_sanitizer_helpers_unit() -> None:
    text = sanitize_text("Contact john@test.com or 909-555-1212, ssn=123-45-6789")
    assert "[REDACTED_EMAIL]" in text
    assert "[REDACTED_PHONE]" in text
    assert "123-45-6789" not in text

    meta = sanitize_metadata({"nested": {"beneficiary_name": "Secret Person", "ok": 42}})
    assert meta["nested"]["beneficiary_name"] == "[REDACTED_PII]"
    assert meta["nested"]["ok"] == 42


def test_monitoring_ui_routes_render() -> None:
    for path in ("/monitoring", "/ui/monitoring"):
        res = client.get(path)
        assert res.status_code == 200
        assert "Operational Monitoring" in res.text
        assert "PR QA-36" in res.text
