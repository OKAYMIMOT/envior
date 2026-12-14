"""Tests for PR 2.1 — Live connector framework & signal ingestion API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.connectors import ConnectorRegistry
from app.main import create_app
from app.store import TenantStore


def test_connector_registry_lists_builtin_connectors() -> None:
    registry = ConnectorRegistry()
    connectors = registry.list_connectors()
    ids = {c["connector_id"] for c in connectors}
    assert {"edc", "etmf", "lab_feed", "generic"} <= ids


def test_deterministic_synthetic_fallback_fixtures() -> None:
    registry = ConnectorRegistry()
    for connector_id in ("edc", "etmf", "lab_feed", "generic"):
        first, used_first = registry.ingest_with_fallback(
            connector_id=connector_id,
            records=[],
            tenant_id="tenant-alpha",
            use_synthetic_fallback=True,
            trial_id="NCT-2026-999",
        )
        second, used_second = registry.ingest_with_fallback(
            connector_id=connector_id,
            records=[],
            tenant_id="tenant-alpha",
            use_synthetic_fallback=True,
            trial_id="NCT-2026-999",
        )
        assert used_first is True
        assert used_second is True
        assert len(first) >= 1
        assert [s.model_dump(mode="json") for s in first] == [
            s.model_dump(mode="json") for s in second
        ]


def test_ingest_external_edc_records_via_api() -> None:
    store = TenantStore(":memory:")
    client = TestClient(create_app(store=store))

    resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "tenant-bio",
            "connector": "edc",
            "records": [
                {
                    "trial_id": "NCT-5501",
                    "site_id": "site-204",
                    "protocol_version": "v3.0",
                    "event_type": "visit_window_deviation",
                    "subject_id": "SUBJ-204-019",
                    "expected_day": 14,
                    "actual_day": 21,
                    "observed_at": "2026-02-01T12:00:00Z",
                }
            ],
            "use_synthetic_fallback": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == "tenant-bio"
    assert body["connector"] == "edc"
    assert body["ingested_count"] == 1
    assert body["used_synthetic_fallback"] is False
    sig = body["signals"][0]
    assert sig["source"] == "edc_medidata"
    assert sig["trial_id"] == "NCT-5501"
    assert sig["site_id"] == "site-204"
    assert sig["content_hash"] is not None
    assert len(sig["content_hash"]) == 64

    # Verify persisted in store with valid integrity & audit chain
    assert store.verify_record_integrity("tenant-bio", "signals", sig["id"]) is True
    ok, errors = store.verify_audit_chain("tenant-bio")
    assert ok is True
    assert errors == []


def test_ingest_synthetic_fallback_via_api_and_tenant_isolation() -> None:
    store = TenantStore(":memory:")
    client = TestClient(create_app(store=store))

    resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "tenant-a",
            "connector": "etmf",
            "records": [],
            "use_synthetic_fallback": True,
            "trial_id": "NCT-777",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["used_synthetic_fallback"] is True
    assert body["ingested_count"] == 1
    assert body["signals"][0]["source"] == "etmf_veeva"
    assert body["signals"][0]["trial_id"] == "NCT-777"

    # Tenant A sees its signal; Tenant B does not
    list_a = client.get("/api/v1/signals", params={"tenant_id": "tenant-a"})
    list_b = client.get("/api/v1/signals", params={"tenant_id": "tenant-b"})
    assert list_a.status_code == 200
    assert list_a.json()["count"] == 1
    assert list_b.status_code == 200
    assert list_b.json()["count"] == 0


def test_ingest_empty_without_fallback_returns_zero() -> None:
    client = TestClient(create_app(store=TenantStore(":memory:")))
    resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "tenant-empty",
            "connector": "lab_feed",
            "records": [],
            "use_synthetic_fallback": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ingested_count"] == 0
    assert body["used_synthetic_fallback"] is False
    assert body["signals"] == []


def test_ingest_unknown_connector_returns_400() -> None:
    client = TestClient(create_app(store=TenantStore(":memory:")))
    resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "tenant-err",
            "connector": "nonexistent_connector",
            "records": [],
        },
    )
    assert resp.status_code == 400
    assert "Unknown connector" in resp.json()["detail"]


def test_list_connectors_endpoint() -> None:
    client = TestClient(create_app(store=TenantStore(":memory:")))
    resp = client.get("/api/v1/connectors")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] >= 4
    assert any(c["connector_id"] == "edc" for c in body["connectors"])
