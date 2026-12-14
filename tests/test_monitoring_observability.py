"""Unit tests for PR 15.4 — Monitoring and observability."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.network_orchestration.monitoring_observability import (
    AlertCategory,
    AlertSeverity,
    AlertThresholds,
    CostEvent,
    ErrorEvent,
    ErrorSeverity,
    HealthCheckEvent,
    HealthStatus,
    MonitoringRegistry,
    SecurityEvent,
    SecurityOutcome,
    SecuritySeverity,
    UsageEvent,
    router,
)


def test_dashboard_reflects_real_telemetry_across_all_categories() -> None:
    registry = MonitoringRegistry()

    registry.record_health(
        HealthCheckEvent(
            service="api", environment="prod", status=HealthStatus.HEALTHY, latency_ms=12.5
        )
    )
    registry.record_health(
        HealthCheckEvent(
            service="worker", environment="prod", status=HealthStatus.DEGRADED, latency_ms=250.0
        )
    )
    registry.record_error(
        ErrorEvent(
            service="api",
            environment="prod",
            error_type="TimeoutError",
            message="Upstream timed out",
            severity=ErrorSeverity.ERROR,
        )
    )
    registry.record_security_event(
        SecurityEvent(
            service="api",
            environment="prod",
            event_type="auth_attempt",
            actor_id="user-1",
            outcome=SecurityOutcome.ALLOWED,
            severity=SecuritySeverity.LOW,
        )
    )
    registry.record_usage(
        UsageEvent(
            service="api",
            environment="prod",
            actor_id="user-1",
            resource="llm_tokens",
            units=1500.0,
            unit_type="tokens",
        )
    )
    registry.record_cost(
        CostEvent(
            service="api",
            environment="prod",
            category="llm_inference",
            amount_usd=1.25,
            usage_units=1500.0,
        )
    )

    snapshot = registry.get_dashboard_snapshot(environment="prod")
    assert snapshot.overall_health == HealthStatus.DEGRADED
    assert snapshot.service_health == {
        "api": HealthStatus.HEALTHY,
        "worker": HealthStatus.DEGRADED,
    }
    assert snapshot.total_health_checks == 2
    assert snapshot.total_errors == 1
    assert snapshot.errors_by_severity == {"error": 1}
    assert snapshot.total_security_events == 1
    assert snapshot.security_events_by_outcome == {"allowed": 1}
    assert snapshot.total_usage_events == 1
    assert snapshot.usage_by_resource == {"llm_tokens": 1500.0}
    assert snapshot.total_cost_usd == 1.25
    assert snapshot.cost_by_category == {"llm_inference": 1.25}
    assert snapshot.active_alerts == []


def test_alerts_trigger_on_unhealthy_errors_security_and_cost() -> None:
    thresholds = AlertThresholds(
        max_error_count=2,
        max_cost_usd=10.0,
        alert_on_unhealthy=True,
        alert_on_high_security=True,
    )
    registry = MonitoringRegistry(thresholds=thresholds)

    registry.record_health(
        HealthCheckEvent(service="db", environment="prod", status=HealthStatus.UNHEALTHY)
    )
    registry.record_error(
        ErrorEvent(service="api", environment="prod", error_type="ValueError", message="bad input")
    )
    registry.record_error(
        ErrorEvent(
            service="api",
            environment="prod",
            error_type="RuntimeError",
            message="crash",
            severity=ErrorSeverity.CRITICAL,
        )
    )
    registry.record_security_event(
        SecurityEvent(
            service="api",
            environment="prod",
            event_type="privilege_escalation",
            actor_id="agent-9",
            outcome=SecurityOutcome.BLOCKED,
            severity=SecuritySeverity.HIGH,
        )
    )
    registry.record_cost(
        CostEvent(service="api", environment="prod", category="compute", amount_usd=12.5)
    )

    alerts = registry.list_alerts(active_only=True)
    categories = {a.category for a in alerts}
    assert categories == {
        AlertCategory.HEALTH,
        AlertCategory.ERROR,
        AlertCategory.SECURITY,
        AlertCategory.COST,
    }
    assert any(a.severity == AlertSeverity.CRITICAL for a in alerts)

    snapshot = registry.get_dashboard_snapshot(environment="prod")
    assert snapshot.overall_health == HealthStatus.UNHEALTHY
    assert len(snapshot.active_alerts) == 4


def test_acknowledge_alert_and_missing_alert() -> None:
    registry = MonitoringRegistry()
    registry.record_health(
        HealthCheckEvent(service="cache", environment="staging", status=HealthStatus.UNHEALTHY)
    )
    active = registry.list_alerts(active_only=True)
    assert len(active) == 1

    acked = registry.acknowledge_alert(active[0].alert_id)
    assert acked.acknowledged is True
    assert registry.list_alerts(active_only=True) == []
    assert len(registry.list_alerts(active_only=False)) == 1

    with pytest.raises(KeyError):
        registry.acknowledge_alert("nonexistent-id")


def test_monitoring_api_router() -> None:
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    res = client.post(
        "/api/v1/monitoring/health",
        json={"service": "gateway", "environment": "test", "status": "healthy", "latency_ms": 5.0},
    )
    assert res.status_code == 200

    res = client.post(
        "/api/v1/monitoring/cost",
        json={
            "service": "gateway",
            "environment": "test",
            "category": "network",
            "amount_usd": 0.5,
        },
    )
    assert res.status_code == 200

    dash = client.get(
        "/api/v1/monitoring/dashboard", params={"environment": "test", "service": "gateway"}
    )
    assert dash.status_code == 200
    data = dash.json()
    assert data["overall_health"] == "healthy"
    assert data["total_cost_usd"] == 0.5
