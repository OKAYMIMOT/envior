"""Contract, auth, pagination, and error semantics tests for PR 1.8 Discovery API."""

from __future__ import annotations

import pytest
from app.discovery_routes import reset_discovery_store
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
ADMIN_HEADERS = {"x-user-role": "platform_admin"}


@pytest.fixture(autouse=True)
def _clean_store() -> None:
    reset_discovery_store()


def test_discovery_contract_and_openapi_docs() -> None:
    resp = client.get("/api/v1/discovery/contract", headers=ADMIN_HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["api_version"] == "v1"
    assert "schema_version" in body

    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    for expected in (
        "/api/v1/discovery/sources",
        "/api/v1/discovery/claims",
        "/api/v1/discovery/evidence",
        "/api/v1/discovery/investigations",
        "/api/v1/discovery/graph/query",
        "/api/v1/discovery/memory",
    ):
        assert expected in paths


def test_discovery_authorization_rbac_and_token_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    # Viewer role can read but cannot write
    resp = client.post(
        "/api/v1/discovery/sources",
        json={"title": "Doc", "uri": "https://example.com"},
        headers={"x-user-role": "read_only_viewer"},
    )
    assert resp.status_code == 403

    read_resp = client.get("/api/v1/discovery/sources", headers=ADMIN_HEADERS)
    assert read_resp.status_code == 200

    # Token mode enforces Bearer token
    monkeypatch.setenv("ENVIOR_AUTH_MODE", "token")
    monkeypatch.setenv("ENVIOR_API_TOKEN", "secret-token")
    unauth = client.get("/api/v1/discovery/sources")
    assert unauth.status_code == 401

    auth_ok = client.get(
        "/api/v1/discovery/sources",
        headers={"Authorization": "Bearer secret-token"},
    )
    assert auth_ok.status_code == 200


def test_discovery_pagination_and_error_semantics() -> None:
    for i in range(3):
        r = client.post(
            "/api/v1/discovery/sources",
            json={"title": f"Source {i}", "uri": f"https://example.com/{i}"},
            headers=ADMIN_HEADERS,
        )
        assert r.status_code == 201

    page1 = client.get("/api/v1/discovery/sources?limit=2&offset=0", headers=ADMIN_HEADERS).json()
    assert page1["total"] == 3
    assert len(page1["items"]) == 2
    assert page1["has_more"] is True

    page2 = client.get("/api/v1/discovery/sources?limit=2&offset=2", headers=ADMIN_HEADERS).json()
    assert page2["total"] == 3
    assert len(page2["items"]) == 1
    assert page2["has_more"] is False

    missing = client.get("/api/v1/discovery/sources/src_missing", headers=ADMIN_HEADERS)
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "not_found"


def test_discovery_end_to_end_domains() -> None:
    src = client.post(
        "/api/v1/discovery/sources",
        json={"title": "Paper", "uri": "https://arxiv.org/abs/0000.0000"},
        headers=ADMIN_HEADERS,
    ).json()
    assert (
        client.get(f"/api/v1/discovery/sources/{src['id']}", headers=ADMIN_HEADERS).status_code
        == 200
    )

    clm = client.post(
        "/api/v1/discovery/claims",
        json={"statement": "Model X improves recall", "source_id": src["id"], "confidence": 0.9},
        headers=ADMIN_HEADERS,
    ).json()
    assert (
        client.get(f"/api/v1/discovery/claims/{clm['id']}", headers=ADMIN_HEADERS).status_code
        == 200
    )

    evd = client.post(
        "/api/v1/discovery/evidence",
        json={"claim_id": clm["id"], "source_id": src["id"], "excerpt": "Table 1 shows +12%"},
        headers=ADMIN_HEADERS,
    ).json()
    assert (
        client.get(f"/api/v1/discovery/evidence/{evd['id']}", headers=ADMIN_HEADERS).status_code
        == 200
    )

    inv = client.post(
        "/api/v1/discovery/investigations",
        json={"title": "Recall study", "hypothesis": "Model X generalizes"},
        headers=ADMIN_HEADERS,
    ).json()
    assert (
        client.get(
            f"/api/v1/discovery/investigations/{inv['id']}", headers=ADMIN_HEADERS
        ).status_code
        == 200
    )

    n1 = client.post(
        "/api/v1/discovery/graph/nodes",
        json={"label": "Model X", "node_type": "model"},
        headers=ADMIN_HEADERS,
    ).json()
    n2 = client.post(
        "/api/v1/discovery/graph/nodes",
        json={"label": "Dataset Y", "node_type": "dataset"},
        headers=ADMIN_HEADERS,
    ).json()
    edge_resp = client.post(
        "/api/v1/discovery/graph/edges",
        json={"source_node_id": n1["id"], "target_node_id": n2["id"], "relation": "evaluated_on"},
        headers=ADMIN_HEADERS,
    )
    assert edge_resp.status_code == 201
    graph_q = client.get(
        "/api/v1/discovery/graph/query?node_type=model", headers=ADMIN_HEADERS
    ).json()
    assert graph_q["total"] == 1

    mem = client.post(
        "/api/v1/discovery/memory",
        json={"key": "model-x-recall", "content": "+12% recall", "evidence_ids": [evd["id"]]},
        headers=ADMIN_HEADERS,
    ).json()
    assert (
        client.get(f"/api/v1/discovery/memory/{mem['id']}", headers=ADMIN_HEADERS).status_code
        == 200
    )
