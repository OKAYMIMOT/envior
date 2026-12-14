"""PR 1.1 tests: health, readiness, version, wired capabilities, and domain models."""

from __future__ import annotations

import pytest
from app.config import WIRED_L3_CAPABILITIES, Settings
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import create_app
from app.models import (
    AuditRecord,
    Discrepancy,
    DiscrepancyStatus,
    Severity,
    Signal,
    TriageAction,
    TriageActionStatus,
)


@pytest.fixture()
def client() -> TestClient:
    cfg = Settings(
        service_name="autonomous-software-factory",
        version="0.1.0",
        environment="test",
    )
    return TestClient(create_app(cfg))


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "autonomous-software-factory"}


def test_ready_endpoint(client: TestClient) -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is True
    assert body["service"] == "autonomous-software-factory"
    assert body["checks"] == {"config": "ok", "models": "ok", "capabilities": "ok"}


def test_version_endpoint(client: TestClient) -> None:
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {
        "service": "autonomous-software-factory",
        "version": "0.1.0",
        "environment": "test",
    }


def test_wired_capabilities_endpoint(client: TestClient) -> None:
    response = client.get("/api/v1/capabilities/wired")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "autonomous-software-factory"
    assert body["count"] == len(WIRED_L3_CAPABILITIES)
    names = [cap["name"] for cap in body["capabilities"]]
    assert names == list(WIRED_L3_CAPABILITIES)
    assert all(cap["maturity"] == "L3" and cap["status"] == "wired" for cap in body["capabilities"])


def test_config_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASF_SERVICE_NAME", "asf-custom")
    monkeypatch.setenv("ASF_VERSION", "1.2.3")
    monkeypatch.setenv("ASF_ENVIRONMENT", "staging")
    monkeypatch.setenv("ASF_DEFAULT_TENANT_ID", "tenant-42")

    cfg = Settings.from_env()
    assert cfg.service_name == "asf-custom"
    assert cfg.version == "1.2.3"
    assert cfg.environment == "staging"
    assert cfg.default_tenant_id == "tenant-42"


def test_signal_model_validation() -> None:
    signal = Signal(
        tenant_id="tenant-1",
        source="github",
        signal_type="ci_failure",
        payload={"workflow": "pytest", "exit_code": 1},
    )
    assert signal.id.startswith("sig_")
    assert signal.observed_at.tzinfo is not None

    with pytest.raises(ValidationError):
        Signal(tenant_id="", source="github", signal_type="ci_failure")

    with pytest.raises(ValidationError):
        Signal(
            tenant_id="tenant-1",
            source="github",
            signal_type="ci_failure",
            unexpected_field=True,  # type: ignore[call-arg]
        )


def test_discrepancy_model_validation() -> None:
    disc = Discrepancy(
        tenant_id="tenant-1",
        signal_ids=["sig_abc123"],
        category="workflow_obstruction",
        severity=Severity.HIGH,
        summary="Build pipeline stalled on missing dependency",
        root_cause="Lockfile drift",
        recommended_action="Regenerate lockfile and rerun CI",
    )
    assert disc.id.startswith("disc_")
    assert disc.status == DiscrepancyStatus.OPEN
    assert disc.severity == Severity.HIGH


def test_triage_action_model_validation() -> None:
    action = TriageAction(
        tenant_id="tenant-1",
        discrepancy_id="disc_123456",
        action_type="auto_remediate",
        actor="agent:qwen-w1",
        notes="Triggered automated lockfile sync",
    )
    assert action.id.startswith("act_")
    assert action.status == TriageActionStatus.EXECUTED


def test_audit_record_model_validation() -> None:
    record = AuditRecord(
        tenant_id="tenant-1",
        event_type="discrepancy.triaged",
        entity_type="discrepancy",
        entity_id="disc_123456",
        actor="agent:qwen-w1",
        details={"action": "auto_remediate"},
        content_hash="a" * 64,
    )
    assert record.id.startswith("aud_")
    assert record.prev_hash is None
    assert len(record.content_hash) == 64

    with pytest.raises(ValidationError):
        AuditRecord(
            tenant_id="tenant-1",
            event_type="discrepancy.triaged",
            entity_type="discrepancy",
            entity_id="disc_123456",
            content_hash="",
        )
