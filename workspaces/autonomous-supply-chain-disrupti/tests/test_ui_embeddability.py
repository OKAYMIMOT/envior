"""Tests for PR 3.1 — Embeddable main Workbench UI at / and /ui."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_ui_routes_return_200_html_with_workbench_sections() -> None:
    client = _client()
    for path in ("/", "/ui"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        body = resp.text
        assert "Signal Ingestion" in body
        assert "Discrepancy Queue" in body
        assert "/api/v1/signals/ingest" in body
        assert "/api/v1/discrepancies/analyze" in body
        assert "/api/v1/discrepancies" in body
        assert "runTriage" in body


def test_ui_iframe_and_private_network_headers() -> None:
    client = _client()
    for path in ("/", "/ui"):
        resp = client.get(path)
        assert resp.status_code == 200
        csp = resp.headers.get("content-security-policy", "")
        assert "frame-ancestors" in csp
        assert resp.headers.get("access-control-allow-private-network") == "true"
        assert "x-frame-options" not in {k.lower() for k in resp.headers}


def test_cors_and_preflight_headers_on_ui_and_api() -> None:
    client = _client()
    origin = "https://enviorlab.app"

    get_resp = client.get("/ui", headers={"Origin": origin})
    assert get_resp.status_code == 200
    assert get_resp.headers.get("access-control-allow-origin") == "*"
    assert get_resp.headers.get("access-control-allow-private-network") == "true"

    preflight = client.options(
        "/api/v1/signals/ingest",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == "*"
    assert preflight.headers.get("access-control-allow-private-network") == "true"
