"""Tests for PR 3.1 — Embeddable main Workbench UI at `/` and `/ui`."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def _make_client() -> TestClient:
    return TestClient(create_app())


def test_root_and_ui_return_200_html() -> None:
    client = _make_client()
    for path in ("/", "/ui"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        body = resp.text
        assert "<!DOCTYPE html>" in body
        assert "Signal Ingestion" in body
        assert "Discrepancy Queue" in body
        assert "One-Click Triage" in body


def test_ui_embeddability_headers_present() -> None:
    client = _make_client()
    for path in ("/", "/ui"):
        resp = client.get(path, headers={"Origin": "https://enviorlab.app"})
        assert resp.status_code == 200
        csp = resp.headers.get("content-security-policy", "")
        assert "frame-ancestors" in csp
        assert resp.headers.get("access-control-allow-private-network") == "true"
        assert resp.headers.get("access-control-allow-origin") == "*"


def test_cors_preflight_allows_private_network_and_origin() -> None:
    client = _make_client()
    resp = client.options(
        "/api/v1/signals/ingest",
        headers={
            "Origin": "https://enviorlab.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "*"
    assert resp.headers.get("access-control-allow-private-network") == "true"


def test_one_click_triage_endpoint_updates_discrepancy() -> None:
    client = _make_client()
    tenant = "tenant-ui-triage"

    ingest = client.post(
        "/api/v1/signals/ingest",
        json={
            "tenant_id": tenant,
            "connector": "edc",
            "records": [
                {
                    "trial_id": "NCT-2026-001",
                    "site_id": "site-014",
                    "informed_consent_signed": False,
                    "visit_window_days_overdue": 10,
                }
            ],
            "use_synthetic_fallback": False,
        },
    )
    assert ingest.status_code == 200

    analyze = client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": tenant, "auto_triage": True, "persist": True},
    )
    assert analyze.status_code == 200
    discrepancies = analyze.json()["discrepancies"]
    assert len(discrepancies) >= 1
    disc_id = discrepancies[0]["id"]

    triage = client.post(
        f"/api/v1/discrepancies/{disc_id}/triage",
        json={
            "tenant_id": tenant,
            "action_type": "escalate_capa",
            "status": "triaged",
            "actor": "workbench-operator",
            "rationale": "Verified via Workbench UI",
        },
    )
    assert triage.status_code == 200
    payload = triage.json()
    assert payload["discrepancy"]["id"] == disc_id
    assert payload["discrepancy"]["status"] == "triaged"
    assert payload["triage_action"]["action_type"] == "escalate_capa"
    assert payload["triage_action"]["status"] == "executed"


def test_triage_unknown_discrepancy_returns_404() -> None:
    client = _make_client()
    resp = client.post(
        "/api/v1/discrepancies/disc-does-not-exist/triage",
        json={"tenant_id": "tenant-default", "action_type": "mark_resolved", "status": "resolved"},
    )
    assert resp.status_code == 404
