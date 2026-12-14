"""Unit and API tests for PR 2.1 — Live connector framework & signal ingestion API."""

from __future__ import annotations

from app.connectors import (
    ERPConnector,
    IoTTelemetryConnector,
    LogisticsConnector,
    SupplierPortalConnector,
    SyntheticConnector,
    build_default_registry,
)
from app.store import TenantStore
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import SignalSource


def _make_client() -> tuple[TestClient, TenantStore]:
    store = TenantStore(db_path=":memory:")
    application = create_app(store=store)
    return TestClient(application), store


def test_list_connectors_endpoint() -> None:
    client, _ = _make_client()
    resp = client.get("/api/v1/connectors")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 5
    sources = {item["source"] for item in body["connectors"]}
    assert sources == {
        "erp",
        "logistics",
        "supplier_portal",
        "iot_telemetry",
        "synthetic",
    }


def test_erp_connector_normalization_and_tier_clamping() -> None:
    conn = ERPConnector()
    sig = conn.normalize(
        "tenant-a",
        {
            "supplier_code": "VND-APEX-01",
            "tier": 9,
            "event_type": "erp_lead_time_slip",
            "po_number": "PO-999",
            "sku": "SKU-MCU-7",
            "delay_days": 11,
            "quantity_at_risk": 2500,
        },
    )
    assert sig.tenant_id == "tenant-a"
    assert sig.vendor_id == "VND-APEX-01"
    assert sig.tier == 5
    assert sig.source == SignalSource.ERP
    assert sig.payload["po_number"] == "PO-999"
    assert sig.payload["delay_days"] == 11.0
    assert sig.content_hash is not None and len(sig.content_hash) == 64


def test_ingest_live_records_across_connectors_and_persist() -> None:
    client, store = _make_client()

    erp_resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "acme-corp",
            "source": "erp",
            "actor": "erp-sync",
            "records": [
                {
                    "id": "sig-erp-live-1",
                    "supplier_code": "VND-T1-ALPHA",
                    "tier": 1,
                    "po_number": "PO-4421",
                    "sku": "SKU-PCB-400",
                    "delay_days": 7,
                    "quantity_at_risk": 800,
                }
            ],
        },
    )
    assert erp_resp.status_code == 201
    erp_body = erp_resp.json()
    assert erp_body["ingested_count"] == 1
    assert erp_body["used_fallback"] is False
    assert erp_body["signals"][0]["id"] == "sig-erp-live-1"
    assert erp_body["signals"][0]["vendor_id"] == "VND-T1-ALPHA"

    log_resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "acme-corp",
            "source": "logistics",
            "records": [
                {
                    "id": "sig-log-live-1",
                    "vendor_id": "VND-T1-ALPHA",
                    "shipment_id": "SHP-777",
                    "carrier": "MAERSK",
                    "port_code": "USLAX",
                    "eta_slip_hours": 48,
                }
            ],
        },
    )
    assert log_resp.status_code == 201
    assert log_resp.json()["ingested_count"] == 1

    # Verify persistence, integrity, and audit chain in TenantStore
    assert store.verify_record_integrity("acme-corp", "signals", "sig-erp-live-1")
    assert store.verify_record_integrity("acme-corp", "signals", "sig-log-live-1")
    ok, errors = store.verify_audit_chain("acme-corp")
    assert ok is True
    assert errors == []

    # Verify GET /api/v1/signals returns tenant-scoped records
    list_resp = client.get("/api/v1/signals", params={"tenant_id": "acme-corp"})
    assert list_resp.status_code == 200
    assert list_resp.json()["count"] == 2

    # Verify tenant isolation
    other_resp = client.get("/api/v1/signals", params={"tenant_id": "other-tenant"})
    assert other_resp.status_code == 200
    assert other_resp.json()["count"] == 0


def test_deterministic_synthetic_fallback_fixtures() -> None:
    client_1, _ = _make_client()
    client_2, _ = _make_client()

    payload = {
        "tenant_id": "offline-tenant",
        "source": "synthetic",
        "records": [],
        "use_synthetic_fallback": True,
        "fallback_limit": 3,
    }
    r1 = client_1.post("/api/v1/signals/ingest", json=payload)
    r2 = client_2.post("/api/v1/signals/ingest", json=payload)

    assert r1.status_code == 201
    assert r2.status_code == 201
    b1, b2 = r1.json(), r2.json()
    assert b1["used_fallback"] is True
    assert b1["ingested_count"] == 3
    assert [s["id"] for s in b1["signals"]] == [s["id"] for s in b2["signals"]]
    assert [s["content_hash"] for s in b1["signals"]] == [
        s["content_hash"] for s in b2["signals"]
    ]
    assert [s["tier"] for s in b1["signals"]] == [1, 2, 3]


def test_empty_records_without_fallback_returns_422() -> None:
    client, _ = _make_client()
    resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "acme-corp",
            "source": "erp",
            "records": [],
            "use_synthetic_fallback": False,
        },
    )
    assert resp.status_code == 422


def test_all_builtin_connectors_support_synthetic_fallback() -> None:
    registry = build_default_registry()
    store = TenantStore(db_path=":memory:")
    for conn in (
        ERPConnector(),
        LogisticsConnector(),
        SupplierPortalConnector(),
        IoTTelemetryConnector(),
        SyntheticConnector(),
    ):
        signals, used_fallback = registry.ingest_records(
            tenant_id="tenant-synth",
            source=conn.source,
            records=[],
            store=store,
            use_synthetic_fallback=True,
        )
        assert used_fallback is True
        assert len(signals) >= 1
        assert all(s.source == conn.source for s in signals)
