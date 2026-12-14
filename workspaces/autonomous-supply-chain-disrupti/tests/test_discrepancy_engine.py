"""Unit and API tests for PR 2.2 — Discrepancy detection, scoring & automated triage."""

from __future__ import annotations

from app.engine import DiscrepancyEngine
from app.store import TenantStore
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import (
    DiscrepancyStatus,
    SeverityLevel,
    Signal,
    SignalSource,
    TriageActionType,
)


def _make_client() -> tuple[TestClient, TenantStore]:
    store = TenantStore(db_path=":memory:")
    app = create_app(store=store)
    return TestClient(app), store


def test_detect_workflow_obstruction_scoring_and_action() -> None:
    store = TenantStore(db_path=":memory:")
    engine = DiscrepancyEngine(store=store)

    sig = Signal(
        tenant_id="tenant-a",
        vendor_id="vendor-port-1",
        tier=1,
        source=SignalSource.LOGISTICS,
        signal_type="shipment_delay",
        payload={"delay_hours": 36, "status": "customs_hold"},
    )
    discrepancies, actions = engine.analyze_signals("tenant-a", [sig])

    assert len(discrepancies) == 1
    assert actions == []
    disc = discrepancies[0]
    assert disc.category == "workflow_obstruction"
    assert disc.severity == SeverityLevel.HIGH
    assert disc.recommended_action == TriageActionType.REROUTE_SHIPMENT
    assert disc.status == DiscrepancyStatus.OPEN
    assert "36.0h" in disc.root_cause_summary


def test_detect_data_drift_from_expected_vs_actual_qty() -> None:
    store = TenantStore(db_path=":memory:")
    engine = DiscrepancyEngine(store=store)

    sig = Signal(
        tenant_id="tenant-a",
        vendor_id="vendor-erp-2",
        tier=2,
        source=SignalSource.ERP,
        signal_type="inventory_sync",
        payload={"expected_qty": 1000, "actual_qty": 450},
    )
    discrepancies, _ = engine.analyze_signals("tenant-a", [sig])

    assert len(discrepancies) == 1
    disc = discrepancies[0]
    assert disc.category == "data_drift"
    # 55% variance -> base 0.88 + tier-2 boost 0.05 = 0.93 -> CRITICAL
    assert disc.severity == SeverityLevel.CRITICAL
    assert disc.recommended_action == TriageActionType.EXPEDITE_ORDER
    assert disc.tier == 2


def test_detect_vendor_anomaly_and_auto_triage() -> None:
    store = TenantStore(db_path=":memory:")
    engine = DiscrepancyEngine(store=store)

    sig = Signal(
        tenant_id="tenant-a",
        vendor_id="vendor-tier3-chip",
        tier=3,
        source=SignalSource.SUPPLIER_PORTAL,
        signal_type="vendor_health",
        payload={"vendor_status": "outage", "defect_rate": 0.25},
    )
    discrepancies, actions = engine.analyze_signals(
        "tenant-a", [sig], auto_triage=True, actor="auto-triager"
    )

    assert len(discrepancies) == 1
    assert len(actions) == 1
    disc = discrepancies[0]
    action = actions[0]
    assert disc.category == "vendor_anomaly"
    assert disc.severity == SeverityLevel.CRITICAL
    assert disc.status == DiscrepancyStatus.TRIAGED
    assert action.action_type == TriageActionType.ACTIVATE_BACKUP_VENDOR
    assert action.discrepancy_id == disc.id

    # Verify persisted status and audit chain integrity
    persisted = store.get_discrepancy("tenant-a", disc.id)
    assert persisted is not None
    assert persisted["payload"]["status"] == DiscrepancyStatus.TRIAGED.value
    valid, errors = store.verify_audit_chain("tenant-a")
    assert valid is True
    assert errors == []


def test_healthy_signal_produces_no_discrepancies() -> None:
    store = TenantStore(db_path=":memory:")
    engine = DiscrepancyEngine(store=store)

    sig = Signal(
        tenant_id="tenant-a",
        vendor_id="vendor-healthy",
        tier=1,
        source=SignalSource.IOT_TELEMETRY,
        signal_type="heartbeat",
        payload={
            "delay_hours": 1.5,
            "expected_qty": 100,
            "actual_qty": 98,
            "defect_rate": 0.01,
            "fulfillment_rate": 0.99,
            "status": "in_transit",
        },
    )
    discrepancies, actions = engine.analyze_signals("tenant-a", [sig])
    assert discrepancies == []
    assert actions == []


