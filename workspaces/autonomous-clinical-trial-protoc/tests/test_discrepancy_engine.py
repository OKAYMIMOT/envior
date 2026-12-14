"""Unit and API tests for PR 2.2: Discrepancy detection, root-cause scoring & triage engine."""

from __future__ import annotations

from app.engine import DiscrepancyEngine
from app.store import TenantStore
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import DiscrepancyStatus, SeverityLevel, Signal, TriageActionStatus


def _make_signal(
    tenant_id: str = "tenant-alpha",
    source: str = "edc-medidata",
    trial_id: str = "NCT-2026-001",
    site_id: str = "site-014",
    protocol_version: str = "v2.0",
    payload: dict | None = None,
) -> Signal:
    return Signal(
        tenant_id=tenant_id,
        source=source,
        trial_id=trial_id,
        site_id=site_id,
        protocol_version=protocol_version,
        payload=payload or {},
    )


def test_detects_workflow_obstructions() -> None:
    engine = DiscrepancyEngine()
    signal = _make_signal(
        payload={
            "informed_consent_signed": False,
            "visit_window_days_overdue": 10,
            "workflow_status": "blocked",
            "hours_pending": 80,
        }
    )

    findings = engine.detect_for_signal(signal)
    assert len(findings) == 3
    assert all(f.category == "workflow_obstruction" for f in findings)
    assert findings[0].severity == SeverityLevel.CRITICAL
    assert all(0.0 <= f.root_cause_score <= 1.0 for f in findings)
    assert findings[0].root_cause_score >= 0.9


def test_detects_data_drift() -> None:
    engine = DiscrepancyEngine()
    signal = _make_signal(
        protocol_version="v1.2",
        payload={
            "expected_protocol_version": "v2.0",
            "missing_fields": ["vital_bp", "consent_date", "dose_mg"],
            "null_rate": 0.40,
            "lab_unit_mismatch": True,
        },
    )

    findings = engine.detect_for_signal(signal)
    assert len(findings) == 3
    assert all(f.category == "data_drift" for f in findings)
    assert all(f.severity == SeverityLevel.HIGH for f in findings)
    assert all(0.0 <= f.root_cause_score <= 1.0 for f in findings)


def test_detects_clinical_anomalies() -> None:
    engine = DiscrepancyEngine()
    signal = _make_signal(
        payload={
            "dose_variance_pct": 30.0,
            "sae_reported_hours": 36.0,
            "z_score": -4.5,
        }
    )

    findings = engine.detect_for_signal(signal)
    assert len(findings) == 3
    assert all(f.category == "anomaly" for f in findings)
    severities = [f.severity for f in findings]
    assert severities.count(SeverityLevel.CRITICAL) == 2
    assert severities.count(SeverityLevel.HIGH) == 1
    # Verify deterministic severity-first ordering
    assert findings[0].severity == SeverityLevel.CRITICAL
    assert findings[-1].severity == SeverityLevel.HIGH


def test_clean_signal_produces_no_discrepancies() -> None:
    engine = DiscrepancyEngine()
    signal = _make_signal(
        protocol_version="v2.0",
        payload={
            "informed_consent_signed": True,
            "expected_protocol_version": "v2.0",
            "visit_window_days_overdue": 0,
            "dose_variance_pct": 2.5,
            "sae_reported_hours": 6.0,
            "z_score": 1.1,
            "null_rate": 0.02,
        },
    )

    assert engine.detect_for_signal(signal) == []


def test_edge_cases_malformed_payload_and_tenant_scoping() -> None:
    store = TenantStore(":memory:")
    engine = DiscrepancyEngine(store=store)

    # Non-numeric strings and booleans should not crash numeric coercions
    weird_signal = _make_signal(
        tenant_id="tenant-alpha",
        payload={
            "visit_window_days_overdue": "not-a-number",
            "dose_variance_pct": True,
            "z_score": None,
            "null_rate": "bad",
            "missing_fields": "not-a-list",
        },
    )
    other_tenant_signal = _make_signal(
        tenant_id="tenant-beta",
        payload={"informed_consent_signed": False},
    )

    result = engine.analyze_signals(
        tenant_id="tenant-alpha",
        signals=[weird_signal, other_tenant_signal],
    )
    assert result.signals_analyzed == 1
    assert result.discrepancies == []
    assert result.triage_actions == []
    assert store.list_discrepancies("tenant-beta") == []


