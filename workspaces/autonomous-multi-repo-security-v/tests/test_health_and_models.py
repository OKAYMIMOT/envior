"""Unit and API tests for PR 1.1 — service skeleton, config, endpoints & domain models."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import WIRED_L3_CAPABILITIES, Settings, get_settings
from app.main import app, create_app
from app.models import (
    AuditRecord,
    Discrepancy,
    SeverityLevel,
    Signal,
    TriageAction,
    TriageStatus,
)

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "autonomous-multi-repo-security-v"
    assert "timestamp" in body


def test_ready_endpoint() -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is True
    assert body["service"] == "autonomous-multi-repo-security-v"
    assert body["checks"]["config"] == "ok"
    assert body["checks"]["models"] == "ok"
    assert body["checks"]["capabilities"] == "wired"


def test_version_endpoint() -> None:
    response = client.get("/version")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "autonomous-multi-repo-security-v"
    assert body["version"] == "0.1.0"
    assert body["environment"] == get_settings().environment


def test_wired_capabilities_endpoint() -> None:
    response = client.get("/api/v1/capabilities/wired")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "autonomous-multi-repo-security-v"
    assert body["maturity"] == "L3"
    assert body["count"] == len(WIRED_L3_CAPABILITIES)
    assert body["capabilities"] == WIRED_L3_CAPABILITIES


def test_custom_settings_app_factory() -> None:
    custom = Settings(version="1.2.3", environment="staging")
    custom_client = TestClient(create_app(custom))
    body = custom_client.get("/version").json()
    assert body["version"] == "1.2.3"
    assert body["environment"] == "staging"


def test_signal_model_defaults_and_validation() -> None:
    sig = Signal(
        tenant_id="tenant-alpha",
        repo="org/payments-api",
        pipeline_id="gha-9912",
        source="trivy",
        severity=SeverityLevel.CRITICAL,
        title="CVE-2026-1001 in openssl",
    )
    assert sig.id.startswith("sig_")
    assert sig.severity == SeverityLevel.CRITICAL
    assert sig.payload == {}
    assert sig.observed_at.tzinfo is not None

    with pytest.raises(ValidationError):
        Signal(
            tenant_id="",
            repo="org/payments-api",
            pipeline_id="gha-9912",
            source="trivy",
            title="Invalid empty tenant",
        )


def test_discrepancy_model_validation() -> None:
    disc = Discrepancy(
        tenant_id="tenant-alpha",
        signal_id="sig_1234567890ab",
        category="cve_policy_drift",
        severity=SeverityLevel.HIGH,
        confidence=0.92,
        summary="Critical CVE bypassed merge gate",
        root_cause="Missing required status check in branch protection",
        recommended_action="Enable mandatory Trivy gate and patch base image",
    )
    assert disc.id.startswith("disc_")
    assert disc.status == TriageStatus.OPEN

    with pytest.raises(ValidationError):
        Discrepancy(
            tenant_id="tenant-alpha",
            signal_id="sig_1234567890ab",
            category="cve_policy_drift",
            confidence=1.5,
            summary="Confidence out of bounds",
        )


def test_triage_action_and_audit_record_models() -> None:
    action = TriageAction(
        tenant_id="tenant-alpha",
        discrepancy_id="disc_1234567890ab",
        action_type="open_remediation_pr",
        actor="secops-bot",
        rationale="Auto-patching vulnerable dependency",
        status=TriageStatus.IN_PROGRESS,
    )
    assert action.id.startswith("act_")
    assert action.status == TriageStatus.IN_PROGRESS

    audit = AuditRecord(
        tenant_id="tenant-alpha",
        entity_type="triage_action",
        entity_id=action.id,
        event="created",
        actor="secops-bot",
        payload_hash="a" * 64,
    )
    assert audit.id.startswith("aud_")
    assert audit.prev_hash is None
    assert audit.recorded_at.tzinfo is not None
