"""Unit and API tests for PR 2.2 — Discrepancy detection, root-cause scoring & automated triage."""

from __future__ import annotations

from app.engine import DiscrepancyEngine
from app.store import TenantStore
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import SeverityLevel, Signal, TriageStatus


def _make_signal(**overrides: object) -> Signal:
    base: dict[str, object] = {
        "tenant_id": "tenant-alpha",
        "repo": "org/payments-api",
        "pipeline_id": "pipe-101",
        "source": "semgrep",
        "severity": SeverityLevel.MEDIUM,
        "title": "Routine check",
        "description": "Standard CI run",
        "payload": {},
    }
    base.update(overrides)
    return Signal(**base)  # type: ignore[arg-type]


def test_detects_workflow_obstruction_and_bypassed_gate() -> None:
    store = TenantStore(":memory:")
    engine = DiscrepancyEngine(store)

    sig_blocked = _make_signal(
        title="Security scan gate failed",
        payload={"gate_status": "blocked", "blocked": True},
    )
    sig_bypassed = _make_signal(
        repo="org/auth-service",
        title="Required SAST check bypassed",
        payload={"gate_status": "bypassed"},
    )

    result = engine.analyze("tenant-alpha", [sig_blocked, sig_bypassed], auto_triage=True)
    obstructions = [d for d in result.discrepancies if d.category == "workflow_obstruction"]
    assert len(obstructions) == 2

    by_signal = {d.signal_id: d for d in obstructions}
    assert by_signal[sig_blocked.id].severity == SeverityLevel.HIGH
    assert by_signal[sig_blocked.id].status == TriageStatus.TRIAGED
    assert by_signal[sig_bypassed.id].severity == SeverityLevel.CRITICAL
    assert by_signal[sig_bypassed.id].status == TriageStatus.IN_PROGRESS
    assert result.auto_triaged == len(result.discrepancies)
    ok, errors = store.verify_audit_chain("tenant-alpha")
    assert ok and errors == []


def test_detects_data_drift_with_version_mismatch() -> None:
    store = TenantStore(":memory:")
    engine = DiscrepancyEngine(store)

    sig = _make_signal(
        source="opa-policy",
        title="Terraform module baseline check",
        payload={"baseline_version": "2.4.0", "observed_version": "2.1.0"},
    )
    result = engine.analyze("tenant-alpha", [sig], auto_triage=False)
    assert result.discrepancies_detected == 1
    assert result.auto_triaged == 0

    disc = result.discrepancies[0]
    assert disc.category == "data_drift"
    assert disc.severity == SeverityLevel.HIGH
    assert disc.status == TriageStatus.OPEN
    assert "2.1.0" in disc.root_cause and "2.4.0" in disc.root_cause


def test_detects_security_anomaly_secret_and_cvss() -> None:
    store = TenantStore(":memory:")
    engine = DiscrepancyEngine(store)

    sig_secret = _make_signal(
        source="gitleaks",
        title="AWS access key committed",
        severity=SeverityLevel.MEDIUM,
        payload={"secret_exposed": True},
    )
    sig_cve = _make_signal(
        source="trivy",
        title="CVE-2026-1234 in openssl",
        severity=SeverityLevel.HIGH,
        payload={"cvss": 9.4, "exploit_available": True, "cve_id": "CVE-2026-1234"},
    )

    result = engine.analyze("tenant-alpha", [sig_secret, sig_cve], auto_triage=True)
    anomalies = [d for d in result.discrepancies if d.category == "anomaly"]
    assert len(anomalies) == 2
    assert all(d.severity == SeverityLevel.CRITICAL for d in anomalies)
    assert any("Revoke and rotate" in d.recommended_action for d in anomalies)
    assert all(a.action_type == "quarantine_and_patch" for a in result.triage_actions)


def test_detects_multi_repo_correlation() -> None:
    store = TenantStore(":memory:")
    engine = DiscrepancyEngine(store)

    signals = [
        _make_signal(repo="org/repo-a", title="Log4j finding", payload={"cve_id": "CVE-2026-9999"}),
        _make_signal(repo="org/repo-b", title="Log4j finding", payload={"cve_id": "CVE-2026-9999"}),
        _make_signal(repo="org/repo-c", title="Log4j finding", payload={"cve_id": "CVE-2026-9999"}),
    ]
    result = engine.analyze("tenant-alpha", signals, auto_triage=True)
    correlated = [d for d in result.discrepancies if d.category == "multi_repo_anomaly"]
    assert len(correlated) == 1
    assert correlated[0].severity == SeverityLevel.CRITICAL
    assert "3 repositories" in correlated[0].summary


def test_benign_signal_produces_no_discrepancies() -> None:
    store = TenantStore(":memory:")
    engine = DiscrepancyEngine(store)

    benign = _make_signal(
        severity=SeverityLevel.INFO,
        title="All unit tests passed",
        description="Clean build with zero warnings",
        payload={"duration_ms": 1200},
    )
    result = engine.analyze("tenant-alpha", [benign], auto_triage=True)
    assert result.analyzed_signals == 1
    assert result.discrepancies_detected == 0
    assert result.auto_triaged == 0


def test_api_analyze_and_list_discrepancies_with_tenant_isolation() -> None:
    store = TenantStore(":memory:")
    app = create_app(store=store)
    client = TestClient(app)

    # Pre-store a signal for tenant-beta to verify stored-signal analysis path
    stored_sig = _make_signal(
        tenant_id="tenant-beta",
        repo="beta/core",
        title="Policy drift detected in Dockerfile",
        payload={"drift_detected": True},
    )
    store.save_signal("tenant-beta", stored_sig, actor="ingestor")

    # Inline analysis for tenant-alpha
    resp_alpha = client.post(
        "/api/v1/discrepancies/analyze",
        json={
            "tenant_id": "tenant-alpha",
            "auto_triage": True,
            "signals": [
                {
                    "tenant_id": "tenant-alpha",
                    "repo": "alpha/web",
                    "pipeline_id": "pipe-9",
                    "source": "trivy",
                    "severity": "high",
                    "title": "High CVSS anomaly",
                    "payload": {"cvss": 8.2},
                }
            ],
        },
    )
    assert resp_alpha.status_code == 200
    body_alpha = resp_alpha.json()
    assert body_alpha["discrepancies_detected"] == 1
    assert body_alpha["auto_triaged"] == 1

    # Stored-signal analysis for tenant-beta (signals omitted)
    resp_beta = client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": "tenant-beta", "auto_triage": False},
    )
    assert resp_beta.status_code == 200
    assert resp_beta.json()["discrepancies_detected"] == 1

    # Listing enforces strict tenant isolation and category/severity filters
    list_alpha = client.get("/api/v1/discrepancies", params={"tenant_id": "tenant-alpha"})
    assert list_alpha.status_code == 200
    assert list_alpha.json()["count"] == 1
    assert list_alpha.json()["discrepancies"][0]["category"] == "anomaly"

    list_beta = client.get(
        "/api/v1/discrepancies",
        params={"tenant_id": "tenant-beta", "category": "data_drift", "status": "open"},
    )
    assert list_beta.status_code == 200
    assert list_beta.json()["count"] == 1
    assert list_beta.json()["discrepancies"][0]["tenant_id"] == "tenant-beta"
