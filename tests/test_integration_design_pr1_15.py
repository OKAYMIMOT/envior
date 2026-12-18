"""PR 1.15 — Integration Design unit and live control-plane API tests."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.integration_design_engine import IntegrationDesignEngine  # noqa: E402

from app.main import app  # noqa: E402


def test_signed_event_ingest_and_idempotent_duplicate_suppression() -> None:
    engine = IntegrationDesignEngine()
    signed = engine.sign_event(
        source_system="movingon",
        target_system="harborlight",
        organization_id="org-1",
        event_type="donation.submitted",
        schema_version="1.0",
        sequence_number=1,
        payload={"donation_id": "don-101"},
    )
    first = engine.ingest_event(**signed)
    assert first["accepted"] is True
    assert first["duplicate"] is False
    assert first["status"] == "processed"

    second = engine.ingest_event(**signed)
    assert second["accepted"] is True
    assert second["duplicate"] is True
    assert second["status"] == "duplicate_ignored"
    assert engine.get_summary()["duplicates_ignored"] == 1


def test_invalid_signature_and_unsupported_schema_rejected() -> None:
    engine = IntegrationDesignEngine()
    signed = engine.sign_event(
        source_system="movingon",
        target_system="harborlight",
        organization_id="org-1",
        event_type="donation.submitted",
        schema_version="1.0",
        sequence_number=1,
        payload={"donation_id": "don-102"},
    )
    tampered = dict(signed)
    tampered["signature"] = "0" * 64
    with pytest.raises(PermissionError, match="Invalid HMAC-SHA256"):
        engine.ingest_event(**tampered)

    bad_schema = dict(signed)
    bad_schema["schema_version"] = "9.9"
    with pytest.raises(ValueError, match="Unsupported schema_version"):
        engine.ingest_event(**bad_schema)


def test_replay_protection_rejects_stale_timestamp() -> None:
    engine = IntegrationDesignEngine(replay_window_seconds=60)
    stale_ts = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    signed = engine.sign_event(
        source_system="movingon",
        target_system="harborlight",
        organization_id="org-1",
        event_type="donation.submitted",
        schema_version="1.0",
        sequence_number=1,
        occurred_at=stale_ts,
        payload={"donation_id": "don-stale"},
    )
    with pytest.raises(PermissionError, match="replay protection window"):
        engine.ingest_event(**signed)


def test_out_of_order_delivery_detection() -> None:
    engine = IntegrationDesignEngine()
    ev_high = engine.sign_event(
        source_system="movingon",
        target_system="harborlight",
        organization_id="org-seq",
        event_type="donation.updated",
        sequence_number=5,
        payload={"step": 5},
    )
    ev_low = engine.sign_event(
        source_system="movingon",
        target_system="harborlight",
        organization_id="org-seq",
        event_type="donation.updated",
        sequence_number=3,
        payload={"step": 3},
    )
    r1 = engine.ingest_event(**ev_high)
    r2 = engine.ingest_event(**ev_low)
    assert r1["event"]["reordered"] is False
    assert r2["event"]["reordered"] is True
    assert engine.get_summary()["reordered_events"] == 1


def test_retry_to_dead_letter_and_manual_reconciliation() -> None:
    engine = IntegrationDesignEngine(max_retries=2)
    signed = engine.sign_event(
        source_system="movingon",
        target_system="harborlight",
        organization_id="org-dlq",
        event_type="donation.pickup_scheduled",
        sequence_number=1,
        payload={"pickup_id": "pk-1"},
    )
    first = engine.ingest_event(**signed, simulate_failure=True, failure_reason="Timeout 1")
    assert first["status"] == "retrying"
    assert first["event"]["attempts"] == 1

    second = engine.ingest_event(**signed, simulate_failure=True, failure_reason="Timeout 2")
    assert second["status"] == "dead_letter"
    assert second["event"]["attempts"] == 2
    assert len(engine.list_dlq()) == 1

    reconciled = engine.reconcile_dead_letter(
        event_id=signed["event_id"],
        operator="staff-admin",
        action="replay",
        notes="Confirmed downstream healthy and replayed",
    )
    assert reconciled["status"] == "processed"
    assert reconciled["reconciled_by"] == "staff-admin"
    assert len(engine.list_dlq()) == 0


def test_movingon_harborlight_boundary_isolation() -> None:
    engine = IntegrationDesignEngine()
    ok = engine.verify_boundary_isolation(
        source_system="movingon",
        target_system="harborlight",
        source_db_credential_id="cred-movingon-db",
        target_db_credential_id="cred-harborlight-db",
        direct_db_mutation_attempted=False,
        transport_mode="signed_http_event",
    )
    assert ok["isolated"] is True
    assert ok["violations"] == []

    bad = engine.verify_boundary_isolation(
        source_system="movingon",
        target_system="harborlight",
        source_db_credential_id="shared-db-cred",
        target_db_credential_id="shared-db-cred",
        direct_db_mutation_attempted=True,
        transport_mode="direct_sql",
    )
    assert bad["isolated"] is False
    assert len(bad["violations"]) == 3


def test_live_control_plane_integration_design_routes() -> None:
    client = TestClient(app)

    sign_resp = client.post(
        "/api/v1/integration-design/sign",
        json={
            "source_system": "movingon",
            "target_system": "harborlight",
            "organization_id": "org-api-test",
            "event_type": "donation.submitted",
            "schema_version": "1.1",
            "sequence_number": 10,
            "payload": {"items": 4},
        },
    )
    assert sign_resp.status_code == 200
    signed = sign_resp.json()
    assert "signature" in signed

    ingest_resp = client.post("/api/v1/integration-design/events/ingest", json=signed)
    assert ingest_resp.status_code == 200
    assert ingest_resp.json()["status"] == "processed"

    dup_resp = client.post("/api/v1/integration-design/events/ingest", json=signed)
    assert dup_resp.status_code == 200
    assert dup_resp.json()["status"] == "duplicate_ignored"

    boundary_resp = client.post(
        "/api/v1/integration-design/boundary/verify",
        json={
            "source_system": "movingon",
            "target_system": "harborlight",
            "source_db_credential_id": "cred-movingon-prod",
            "target_db_credential_id": "cred-harborlight-prod",
            "direct_db_mutation_attempted": False,
            "transport_mode": "signed_http_event",
        },
    )
    assert boundary_resp.status_code == 200
    assert boundary_resp.json()["isolated"] is True

    summary_resp = client.get("/api/v1/integration-design/summary")
    assert summary_resp.status_code == 200
    body = summary_resp.json()
    assert body["processed"] >= 1
    assert body["duplicates_ignored"] >= 1
    assert body["boundary_checks_passed"] >= 1