def test_automated_triage_and_persistence_with_audit_chain() -> None:
    store = TenantStore(":memory:")
    engine = DiscrepancyEngine(store=store)
    signals = [
        _make_signal(payload={"informed_consent_signed": False}),
        _make_signal(payload={"visit_window_days_overdue": 3}),
    ]

    result = engine.analyze_signals("tenant-alpha", signals, auto_triage=True, persist=True)
    assert result.signals_analyzed == 2
    assert len(result.discrepancies) == 2
    assert len(result.triage_actions) == 2

    critical_disc = next(d for d in result.discrepancies if d.severity == SeverityLevel.CRITICAL)
    medium_disc = next(d for d in result.discrepancies if d.severity == SeverityLevel.MEDIUM)
    assert critical_disc.status == DiscrepancyStatus.TRIAGED
    assert medium_disc.status == DiscrepancyStatus.OPEN

    actions_by_disc = {a.discrepancy_id: a for a in result.triage_actions}
    assert actions_by_disc[critical_disc.id].status == TriageActionStatus.EXECUTED
    assert actions_by_disc[critical_disc.id].action_type == "escalate_medical_monitor_and_capa"
    assert actions_by_disc[medium_disc.id].status == TriageActionStatus.PENDING
    assert actions_by_disc[medium_disc.id].action_type == "queue_site_data_query"

    assert len(store.list_discrepancies("tenant-alpha")) == 2
    assert len(store.list_triage_actions("tenant-alpha")) == 2
    ok, errors = store.verify_audit_chain("tenant-alpha")
    assert ok, f"Audit chain failed: {errors}"


def test_api_analyze_and_list_discrepancies_endpoints() -> None:
    store = TenantStore(":memory:")
    app = create_app(store=store)
    client = TestClient(app)

    # 1. Analyze inline signals via POST /api/v1/discrepancies/analyze
    analyze_resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={
            "tenant_id": "tenant-alpha",
            "auto_triage": True,
            "persist": True,
            "signals": [
                {
                    "tenant_id": "tenant-alpha",
                    "source": "edc-medidata",
                    "trial_id": "NCT-2026-009",
                    "site_id": "site-002",
                    "protocol_version": "v1.0",
                    "payload": {
                        "expected_protocol_version": "v2.0",
                        "sae_reported_hours": 48,
                    },
                }
            ],
        },
    )
    assert analyze_resp.status_code == 200
    body = analyze_resp.json()
    assert body["tenant_id"] == "tenant-alpha"
    assert body["signals_analyzed"] == 1
    assert body["discrepancies_detected"] == 2
    assert len(body["triage_actions"]) == 2
    assert body["summary"]["by_severity"]["critical"] == 1
    assert body["summary"]["by_severity"]["high"] == 1

    # 2. List persisted discrepancies via GET /api/v1/discrepancies with filters
    list_all = client.get("/api/v1/discrepancies", params={"tenant_id": "tenant-alpha"})
    assert list_all.status_code == 200
    assert list_all.json()["count"] == 2

    list_critical = client.get(
        "/api/v1/discrepancies",
        params={"tenant_id": "tenant-alpha", "severity": "critical"},
    )
    assert list_critical.status_code == 200
    assert list_critical.json()["count"] == 1
    assert list_critical.json()["items"][0]["category"] == "anomaly"

    # 3. Tenant isolation on GET
    list_other = client.get("/api/v1/discrepancies", params={"tenant_id": "tenant-beta"})
    assert list_other.status_code == 200
    assert list_other.json()["count"] == 0


def test_api_analyze_falls_back_to_stored_signals() -> None:
    store = TenantStore(":memory:")
    store.save_signal(
        "tenant-stored",
        _make_signal(
            tenant_id="tenant-stored",
            payload={"dosage_error": True},
        ),
    )
    app = create_app(store=store)
    client = TestClient(app)

    resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": "tenant-stored"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["signals_analyzed"] == 1
    assert data["discrepancies_detected"] == 1
    assert data["discrepancies"][0]["severity"] == "critical"
