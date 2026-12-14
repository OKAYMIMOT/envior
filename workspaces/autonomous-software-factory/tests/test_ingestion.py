"""PR 2.1 — Tests for live connector framework & signal ingestion API."""

from __future__ import annotations

from app.connectors import ConnectorRegistry
from app.store import PersistentStore
from fastapi.testclient import TestClient

from app.main import create_app


def _make_client() -> tuple[TestClient, PersistentStore]:
    store = PersistentStore(":memory:")
    app = create_app(store=store)
    return TestClient(app), store


def test_connectors_endpoint_lists_builtin_connectors() -> None:
    client, _ = _make_client()
    resp = client.get("/api/v1/connectors")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] >= 3
    assert set(["github_actions", "telemetry", "webhook"]).issubset(set(body["connectors"]))


def test_github_actions_and_telemetry_normalization() -> None:
    registry = ConnectorRegistry()
    gh_sig = registry.normalize(
        "github_actions",
        {
            "repo": "envior/asf",
            "workflow": "ci",
            "conclusion": "failure",
            "duration_ms": 15000,
        },
        tenant_id="tenant-a",
    )
    assert gh_sig.source == "github_actions"
    assert gh_sig.signal_type == "ci_failure"
    assert gh_sig.payload["repo"] == "envior/asf"
    assert gh_sig.content_hash is not None

    tel_sig = registry.normalize(
        "telemetry",
        {
            "service": "worker",
            "metric": "p99_latency_ms",
            "value": 920.0,
            "threshold": 500.0,
        },
        tenant_id="tenant-a",
    )
    assert tel_sig.source == "telemetry"
    assert tel_sig.signal_type == "metric_drift"
    assert tel_sig.payload["breached"] is True

    custom_sig = registry.normalize(
        "custom_scanner",
        {"signal_type": "license_mismatch", "payload": {"pkg": "foo"}},
        tenant_id="tenant-a",
    )
    assert custom_sig.source == "custom_scanner"
    assert custom_sig.signal_type == "license_mismatch"
    assert custom_sig.payload == {"pkg": "foo"}


def test_synthetic_fixtures_are_deterministic() -> None:
    registry = ConnectorRegistry()
    first = registry.synthetic_signals("github_actions", tenant_id="tenant-det")
    second = registry.synthetic_signals("github_actions", tenant_id="tenant-det")
    assert len(first) == len(second) == 2
    for a, b in zip(first, second, strict=True):
        assert a.source == b.source
        assert a.signal_type == b.signal_type
        assert a.payload == b.payload
        assert a.observed_at == b.observed_at
        assert a.content_hash == b.content_hash


def test_ingest_api_persists_signals_and_audit_trail() -> None:
    client, store = _make_client()
    resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "acme",
            "source": "github_actions",
            "records": [
                {
                    "repo": "acme/core",
                    "workflow": "unit-tests",
                    "conclusion": "failure",
                    "duration_ms": 32100,
                },
                {
                    "repo": "acme/core",
                    "workflow": "lint",
                    "conclusion": "success",
                    "duration_ms": 4100,
                },
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == "acme"
    assert body["source"] == "github_actions"
    assert body["ingested"] == 2
    assert body["used_synthetic_fallback"] is False
    assert len(body["signals"]) == 2
    assert body["signals"][0]["signal_type"] == "ci_failure"
    assert body["signals"][1]["signal_type"] == "ci_run"

    # Verify tenant-scoped listing & integrity
    listed = client.get("/api/v1/signals", params={"tenant_id": "acme"})
    assert listed.status_code == 200
    assert listed.json()["count"] == 2

    other = client.get("/api/v1/signals", params={"tenant_id": "other-tenant"})
    assert other.status_code == 200
    assert other.json()["count"] == 0

    ok, errors = store.verify_ledger("acme")
    assert ok is True
    assert errors == []


def test_ingest_api_synthetic_fallback_and_empty_rejection() -> None:
    client, _ = _make_client()

    # Empty without fallback -> 400
    bad = client.post(
        "/api/v1/signals/ingest",
        json={"tenant_id": "acme", "source": "telemetry", "records": []},
    )
    assert bad.status_code == 400

    # Empty with synthetic fallback -> 200 with deterministic fixtures
    good = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "acme",
            "source": "telemetry",
            "records": [],
            "use_synthetic_fallback": True,
        },
    )
    assert good.status_code == 200
    body = good.json()
    assert body["used_synthetic_fallback"] is True
    assert body["ingested"] == 2
    assert any(s["signal_type"] == "metric_drift" for s in body["signals"])