def test_api_analyze_stored_signals_and_list_with_filters_and_tenancy() -> None:
    client, store = _make_client()

    # Seed signals for tenant-a and tenant-b
    s1 = Signal(
        tenant_id="tenant-a",
        vendor_id="v-alpha",
        tier=1,
        signal_type="shipment_delay",
        payload={"delay_hours": 16},
    )
    s2 = Signal(
        tenant_id="tenant-a",
        vendor_id="v-beta",
        tier=2,
        signal_type="vendor_outage",
        payload={"vendor_status": "offline"},
    )
    s_other = Signal(
        tenant_id="tenant-b",
        vendor_id="v-other",
        tier=1,
        signal_type="shipment_delay",
        payload={"delay_hours": 80},
    )
    store.save_signal("tenant-a", s1)
    store.save_signal("tenant-a", s2)
    store.save_signal("tenant-b", s_other)

    # Analyze stored signals for tenant-a
    resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": "tenant-a", "auto_triage": False},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == "tenant-a"
    assert body["signals_analyzed"] == 2
    assert body["discrepancies_detected"] == 2

    # List all for tenant-a (must not include tenant-b)
    list_resp = client.get("/api/v1/discrepancies", params={"tenant_id": "tenant-a"})
    assert list_resp.status_code == 200
    assert list_resp.json()["count"] == 2

    # Filter by severity=critical
    crit_resp = client.get(
        "/api/v1/discrepancies",
        params={"tenant_id": "tenant-a", "severity": "critical"},
    )
    assert crit_resp.status_code == 200
    crit_items = crit_resp.json()["discrepancies"]
    assert len(crit_items) == 1
    assert crit_items[0]["vendor_id"] == "v-beta"

    # Tenant-b sees zero discrepancies until analyzed
    b_resp = client.get("/api/v1/discrepancies", params={"tenant_id": "tenant-b"})
    assert b_resp.status_code == 200
    assert b_resp.json()["count"] == 0


def test_api_analyze_rejects_cross_tenant_inline_signal() -> None:
    client, _ = _make_client()

    resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={
            "tenant_id": "tenant-a",
            "signals": [
                {
                    "tenant_id": "tenant-b",
                    "vendor_id": "v-rogue",
                    "signal_type": "shipment_delay",
                    "payload": {"delay_hours": 48},
                }
            ],
        },
    )
    assert resp.status_code == 400
    assert "tenant" in resp.json()["detail"].lower()


def test_api_manual_triage_and_dismiss() -> None:
    client, _ = _make_client()

    analyze = client.post(
        "/api/v1/discrepancies/analyze",
        json={
            "tenant_id": "tenant-a",
            "signals": [
                {
                    "tenant_id": "tenant-a",
                    "vendor_id": "v-1",
                    "signal_type": "inventory_drift",
                    "payload": {"inventory_delta_pct": 22.0},
                }
            ],
        },
    )
    assert analyze.status_code == 200
    disc_id = analyze.json()["discrepancies"][0]["id"]

    # Cross-tenant triage must 404
    cross = client.post(
        f"/api/v1/discrepancies/{disc_id}/triage",
        json={
            "tenant_id": "tenant-b",
            "action_type": "dismiss",
            "rationale": "not ours",
        },
    )
    assert cross.status_code == 404

    # Valid dismiss for tenant-a
    triage = client.post(
        f"/api/v1/discrepancies/{disc_id}/triage",
        json={
            "tenant_id": "tenant-a",
            "action_type": "dismiss",
            "actor": "ops-lead",
            "rationale": "False alarm after physical cycle count",
        },
    )
    assert triage.status_code == 200
    assert triage.json()["action_type"] == "dismiss"

    listed = client.get(
        "/api/v1/discrepancies",
        params={"tenant_id": "tenant-a", "status": "dismissed"},
    )
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
