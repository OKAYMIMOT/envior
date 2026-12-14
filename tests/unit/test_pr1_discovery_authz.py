"""PR 1: Discovery Identity, Authorization, RBAC, and Tenant Isolation tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from packages.dscvrysrch.app import create_app
from packages.dscvrysrch.auth_guard import AuthenticatedPrincipal, DiscoveryTokenRegistry


def _build_secured_client() -> TestClient:
    registry = DiscoveryTokenRegistry(
        {
            "tok-viewer-a": AuthenticatedPrincipal(
                user_id="viewer-1", tenant_id="tenant-a", role="viewer"
            ),
            "tok-researcher-a": AuthenticatedPrincipal(
                user_id="res-1", tenant_id="tenant-a", role="researcher"
            ),
            "tok-operator-a": AuthenticatedPrincipal(
                user_id="op-1", tenant_id="tenant-a", role="operator"
            ),
        }
    )
    app = create_app(require_auth=True, token_registry=registry)
    return TestClient(app)


def test_unauthenticated_mutation_is_rejected() -> None:
    client = _build_secured_client()
    res = client.post("/api/v1/sources", json={"name": "unauth"})
    assert res.status_code == 401


def test_cross_tenant_header_spoofing_is_denied() -> None:
    client = _build_secured_client()
    res = client.get(
        "/api/v1/sources",
        headers={
            "Authorization": "Bearer tok-researcher-a",
            "X-Tenant-Id": "tenant-b",
        },
    )
    assert res.status_code == 403


def test_viewer_cannot_mutate_and_researcher_cannot_launch_factory() -> None:
    client = _build_secured_client()

    # Viewer cannot mutate
    res_viewer = client.post(
        "/api/v1/sources",
        headers={"Authorization": "Bearer tok-viewer-a"},
        json={"name": "blocked"},
    )
    assert res_viewer.status_code == 403

    # Researcher cannot invoke factory launch
    res_factory = client.post(
        "/api/v1/factory/launch",
        headers={"Authorization": "Bearer tok-researcher-a"},
        json={"project_slug": "demo", "roadmap_md": "# r", "prs_md": "# p"},
    )
    assert res_factory.status_code == 403

    # Authenticated researcher CAN create a source in their own tenant
    res_ok = client.post(
        "/api/v1/sources",
        headers={"Authorization": "Bearer tok-researcher-a"},
        json={
            "name": "Authorized Source",
            "connector_type": "public_http",
            "uri": "https://example.org/authz",
            "provenance": {
                "source_owner": "tenant-a",
                "source_version": "1.0.0",
                "license": "CC-BY-4.0",
            },
        },
    )
    assert res_ok.status_code == 201
