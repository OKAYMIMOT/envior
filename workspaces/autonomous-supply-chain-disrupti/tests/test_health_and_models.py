"""Unit tests for PR 1.1: service skeleton, health/ready/version, wired capabilities & domain models."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import WIRED_L3_CAPABILITIES, Settings
from app.main import app, create_app
from app.models import (
    AuditRecord,
    Discrepancy,
    DiscrepancyStatus,
    SeverityLevel,
    Signal,
    SignalSource,
    TriageAction,
    TriageActionType,
)


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "autonomous-supply-chain-disrupti"
    assert "timestamp" in body


def test_ready_endpoint(client: TestClient) -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["service"] == "autonomous-supply-chain-disrupti"
    assert body["checks"] == {
        "config": "ok",
        "models": "ok",
        "capabilities": "ok",
    }


def test_version_endpoint(client: TestClient) -> None:
    response = client.get("/version")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "autonomous-supply-chain-disrupti"
    assert body["version"] == "0.1.0"
    assert body["environment"] == "local"


def test_wired_capabilities_endpoint(client: TestClient) -> None:
    response = client.get("/api/v1/capabilities/wired")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "autonomous-supply-chain-disrupti"
    assert body["count"] == len(WIRED_L3_CAPABILITIES)
    ids = [item["id"] for item in body["capabilities"]]
    for expected in WIRED_L3_CAPABILITIES:
        assert expected in ids
    assert all(item["maturity"] == "L3" and item["reuse_cost_usd"] == 0.0 for item in body["capabilities"])


def test_create_app_with_custom_settings() -> None:
    custom = Settings(service_name="custom-sc", version="1.2.3", environment="staging")
    custom_client = TestClient(create_app(custom))
    resp = custom_client.get("/version")
    assert resp.status_code == 200
    assert resp.json()["service"] == "custom-sc"
    assert resp.json()["version"] == "1.2.3"
    assert resp.json()["environment"] == "staging"


def test_signal_model_defaults_and_validation() -> None:
    signal = Signal(
        tenant_id="tenant-acme",
        vendor_id="vendor-tier2-01",
        tier=2,
        source=SignalSource.LOGISTICS,
        signal_type="port_congestion_delay",
        payload={"delay_hours": 36, "port": "USLAX"},
    )
    assert signal.id.startswith("sig-")
    assert signal.tier == 2
    assert signal.observed_at.tzinfo is not None

    with pytest.raises(ValidationError):
        Signal(
            tenant_id="tenant-acme",
            vendor_id="vendor-tier2-01",
            tier=6,
            signal_type="invalid_tier",
        )


def test_discrepancy_model_defaults_and_validation() -> None:
    discrepancy = Discrepancy(
        tenant_id="tenant-acme",
        signal_ids=["sig-123"],
        vendor_id="vendor-tier2-01",
        tier=2,
        category="lead_time_drift",
        severity=SeverityLevel.HIGH,
        confidence=0.92,
        root_cause_summary="Tier-2 wafer supplier shipment delayed 36h at port.",
        recommended_action=TriageActionType.ACTIVATE_BACKUP_VENDOR,
    )
    assert discrepancy.id.startswith("disc-")
    assert discrepancy.status == DiscrepancyStatus.OPEN
    assert discrepancy.severity == SeverityLevel.HIGH

    with pytest.raises(ValidationError):
        Discrepancy(
            tenant_id="tenant-acme",
            vendor_id="vendor-tier2-01",
            category="lead_time_drift",
            confidence=1.5,
            root_cause_summary="Invalid confidence",
        )


def test_triage_action_and_audit_record_models() -> None:
    action = TriageAction(
        tenant_id="tenant-acme",
        discrepancy_id="disc-abc123",
        action_type=TriageActionType.REROUTE_SHIPMENT,
        actor="ops-lead@acme.io",
        rationale="Switch from ocean freight to air expedited lane.",
        parameters={"carrier": "air-express"},
    )
    assert action.id.startswith("tri-")
    assert action.status == "executed"

    audit = AuditRecord(
        tenant_id="tenant-acme",
        entity_type="triage_action",
        entity_id=action.id,
        action="triage.executed",
        actor="ops-lead@acme.io",
        payload_hash="e3b0c44298fc1c149afbf4c8996fb924",
    )
    assert audit.id.startswith("aud-")
    assert audit.previous_hash is None
    assert audit.recorded_at.tzinfo is not None
