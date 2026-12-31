"""Tests for PR 1.3 — Phase 3: Reusable Platform Architecture.

Covers:
1. Modular tenant context & zero-fork organization provisioning
2. Global identity, multi-org roles, invitations, revocation, workspace switching
3. Versioned & audited organization configuration engine with validation
4. Module registry, dependency checks, and server-side permission enforcement
5. Live FastAPI Control Plane router mounting in apps/control-plane/app/main.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.platform_architecture import (
    AccessDeniedError,
    ConfigValidationError,
    ModuleDependencyError,
    PlatformArchitectureEngine,
)


def _load_control_plane_client() -> TestClient:
    import importlib.util  # noqa: PLC0415

    from fastapi import FastAPI  # noqa: PLC0415

    cp_app_dir = Path(__file__).resolve().parents[1] / "apps" / "control-plane" / "app"
    # Verify live wiring in apps/control-plane/app/main.py
    main_src = (cp_app_dir / "main.py").read_text(encoding="utf-8")
    assert (
        "from app.platform_architecture_routes import router as platform_architecture_router"
        in main_src
    )
    assert "app.include_router(platform_architecture_router)" in main_src

    spec = importlib.util.spec_from_file_location(
        "platform_architecture_routes", cp_app_dir / "platform_architecture_routes.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["platform_architecture_routes"] = mod
    spec.loader.exec_module(mod)

    test_app = FastAPI()
    test_app.include_router(mod.router)
    return TestClient(test_app)


def test_global_identity_multi_org_roles_and_workspace_switching() -> None:
    engine = PlatformArchitectureEngine()
    org_a = engine.provision_organization(slug="org-alpha", name="Alpha Relief")
    org_b = engine.provision_organization(slug="org-beta", name="Beta Pantry")

    user = engine.register_user(email="alex@example.org", display_name="Alex")
    # Duplicate email must be rejected
    with pytest.raises(ValueError, match="already registered"):
        engine.register_user(email="ALEX@example.org", display_name="Alex Dup")

    # Different roles in different organizations
    engine.add_membership(user_id=user.user_id, org_id=org_a.org_id, role="org_admin")
    inv = engine.invite_member(
        org_id=org_b.org_id, email="alex@example.org", role="volunteer", invited_by="system"
    )
    mem_b = engine.accept_invitation(invitation_id=inv.invitation_id, user_id=user.user_id)
    assert mem_b.role == "volunteer"

    # Switch workspace between orgs and build tenant context
    sess_a = engine.switch_workspace(user_id=user.user_id, target_org_id=org_a.org_id)
    ctx_a = engine.build_tenant_context(session_id=sess_a.session_id)
    assert ctx_a.org_id == org_a.org_id
    assert ctx_a.role == "org_admin"
    assert "modules:manage" in ctx_a.permissions

    sess_b = engine.switch_workspace(user_id=user.user_id, target_org_id=org_b.org_id)
    ctx_b = engine.build_tenant_context(session_id=sess_b.session_id)
    assert ctx_b.org_id == org_b.org_id
    assert ctx_b.role == "volunteer"
    assert "modules:manage" not in ctx_b.permissions

    # Revoking membership invalidates session and blocks workspace switching
    engine.revoke_membership(user_id=user.user_id, org_id=org_b.org_id)
    with pytest.raises(AccessDeniedError):
        engine.build_tenant_context(session_id=sess_b.session_id)
    with pytest.raises(AccessDeniedError):
        engine.switch_workspace(user_id=user.user_id, target_org_id=org_b.org_id)


def test_org_configuration_engine_validation_versioning_and_audit() -> None:
    engine = PlatformArchitectureEngine()
    org = engine.provision_organization(slug="coastal-aid", name="Coastal Aid")

    v1 = engine.get_org_config(org.org_id)
    assert v1.version == 1
    assert v1.config["profile_name"] == "Coastal Aid"

    v2 = engine.update_org_config(
        org_id=org.org_id,
        updates={
            "branding_primary_color": "#10b981",
            "timezone": "America/New_York",
            "resource_categories": ["food", "hygiene", "medical"],
        },
        actor_user_id="usr_admin",
    )
    assert v2.version == 2
    assert v2.config["branding_primary_color"] == "#10b981"
    assert v2.config["timezone"] == "America/New_York"

    audit = engine.get_org_config_audit(org.org_id)
    assert len(audit) == 2
    assert set(audit[-1].changed_fields) == {
        "branding_primary_color",
        "timezone",
        "resource_categories",
    }

    # Invalid color or unknown key rejected
    with pytest.raises(ConfigValidationError):
        engine.update_org_config(
            org_id=org.org_id,
            updates={"branding_primary_color": "not-a-hex"},
            actor_user_id="usr_admin",
        )
    with pytest.raises(ConfigValidationError):
        engine.update_org_config(
            org_id=org.org_id,
            updates={"unknown_field": True},
            actor_user_id="usr_admin",
        )


def test_module_registry_dependencies_and_server_side_enforcement() -> None:
    engine = PlatformArchitectureEngine()
    org = engine.provision_organization(slug="valley-hub", name="Valley Hub")
    admin = engine.register_user(email="lead@valley.org", display_name="Lead")
    viewer = engine.register_user(email="viewer@valley.org", display_name="Viewer")
    engine.add_membership(user_id=admin.user_id, org_id=org.org_id, role="org_admin")
    engine.add_membership(user_id=viewer.user_id, org_id=org.org_id, role="viewer")

    # operations_engine depends on resource_engine -> must fail before dependency is active
    with pytest.raises(ModuleDependencyError):
        engine.activate_module(org.org_id, "operations_engine", actor_user_id=admin.user_id)

    # Activate in dependency order
    engine.activate_module(org.org_id, "resource_engine", actor_user_id=admin.user_id)
    engine.activate_module(org.org_id, "operations_engine", actor_user_id=admin.user_id)

    # Cannot deactivate resource_engine while operations_engine depends on it
    with pytest.raises(ModuleDependencyError):
        engine.deactivate_module(org.org_id, "resource_engine", actor_user_id=admin.user_id)

    # Cannot deactivate core module
    with pytest.raises(ModuleDependencyError):
        engine.deactivate_module(org.org_id, "platform_core", actor_user_id=admin.user_id)

    # Server-side enforcement: admin allowed, viewer denied on operations_engine
    allowed = engine.enforce_module_access(
        org_id=org.org_id,
        user_id=admin.user_id,
        module_key="operations_engine",
        required_permission="operations:execute",
    )
    assert allowed["allowed"] is True

    with pytest.raises(AccessDeniedError):
        engine.enforce_module_access(
            org_id=org.org_id,
            user_id=viewer.user_id,
            module_key="operations_engine",
        )

    # Inactive module denied even for org_admin
    with pytest.raises(AccessDeniedError):
        engine.enforce_module_access(
            org_id=org.org_id,
            user_id=admin.user_id,
            module_key="integration_engine",
        )


def test_live_control_plane_platform_architecture_routes() -> None:
    client = _load_control_plane_client()

    snap = client.get("/api/v1/platform-architecture/snapshot")
    assert snap.status_code == 200
    body = snap.json()
    assert len(body["organizations"]) >= 1
    assert len(body["registered_modules"]) >= 5

    # Provision a new org via live HTTP API
    create_org = client.post(
        "/api/v1/platform-architecture/organizations",
        json={"slug": "northstar-aid", "name": "Northstar Aid"},
    )
    assert create_org.status_code == 201
    org_id = create_org.json()["org_id"]

    # Register user + membership + update config + activate module + enforce access
    u = client.post(
        "/api/v1/platform-architecture/users",
        json={"email": "ops@northstar.example", "display_name": "Northstar Ops"},
    )
    assert u.status_code == 201
    user_id = u.json()["user_id"]

    m = client.post(
        "/api/v1/platform-architecture/memberships",
        json={"user_id": user_id, "org_id": org_id, "role": "ops_manager"},
    )
    assert m.status_code == 201

    cfg = client.patch(
        f"/api/v1/platform-architecture/organizations/{org_id}/config",
        json={"updates": {"timezone": "America/Chicago"}, "actor_user_id": user_id},
    )
    assert cfg.status_code == 200
    assert cfg.json()["version"] == 2

    act = client.post(
        f"/api/v1/platform-architecture/organizations/{org_id}/modules/resource_engine/activate",
        json={"actor_user_id": user_id},
    )
    assert act.status_code == 200
    assert act.json()["enabled"] is True

    enforce = client.post(
        "/api/v1/platform-architecture/modules/enforce",
        json={
            "org_id": org_id,
            "user_id": user_id,
            "module_key": "resource_engine",
            "required_permission": "resources:write",
        },
    )
    assert enforce.status_code == 200
    assert enforce.json()["allowed"] is True

    # Denied when module not activated
    denied = client.post(
        "/api/v1/platform-architecture/modules/enforce",
        json={"org_id": org_id, "user_id": user_id, "module_key": "integration_engine"},
    )
    assert denied.status_code == 403
