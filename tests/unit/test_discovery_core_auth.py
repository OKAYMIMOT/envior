"""Unit tests for PR 1.2 — Identity, projects and service authorization."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from packages.discovery_contracts.api_contracts import AuthScope
from packages.discovery_core.app import create_app
from packages.discovery_core.auth import (
    AuditOutcome,
    IdentityTenancyStore,
    UserRole,
)
from packages.discovery_core.config import DiscoveryCoreSettings


def _build_test_client() -> tuple[TestClient, IdentityTenancyStore]:
    store = IdentityTenancyStore()
    settings = DiscoveryCoreSettings(environment="test", log_level="WARNING")
    app = create_app(settings=settings, tenancy_store=store)
    return TestClient(app), store


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_unauthenticated_and_invalid_tokens_fail_closed() -> None:
    client, store = _build_test_client()

    resp_missing = client.get("/api/v1/identity/me")
    assert resp_missing.status_code == 401
    assert resp_missing.json()["code"] == "unauthorized"

    resp_invalid = client.get("/api/v1/identity/me", headers=_auth("bad_token"))
    assert resp_invalid.status_code == 401
    assert resp_invalid.json()["code"] == "unauthorized"

    denied = [e for e in store.list_audit_events() if e.outcome == AuditOutcome.DENIED]
    assert len(denied) == 2
    assert all(e.action == "auth.verify" for e in denied)


def test_cross_project_access_fails_closed() -> None:
    client, store = _build_test_client()
    _, alice_token = store.register_user("alice", role=UserRole.RESEARCHER)
    _, bob_token = store.register_user("bob", role=UserRole.RESEARCHER)

    # Alice creates project A and an investigation inside it.
    proj_a = client.post(
        "/api/v1/projects",
        json={"name": "Project Alpha", "project_id": "prj_alpha"},
        headers=_auth(alice_token),
    )
    assert proj_a.status_code == 201
    assert proj_a.json()["owner_id"] == "alice"

    inv_a = client.post(
        "/api/v1/projects/prj_alpha/investigations",
        json={"title": "Alpha Hypothesis 1"},
        headers=_auth(alice_token),
    )
    assert inv_a.status_code == 201
    inv_id = inv_a.json()["investigation_id"]

    # Bob creates project B.
    proj_b = client.post(
        "/api/v1/projects",
        json={"name": "Project Beta", "project_id": "prj_beta"},
        headers=_auth(bob_token),
    )
    assert proj_b.status_code == 201

    # Bob's project list only shows Project Beta.
    bob_projects = client.get("/api/v1/projects", headers=_auth(bob_token))
    assert bob_projects.status_code == 200
    assert [p["project_id"] for p in bob_projects.json()] == ["prj_beta"]

    # Bob cannot read Project Alpha, its investigations, or its audit log.
    for path in [
        "/api/v1/projects/prj_alpha",
        "/api/v1/projects/prj_alpha/investigations",
        f"/api/v1/projects/prj_alpha/investigations/{inv_id}",
        "/api/v1/projects/prj_alpha/audit-events",
        "/api/v1/projects/prj_nonexistent",
    ]:
        resp = client.get(path, headers=_auth(bob_token))
        assert resp.status_code == 403, f"Expected 403 for {path}, got {resp.status_code}"
        assert resp.json()["code"] == "forbidden"

    # Bob cannot mutate Project Alpha.
    resp_del = client.delete(
        f"/api/v1/projects/prj_alpha/investigations/{inv_id}",
        headers=_auth(bob_token),
    )
    assert resp_del.status_code == 403

    # Verify cross-project denial audit events were recorded for prj_alpha.
    alpha_audits = store.list_audit_events(project_id="prj_alpha")
    denied_bob = [
        e
        for e in alpha_audits
        if e.actor_id == "bob" and e.outcome == AuditOutcome.DENIED
    ]
    assert len(denied_bob) >= 5


def test_resource_ownership_and_role_enforcement() -> None:
    client, store = _build_test_client()
    _, admin_token = store.register_user("admin_u", role=UserRole.PROJECT_ADMIN)
    _, res1_token = store.register_user("res_one", role=UserRole.RESEARCHER)
    _, res2_token = store.register_user("res_two", role=UserRole.RESEARCHER)
    _, viewer_token = store.register_user("viewer_u", role=UserRole.VIEWER)

    client.post(
        "/api/v1/projects",
        json={"name": "Shared Lab", "project_id": "prj_shared"},
        headers=_auth(admin_token),
    )
    for member_id, role in [
        ("res_one", UserRole.RESEARCHER.value),
        ("res_two", UserRole.RESEARCHER.value),
        ("viewer_u", UserRole.VIEWER.value),
    ]:
        resp = client.post(
            "/api/v1/projects/prj_shared/members",
            json={"member_id": member_id, "role": role},
            headers=_auth(admin_token),
        )
        assert resp.status_code == 200

    # Viewer can read project but cannot create an investigation.
    assert client.get("/api/v1/projects/prj_shared", headers=_auth(viewer_token)).status_code == 200
    assert (
        client.post(
            "/api/v1/projects/prj_shared/investigations",
            json={"title": "Viewer Attempt"},
            headers=_auth(viewer_token),
        ).status_code
        == 403
    )

    # res_one creates an investigation.
    inv_resp = client.post(
        "/api/v1/projects/prj_shared/investigations",
        json={"title": "Res One Study"},
        headers=_auth(res1_token),
    )
    assert inv_resp.status_code == 201
    inv_id = inv_resp.json()["investigation_id"]

    # res_two can read it, but cannot delete it (not owner, not admin).
    assert (
        client.get(
            f"/api/v1/projects/prj_shared/investigations/{inv_id}",
            headers=_auth(res2_token),
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/v1/projects/prj_shared/investigations/{inv_id}",
            headers=_auth(res2_token),
        ).status_code
        == 403
    )

    # Owner (res_one) can delete it.
    assert (
        client.delete(
            f"/api/v1/projects/prj_shared/investigations/{inv_id}",
            headers=_auth(res1_token),
        ).status_code
        == 204
    )


def test_service_identities_are_strictly_scoped() -> None:
    client, store = _build_test_client()
    _, owner_token = store.register_user("owner_u", role=UserRole.PROJECT_ADMIN)

    client.post(
        "/api/v1/projects",
        json={"name": "Project One", "project_id": "prj_1"},
        headers=_auth(owner_token),
    )
    client.post(
        "/api/v1/projects",
        json={"name": "Project Two", "project_id": "prj_2"},
        headers=_auth(owner_token),
    )

    # Empty scopes must be rejected.
    with pytest.raises(ValueError, match="AuthScope"):
        store.register_service(
            "svc_empty",
            "empty-worker",
            scopes=set(),
            allowed_project_ids={"prj_1"},
        )

    # Register a read-only service scoped exclusively to prj_1.
    _, svc_token = store.register_service(
        "svc_indexer",
        "discovery-indexer",
        scopes={AuthScope.READ},
        allowed_project_ids={"prj_1"},
    )

    me = client.get("/api/v1/identity/me", headers=_auth(svc_token))
    assert me.status_code == 200
    assert me.json()["principal_type"] == "service"
    assert me.json()["service_name"] == "discovery-indexer"
    assert me.json()["allowed_project_ids"] == ["prj_1"]

    # Allowed: read prj_1.
    assert client.get("/api/v1/projects/prj_1", headers=_auth(svc_token)).status_code == 200

    # Denied: write to prj_1 (missing discovery:write scope).
    assert (
        client.post(
            "/api/v1/projects/prj_1/investigations",
            json={"title": "Unauthorized Write"},
            headers=_auth(svc_token),
        ).status_code
        == 403
    )

    # Denied: read prj_2 (cross-project fail-closed).
    assert client.get("/api/v1/projects/prj_2", headers=_auth(svc_token)).status_code == 403

    # Owner can read audit events for prj_1 and see service access + denial.
    audits = client.get("/api/v1/projects/prj_1/audit-events", headers=_auth(owner_token))
    assert audits.status_code == 200
    svc_events = [e for e in audits.json() if e["actor_id"] == "svc_indexer"]
    assert any(
        e["outcome"] == "allowed" and e["action"] == "project.read" for e in svc_events
    )
    assert any(
        e["outcome"] == "denied" and e["action"] == "investigation.create"
        for e in svc_events
    )
