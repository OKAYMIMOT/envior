"""Unit and API tests for PR 2.1 — Live connector framework & signal ingestion API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.connectors import ConnectorRegistry, normalize_severity
from app.main import create_app
from app.models import SeverityLevel
from app.store import TenantStore


def test_normalize_severity_mappings() -> None:
    assert normalize_severity("CRITICAL") == SeverityLevel.CRITICAL
    assert normalize_severity("ERROR") == SeverityLevel.HIGH
    assert normalize_severity("moderate") == SeverityLevel.MEDIUM
    assert normalize_severity("warning") == SeverityLevel.MEDIUM
    assert normalize_severity("low") == SeverityLevel.LOW
    assert normalize_severity("note") == SeverityLevel.INFO
    assert normalize_severity("unknown-label") == SeverityLevel.MEDIUM


def test_connector_normalization_all_sources() -> None:
    registry = ConnectorRegistry()
    assert set(registry.list_sources()) >= {
        "cicd_compliance",
        "generic",
        "github_security",
        "semgrep",
        "trivy",
    }

    gh_sig = registry.normalize_record(
        "github_security",
        {
            "repository": "org/api",
            "workflow_run_id": "run-1",
            "severity": "critical",
            "title": "Critical CVE",
            "cve_id": "CVE-2026-0001",
        },
        tenant_id="tenant-a",
    )
    assert gh_sig.source == "github_security"
    assert gh_sig.severity == SeverityLevel.CRITICAL
    assert gh_sig.repo == "org/api"
    assert gh_sig.payload["cve_id"] == "CVE-2026-0001"

    trivy_sig = registry.normalize_record(
        "trivy",
        {
            "Target": "org/worker:latest",
            "PipelineID": "pipe-2",
            "Severity": "HIGH",
            "VulnerabilityID": "CVE-2026-0002",
            "PkgName": "libssl",
        },
        tenant_id="tenant-a",
    )
    assert trivy_sig.source == "trivy"
    assert trivy_sig.severity == SeverityLevel.HIGH
    assert trivy_sig.payload["vulnerability_id"] == "CVE-2026-0002"

    semgrep_sig = registry.normalize_record(
        "semgrep",
        {
            "repo": "org/web",
            "pipeline_id": "pipe-3",
            "check_id": "python.security.eval",
            "path": "app.py",
            "start": {"line": 42},
            "extra": {"severity": "ERROR", "message": "Avoid eval()"},
        },
        tenant_id="tenant-a",
    )
    assert semgrep_sig.source == "semgrep"
    assert semgrep_sig.severity == SeverityLevel.HIGH
    assert semgrep_sig.payload["line"] == 42

    comp_sig = registry.normalize_record(
        "cicd_compliance",
        {
            "repo": "org/ledger",
            "pipeline_id": "pipe-4",
            "control_id": "SOC2-CC8.1",
            "severity": "high",
        },
        tenant_id="tenant-a",
    )
    assert comp_sig.source == "cicd_compliance"
    assert comp_sig.payload["control_id"] == "SOC2-CC8.1"


def test_deterministic_synthetic_fallback_fixtures() -> None:
    registry = ConnectorRegistry()
    run1 = registry.get_synthetic_fixtures(source="github_security", tenant_id="t1")
    run2 = registry.get_synthetic_fixtures(source="github_security", tenant_id="t1")
    assert len(run1) == 2
    assert run1 == run2

    all_fixtures = registry.get_synthetic_fixtures(source=None, tenant_id="t1")
    assert len(all_fixtures) >= 5


def test_ingest_api_live_records_and_audit_trail() -> None:
    store = TenantStore(":memory:")
    client = TestClient(create_app(store=store))

    resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "acme",
            "source": "trivy",
            "records": [
                {
                    "id": "sig_live_001",
                    "Target": "acme/checkout:v2",
                    "PipelineID": "gha-777",
                    "VulnerabilityID": "CVE-2026-9999",
                    "Severity": "CRITICAL",
                    "Title": "Critical RCE in base image",
                }
            ],
            "use_synthetic_fallback": True,
            "actor": "ci-webhook",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == "acme"
    assert body["source"] == "trivy"
    assert body["used_synthetic_fallback"] is False
    assert body["ingested_count"] == 1
    assert body["signals"][0]["id"] == "sig_live_001"
    assert len(body["signals"][0]["content_hash"]) == 64

    # Verify persisted record integrity and audit chain
    assert store.verify_record_integrity("acme", "signals", "sig_live_001") is True
    ok, errors = store.verify_audit_chain("acme")
    assert ok is True
    assert errors == []


def test_ingest_api_synthetic_fallback_and_disabled_fallback() -> None:
    store = TenantStore(":memory:")
    client = TestClient(create_app(store=store))

    # Empty records with fallback enabled -> ingests deterministic synthetic fixtures
    resp_fb = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "offline-tenant",
            "source": "github_security",
            "records": [],
            "use_synthetic_fallback": True,
        },
    )
    assert resp_fb.status_code == 200
    data_fb = resp_fb.json()
    assert data_fb["used_synthetic_fallback"] is True
    assert data_fb["ingested_count"] == 2

    # Empty records with fallback disabled -> ingests 0 records
    resp_no_fb = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "offline-tenant",
            "source": "semgrep",
            "records": [],
            "use_synthetic_fallback": False,
        },
    )
    assert resp_no_fb.status_code == 200
    data_no_fb = resp_no_fb.json()
    assert data_no_fb["used_synthetic_fallback"] is False
    assert data_no_fb["ingested_count"] == 0


def test_list_signals_tenant_isolation_and_connectors_endpoint() -> None:
    store = TenantStore(":memory:")
    client = TestClient(create_app(store=store))

    conn_resp = client.get("/api/v1/connectors")
    assert conn_resp.status_code == 200
    assert "github_security" in conn_resp.json()["connectors"]

    client.post(
        "/api/v1/signals/ingest",
        json={"tenant_id": "tenant-1", "source": "trivy", "records": []},
    )
    client.post(
        "/api/v1/signals/ingest",
        json={"tenant_id": "tenant-2", "source": "semgrep", "records": []},
    )

    t1 = client.get("/api/v1/signals", params={"tenant_id": "tenant-1"}).json()
    t2 = client.get("/api/v1/signals", params={"tenant_id": "tenant-2"}).json()
    assert t1["count"] == 1
    assert t2["count"] == 1
    assert t1["signals"][0]["payload"]["source"] == "trivy"
    assert t2["signals"][0]["payload"]["source"] == "semgrep"


def test_ingest_api_validation_error_on_empty_tenant() -> None:
    client = TestClient(create_app())
    resp = client.post(
        "/api/v1/signals/ingest",
        json={"tenant_id": "", "source": "github_security", "records": []},
    )
    assert resp.status_code == 422
