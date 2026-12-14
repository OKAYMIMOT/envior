"""Tests for PR 3.1 — Embeddable main Workbench UI at `/` and `/ui`."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def _make_client() -> TestClient:
    return TestClient(create_app())


def test_root_and_ui_routes_return_200_html() -> None:
    client = _make_client()

    for path in ("/", "/ui"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        body = resp.text
        assert 'data-theme="dark"' in body
        assert "Signal Ingestion" in body
        assert "Discrepancy Queue" in body
        assert "Ingested Signals" in body
        assert "applyTriage(" in body


def test_iframe_embeddability_and_pna_headers_on_ui_routes() -> None:
    client = _make_client()

    for path in ("/", "/ui"):
        resp = client.get(path)
        assert resp.status_code == 200
        csp = resp.headers.get("content-security-policy", "")
        assert "frame-ancestors" in csp
        assert "https://enviorlab.app" in csp
        assert resp.headers.get("access-control-allow-private-network") == "true"
        xfo = resp.headers.get("x-frame-options", "").upper()
        assert xfo not in {"DENY", "SAMEORIGIN"}


def test_cors_and_private_network_preflight_headers() -> None:
    client = _make_client()

    preflight = client.options(
        "/api/v1/signals/ingest",
        headers={
            "Origin": "https://enviorlab.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") in {"*", "https://enviorlab.app"}
    assert preflight.headers.get("access-control-allow-private-network") == "true"

    api_resp = client.get(
        "/api/v1/discrepancies?tenant_id=default",
        headers={"Origin": "https://enviorlab.app"},
    )
    assert api_resp.status_code == 200
    assert api_resp.headers.get("access-control-allow-origin") == "*"
    assert api_resp.headers.get("access-control-allow-private-network") == "true"


def test_one_click_triage_endpoint_updates_discrepancy_and_records_action() -> None:
    client = _make_client()

    ingest_resp = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": "ui-tenant",
            "source": "github_security",
            "use_synthetic_fallback": True,
            "records": [],
        },
    )
    assert ingest_resp.status_code == 200
    assert ingest_resp.json()["ingested_count"] > 0

    analyze_resp = client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": "ui-tenant", "auto_triage": False},
    )
    assert analyze_resp.status_code == 200
    discrepancies = analyze_resp.json()["discrepancies"]
    assert len(discrepancies) > 0
    disc_id = discrepancies[0]["id"]

    triage_resp = client.post(
        f"/api/v1/discrepancies/{disc_id}/triage",
        json={
            "tenant_id": "ui-tenant",
            "action_type": "auto_remediate",
            "status": "remediated",
            "actor": "workbench-operator",
            "rationale": "One-click remediation verified",
        },
    )
    assert triage_resp.status_code == 200
    payload = triage_resp.json()
    assert payload["discrepancy_id"] == disc_id
    assert payload["status"] == "remediated"
    assert payload["action"]["action_type"] == "auto_remediate"

    list_resp = client.get("/api/v1/discrepancies?tenant_id=ui-tenant&status=remediated")
    assert list_resp.status_code == 200
    assert any(item["id"] == disc_id for item in list_resp.json()["discrepancies"])

    missing_resp = client.post(
        "/api/v1/discrepancies/disc_nonexistent/triage",
        json={"tenant_id": "ui-tenant", "status": "dismissed"},
    )
    assert missing_resp.status_code == 404
