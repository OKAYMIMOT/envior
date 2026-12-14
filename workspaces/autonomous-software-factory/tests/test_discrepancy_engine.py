"""PR 2.2 — Tests for discrepancy detection, root-cause scoring & automated triage engine."""

from __future__ import annotations

from app.config import Settings
from app.engine import DiscrepancyEngine, evaluate_signal, score_to_severity
from app.store import PersistentStore
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import DiscrepancyStatus, Severity, Signal


def _make_client() -> tuple[TestClient, PersistentStore]:
    store = PersistentStore(":memory:")
    app = create_app(settings=Settings(db_path=":memory:"), store=store)
    return TestClient(app), store


def test_score_to_severity_boundaries() -> None:
    assert score_to_severity(-10.0) == Severity.LOW
    assert score_to_severity(0.0) == Severity.LOW
    assert score_to_severity(39.9) == Severity.LOW
    assert score_to_severity(40.0) == Severity.MEDIUM
    assert score_to_severity(64.9) == Severity.MEDIUM
    assert score_to_severity(65.0) == Severity.HIGH
    assert score_to_severity(84.9) == Severity.HIGH
    assert score_to_severity(85.0) == Severity.CRITICAL
    assert score_to_severity(150.0) == Severity.CRITICAL


def test_healthy_signal_produces_no_discrepancies() -> None:
    sig = Signal(
        tenant_id="tenant-a",
        source="ci-pipeline",
        signal_type="build_metrics",
        payload={
            "status": "ok",
            "queue_depth": 4,
            "latency_ms": 220,
            "retry_count": 0,
            "drift_score": 0.05,
            "error_rate": 0.01,
            "z_score": 0.4,
        },
    )
    assert evaluate_signal(sig) == []


def test_detects_workflow_obstruction_data_drift_and_anomaly() -> None:
    sig = Signal(
        tenant_id="tenant-a",
        source="factory-runner",
        signal_type="stage_event",
        payload={
            "status": "failed",
            "queue_depth": 120,
            "schema_mismatch": True,
            "error_rate": 0.45,
        },
    )
    findings = evaluate_signal(sig)
    categories = {f.category for f in findings}
    assert categories == {"workflow_obstruction", "data_drift", "anomaly"}
    for finding in findings:
        assert finding.severity in {Severity.HIGH, Severity.CRITICAL}
        assert finding.root_cause
        assert finding.recommended_action


def test_data_drift_hash_mismatch_and_missing_fields() -> None:
    sig = Signal(
        tenant_id="tenant-a",
        source="artifact-sync",
        signal_type="contract_check",
        payload={
            "expected_hash": "abc123",
            "actual_hash": "def456",
            "missing_fields": ["provenance", "license"],
        },
    )
    findings = evaluate_signal(sig)
    assert len(findings) == 1
    assert findings[0].category == "data_drift"
    assert findings[0].severity == Severity.CRITICAL
    assert "expected_hash!=actual_hash" in findings[0].root_cause


def test_engine_auto_triages_high_and_keeps_medium_open() -> None:
    store = PersistentStore(":memory:")
    engine = DiscrepancyEngine(store)

    signals = [
        Signal(
            tenant_id="tenant-a",
            source="worker-1",
            signal_type="queue_telemetry",
            payload={"queue_depth": 60},  # score = 54 -> MEDIUM (stays OPEN)
        ),
        Signal(
            tenant_id="tenant-a",
            source="worker-2",
            signal_type="quality_gate",
            payload={"unverified_methodology": True, "z_score": 4.2},  # CRITICAL -> auto-triaged
        ),
    ]
    result = engine.analyze_signals("tenant-a", signals=signals, auto_triage=True)
    assert result["signals_analyzed"] == 2
    assert result["discrepancies_detected"] == 2
    assert result["auto_triaged"] == 1
    assert len(result["triage_actions"]) == 1

    by_cat = {d["category"]: d for d in result["discrepancies"]}
    assert by_cat["workflow_obstruction"]["status"] == DiscrepancyStatus.OPEN.value
    assert by_cat["anomaly"]["status"] == DiscrepancyStatus.TRIAGED.value

    # Verify audit trail recorded both discrepancies and triage action
    valid, errors = store.verify_ledger("tenant-a")
    assert valid is True
    assert errors == []


def test_api_analyze_inline_and_list_with_filters_and_tenant_isolation() -> None:
    client, _store = _make_client()

    resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={
            "tenant_id": "tenant-alpha",
            "auto_triage": True,
            "signals": [
                {
                    "tenant_id": "tenant-alpha",
                    "source": "github-actions",
                    "signal_type": "pipeline",
                    "payload": {"status": "stalled", "latency_ms": 8000},
                },
                {
                    "tenant_id": "tenant-alpha",
                    "source": "schema-registry",
                    "signal_type": "drift",
                    "payload": {"drift_score": 0.42},
                },
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["discrepancies_detected"] == 2
    assert body["auto_triaged"] == 1

    # Filter by category
    list_resp = client.get(
        "/api/v1/discrepancies",
        params={"tenant_id": "tenant-alpha", "category": "data_drift"},
    )
    assert list_resp.status_code == 200
    data = list_resp.json()
    assert data["count"] == 1
    assert data["discrepancies"][0]["category"] == "data_drift"
    assert data["discrepancies"][0]["status"] == "open"

    # Manual triage + resolve on the open discrepancy
    disc_id = data["discrepancies"][0]["id"]
    triage_resp = client.post(
        f"/api/v1/discrepancies/{disc_id}/triage",
        json={
            "tenant_id": "tenant-alpha",
            "action_type": "reconcile_schema",
            "actor": "sre-bot",
            "notes": "Schema pinned to v2",
            "resolve": True,
        },
    )
    assert triage_resp.status_code == 200
    assert triage_resp.json()["discrepancy"]["status"] == "resolved"

    # Tenant isolation: tenant-beta sees 0 discrepancies
    beta_resp = client.get("/api/v1/discrepancies", params={"tenant_id": "tenant-beta"})
    assert beta_resp.status_code == 200
    assert beta_resp.json()["count"] == 0


def test_api_analyze_from_persisted_store_signals() -> None:
    client, store = _make_client()
    sig = Signal(
        tenant_id="tenant-store",
        source="ci-webhook",
        signal_type="deploy",
        payload={"error_rate": 0.55, "anomaly_score": 0.91},
    )
    store.create_record(
        tenant_id="tenant-store",
        entity_type="signal",
        payload=sig.model_dump(mode="json"),
        record_id=sig.id,
    )

    resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": "tenant-store", "auto_triage": False},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["signals_analyzed"] == 1
    assert body["discrepancies_detected"] == 1
    assert body["auto_triaged"] == 0
    assert body["discrepancies"][0]["severity"] == "critical"


def test_api_rejects_cross_tenant_signal_mismatch() -> None:
    client, _store = _make_client()
    resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={
            "tenant_id": "tenant-a",
            "signals": [
                {
                    "tenant_id": "tenant-b",
                    "source": "spoof",
                    "signal_type": "event",
                    "payload": {"status": "failed"},
                }
            ],
        },
    )
    assert resp.status_code == 400
    assert "belongs to tenant" in resp.json()["detail"]
