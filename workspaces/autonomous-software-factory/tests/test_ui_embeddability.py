"""Tests for PR 3.1: Embeddable main Workbench UI at / and /ui."""

from __future__ import annotations

import pytest
from app.config import Settings
from app.ui import FRAME_ANCESTORS_CSP, render_workbench_html
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client() -> TestClient:
    settings = Settings(
        service_name="autonomous-software-factory",
        version="0.3.1",
        environment="test",
        db_path=":memory:",
    )
    app = create_app(settings=settings)
    return TestClient(app)


@pytest.mark.parametrize("path", ["/", "/ui"])
def test_ui_routes_return_200_html_with_embed_headers(client: TestClient, path: str) -> None:
    response = client.get(path, headers={"Origin": "https://enviorlab.app"})
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]

    # Iframe embeddability headers
    csp = response.headers.get("content-security-policy", "")
    assert "frame-ancestors" in csp
    assert csp == FRAME_ANCESTORS_CSP
    assert "x-frame-options" not in response.headers

    # Private Network Access & CORS headers
    assert response.headers.get("access-control-allow-private-network") == "true"
    assert response.headers.get("access-control-allow-origin") == "*"

    # Workbench UI content checks
    body = response.text
    assert 'class="dark"' in body
    assert "Autonomous Software Factory — Workbench" in body
    assert "metric-signals" in body
    assert "metric-discrepancies" in body
    assert "ingest-form" in body
    assert "discrepancy-queue" in body
    assert "/api/v1/signals/ingest" in body
    assert "/api/v1/discrepancies/analyze" in body
    assert "/triage" in body


def test_cors_preflight_includes_private_network_header(client: TestClient) -> None:
    response = client.options(
        "/api/v1/signals/ingest",
        headers={
            "Origin": "https://enviorlab.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "*"
    assert "POST" in response.headers.get("access-control-allow-methods", "")
    assert response.headers.get("access-control-allow-private-network") == "true"


def test_api_routes_include_cors_and_private_network_headers(client: TestClient) -> None:
    response = client.get("/api/v1/discrepancies", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "*"
    assert response.headers.get("access-control-allow-private-network") == "true"


def test_render_workbench_html_escapes_metadata() -> None:
    rendered = render_workbench_html(
        service_name="svc<script>alert(1)</script>",
        version="1.0.0",
        environment="prod",
    )
    assert "<script>alert(1)</script>" not in rendered
    assert "svc&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
