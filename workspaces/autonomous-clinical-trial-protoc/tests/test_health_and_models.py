"""Unit tests for PR 1.1: service skeleton, health/ready/version, capabilities, and domain models."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import get_settings
from app.main import app, create_app
from app.models import (
    AuditRecord,
    Discrepancy,
    DiscrepancyStatus,
    SeverityLevel,
    Signal,
    TriageAction,
    TriageActionStatus,
)

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "autonomous-clinical-trial-protoc"
    assert "timestamp" in body


def test_ready_endpoint() -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is True
    assert body["service"] == "autonomous-clinical-trial-protoc"
    assert body["checks"]["config"] == "ok"
    assert body["checks"]["domain_models"] == "ok"


def test_version_endpoint() -> None:
    response = client.get("/version")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "autonomous-clinical-trial-protoc"
    assert body["version"] == get_settings().version
    assert "environment" in body


def test_capabilities_wired_endpoint() -> None:
    response = client.get("/api/v1/capabilities/wired")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "autonomous-clinical-trial-protoc"
    ids = {cap["id"] for cap in body["capabilities"]}
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(ids)
    assert body["count"] == len(body["capabilities"])
    assert all(cap["maturity"] == "L3" for cap in body["capabilities"])


def test_signal_model_validation() -> None:
    sig = Signal(
        tenant_id="tenant-pharma-1",
        source="edc-medidata",
        trial_id="NCT01234567",
        payload={"visit_day": 14, "window_delta_days": 5},
    )
    assert sig.id.startswith("sig-")
    assert sig.tenant_id == "tenant-pharma-1"
    assert sig.payload["visit_day"] == 14

    with pytest.raises(ValidationError):
        Signal(tenant_id="   ", source="edc", trial_id="NCT01234567")

    with pytest.raises(ValidationError):
        Signal(tenant_id="t1", source="edc", trial_id="NCT1", unknown_field="nope")  # type: ignore[call-arg]


def test_discrepancy_model_validation() -> None:
    disc = Discrepancy(
        tenant_id="tenant-pharma-1",
        signal_id="sig-abc123",
        category="visit_window_deviation",
        severity=SeverityLevel.HIGH,
        title="Visit 3 exceeded +3 day protocol window",
        root_cause_score=0.87,
    )
    assert disc.id.startswith("disc-")
    assert disc.status == DiscrepancyStatus.OPEN
    assert disc.severity == SeverityLevel.HIGH

    with pytest.raises(ValidationError):
        Discrepancy(
            tenant_id="t1",
            signal_id="sig-1",
            category="dosing",
            title="Invalid score",
            root_cause_score=1.5,
        )


def test_triage_action_and_audit_record_models() -> None:
    action = TriageAction(
        tenant_id="tenant-pharma-1",
        discrepancy_id="disc-123456",
        action_type="open_capa",
        actor="qa-lead@trial.org",
        rationale="Out-of-window dosing requires documented CAPA.",
    )
    assert action.id.startswith("act-")
    assert action.status == TriageActionStatus.PENDING

    audit = AuditRecord(
        tenant_id="tenant-pharma-1",
        entity_type="Discrepancy",
        entity_id="disc-123456",
        event="discrepancy.triaged",
        actor="qa-lead@trial.org",
        content_hash="a" * 64,
        previous_hash="0" * 64,
    )
    assert audit.id.startswith("aud-")
    assert len(audit.content_hash) == 64

    with pytest.raises(ValidationError):
        AuditRecord(
            tenant_id="t1",
            entity_type="Signal",
            entity_id="sig-1",
            event="created",
            content_hash="short",
        )


def test_create_app_factory() -> None:
    custom_app = create_app()
    custom_client = TestClient(custom_app)
    assert custom_client.get("/health").status_code == 200
