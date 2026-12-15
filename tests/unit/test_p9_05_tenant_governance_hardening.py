"""Unit and API tests for P9-05 Multi-user, tenant, and governance hardening."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.tenant_governance_routes import reset_tenant_governance_engine  # noqa: E402

from app.main import app  # noqa: E402
from packages.common_models.rbac import Permission, Role  # noqa: E402
from packages.common_models.tenant_governance import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    TenantResourceKind,
    TenantStatus,
)
from workers.security.approval_gates import (  # noqa: E402
    ApprovalBypassError,
    ApprovalRequiredError,
    ApprovalStatus,
    GateCategory,
)
from workers.security.tenant_governance import (  # noqa: E402
    QuotaExceededError,
    TenantGovernanceEngine,
    TenantIsolationError,
)


@pytest.fixture(autouse=True)
def _reset_state() -> None:
    reset_tenant_governance_engine()


def _seed_two_tenants(engine: TenantGovernanceEngine) -> None:
    engine.create_tenant("tenant-alpha", "Alpha Corp", owner_id="alice")
    engine.create_tenant("tenant-beta", "Beta Labs", owner_id="bob")
    engine.register_project("tenant-alpha", "proj-a1", "Alpha Core", owner_id="alice")
    engine.register_project("tenant-beta", "proj-b1", "Beta Core", owner_id="bob")

    for kind in TenantResourceKind:
        engine.store_resource(
            tenant_id="tenant-alpha",
            project_id="proj-a1",
            resource_id=f"alpha-{kind.value}",
            kind=kind,
            name=f"Alpha {kind.value}",
            owner_id="alice",
            payload={"classified": f"alpha-{kind.value}-data"},
        )
        engine.store_resource(
            tenant_id="tenant-beta",
            project_id="proj-b1",
            resource_id=f"beta-{kind.value}",
            kind=kind,
            name=f"Beta {kind.value}",
            owner_id="bob",
            payload={"classified": f"beta-{kind.value}-data"},
        )


def test_cross_tenant_isolation_blocks_all_data_planes() -> None:
    """No user can view another tenant's secrets, memory, artifacts, or project data."""
    engine = TenantGovernanceEngine()
    _seed_two_tenants(engine)

    # Alice sees all 4 Alpha data planes and zero Beta data planes.
    alpha_resources = engine.list_tenant_resources(
        actor_id="alice", target_tenant_id="tenant-alpha"
    )
    assert len(alpha_resources) == 4
    assert all(r.tenant_id == "tenant-alpha" for r in alpha_resources)

    # Alice is blocked from viewing every Beta data plane (project, secret, memory, artifact).
    for kind in TenantResourceKind:
        with pytest.raises(TenantIsolationError):
            engine.list_tenant_resources(
                actor_id="alice",
                target_tenant_id="tenant-beta",
                kind=kind,
            )

    # Cross-tenant project access is explicitly flagged and audited.
    decision = engine.check_access(
        actor_id="alice",
        target_tenant_id="tenant-beta",
        permission=Permission.PROJECT_READ,
        project_id="proj-b1",
        resource_kind=TenantResourceKind.SECRET,
    )
    assert decision.allowed is False
    assert decision.cross_tenant_blocked is True

    # Cross-tenant resource storage into another tenant's project is rejected.
    with pytest.raises(TenantIsolationError):
        engine.store_resource(
            tenant_id="tenant-alpha",
            project_id="proj-b1",
            resource_id="injected",
            kind=TenantResourceKind.SECRET,
            name="Injected",
            owner_id="alice",
            payload={"leak": True},
        )


def test_rbac_permission_changes_are_tamper_evidently_audited() -> None:
    """Permission grants and role changes are recorded in the hash-chained audit log."""
    engine = TenantGovernanceEngine()
    _seed_two_tenants(engine)

    engine.grant_membership(
        tenant_id="tenant-alpha",
        user_id="carol",
        roles=[Role.READ_ONLY_VIEWER],
        project_ids=["proj-a1"],
        granted_by="alice",
        reason="Initial onboarding",
    )

    # Carol can read but cannot create environments yet.
    assert (
        engine.check_access(
            actor_id="carol",
            target_tenant_id="tenant-alpha",
            permission=Permission.PROJECT_READ,
            project_id="proj-a1",
        ).allowed
        is True
    )
    assert (
        engine.check_access(
            actor_id="carol",
            target_tenant_id="tenant-alpha",
            permission=Permission.ENV_CREATE,
            project_id="proj-a1",
        ).allowed
        is False
    )

    # Promote Carol to DEVELOPER and verify tamper-evident audit trail.
    engine.update_membership_roles(
        tenant_id="tenant-alpha",
        user_id="carol",
        roles=[Role.DEVELOPER],
        changed_by="alice",
        reason="Promoted to build team",
    )
    assert (
        engine.check_access(
            actor_id="carol",
            target_tenant_id="tenant-alpha",
            permission=Permission.ENV_CREATE,
            project_id="proj-a1",
        ).allowed
        is True
    )

    audit_records = engine.get_tenant_audit_records("tenant-alpha")
    role_changes = [r for r in audit_records if r.action == "rbac:role_change"]
    assert len(role_changes) == 1
    assert role_changes[0].inputs["before_roles"] == [Role.READ_ONLY_VIEWER.value]
    assert role_changes[0].inputs["after_roles"] == [Role.DEVELOPER.value]
    assert role_changes[0].inputs["target_user_id"] == "carol"
    assert engine.audit_log.verify_integrity() is True


def test_scoped_service_identities_enforce_tenant_project_permission_expiry_and_revocation() -> None:
    """Scoped service identities cannot cross tenants, exceed permissions, or work after revocation/expiry."""
    engine = TenantGovernanceEngine()
    _seed_two_tenants(engine)
    engine.register_project("tenant-alpha", "proj-a2", "Alpha Secondary", owner_id="alice")

    provisioned = engine.create_service_identity(
        tenant_id="tenant-alpha",
        service_id="svc-ci-alpha",
        name="Alpha CI Runner",
        allowed_projects=["proj-a1"],
        allowed_permissions=[Permission.PROJECT_READ],
        created_by="alice",
        ttl_seconds=3600,
    )
    token = provisioned.plaintext_token
    assert provisioned.identity.token_sha256 != token

    # Allowed on scoped tenant + project + permission.
    ok = engine.check_access(
        actor_id="svc-ci-alpha",
        target_tenant_id="tenant-alpha",
        permission=Permission.PROJECT_READ,
        project_id="proj-a1",
        service_token=token,
    )
    assert ok.allowed is True

    # Denied on another project in same tenant.
    wrong_proj = engine.check_access(
        actor_id="svc-ci-alpha",
        target_tenant_id="tenant-alpha",
        permission=Permission.PROJECT_READ,
        project_id="proj-a2",
        service_token=token,
    )
    assert wrong_proj.allowed is False

    # Denied on unscoped permission.
    wrong_perm = engine.check_access(
        actor_id="svc-ci-alpha",
        target_tenant_id="tenant-alpha",
        permission=Permission.ENV_DEPLOY,
        project_id="proj-a1",
        service_token=token,
    )
    assert wrong_perm.allowed is False

    # Cross-tenant attempt blocked.
    cross_tenant = engine.check_access(
        actor_id="svc-ci-alpha",
        target_tenant_id="tenant-beta",
        permission=Permission.PROJECT_READ,
        project_id="proj-b1",
        service_token=token,
    )
    assert cross_tenant.allowed is False
    assert cross_tenant.cross_tenant_blocked is True

    # Expired token denied.
    provisioned.identity.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    expired = engine.check_access(
        actor_id="svc-ci-alpha",
        target_tenant_id="tenant-alpha",
        permission=Permission.PROJECT_READ,
        project_id="proj-a1",
        service_token=token,
    )
    assert expired.allowed is False

    # Revoked token denied even if expiry extended.
    provisioned.identity.expires_at = datetime.now(UTC) + timedelta(hours=1)
    engine.revoke_service_identity(
        tenant_id="tenant-alpha", service_id="svc-ci-alpha", revoked_by="alice"
    )
    revoked = engine.check_access(
        actor_id="svc-ci-alpha",
        target_tenant_id="tenant-alpha",
        permission=Permission.PROJECT_READ,
        project_id="proj-a1",
        service_token=token,
    )
    assert revoked.allowed is False


def test_quotas_and_billing_attribution() -> None:
    """Quotas fail closed and billing summarizes spend per project and category."""
    engine = TenantGovernanceEngine()
    _seed_two_tenants(engine)
    engine.register_project("tenant-alpha", "proj-a2", "Alpha ML", owner_id="alice")

    engine.set_quota_policy(
        tenant_id="tenant-alpha",
        updated_by="alice",
        max_projects=3,
        max_storage_mb=100.0,
        max_jobs_per_day=10,
        max_tokens_per_day=50_000,
        max_monthly_spend_usd=25.0,
    )

    engine.record_usage(
        tenant_id="tenant-alpha",
        project_id="proj-a1",
        actor_id="alice",
        category="compute",
        jobs_delta=4,
        tokens_delta=10_000,
        storage_mb_delta=20.0,
        cost_usd=10.5,
    )
    engine.record_usage(
        tenant_id="tenant-alpha",
        project_id="proj-a2",
        actor_id="alice",
        category="inference",
        jobs_delta=3,
        tokens_delta=20_000,
        storage_mb_delta=15.0,
        cost_usd=9.5,
    )

    # Exceeding spend quota raises QuotaExceededError.
    with pytest.raises(QuotaExceededError):
        engine.record_usage(
            tenant_id="tenant-alpha",
            project_id="proj-a2",
            actor_id="alice",
            category="inference",
            cost_usd=10.0,
        )

    summary = engine.get_billing_summary("tenant-alpha")
    assert summary.total_cost_usd == 20.0
    assert summary.cost_by_project == {"proj-a1": 10.5, "proj-a2": 9.5}
    assert summary.cost_by_category == {"compute": 10.5, "inference": 9.5}
    assert summary.utilization_pct["spend"] == 80.0


def test_collaboration_approval_blocks_self_and_cross_tenant_approval() -> None:
    """Approvals enforce separation of duties and strict tenant boundaries."""
    engine = TenantGovernanceEngine()
    _seed_two_tenants(engine)
    engine.grant_membership(
        tenant_id="tenant-alpha",
        user_id="sec-alpha",
        roles=[Role.SECURITY_REVIEWER],
        project_ids=["proj-a1"],
        granted_by="alice",
    )

    req = engine.request_collaboration_approval(
        tenant_id="tenant-alpha",
        requester_id="alice",
        category=GateCategory.PRODUCTION,
        action="deploy:prod",
        resource="proj-a1",
        reason="Release v1.0",
    )
    assert req.status == ApprovalStatus.PENDING

    # Self-approval is prohibited.
    with pytest.raises(ApprovalBypassError):
        engine.decide_collaboration_approval(
            tenant_id="tenant-alpha",
            request_id=req.request_id,
            approver_id="alice",
            approve=True,
        )

    # Cross-tenant approver (Bob from Beta) is blocked.
    with pytest.raises(TenantIsolationError):
        engine.decide_collaboration_approval(
            tenant_id="tenant-alpha",
            request_id=req.request_id,
            approver_id="bob",
            approve=True,
        )

    # Authorized tenant reviewer approves.
    approved = engine.decide_collaboration_approval(
        tenant_id="tenant-alpha",
        request_id=req.request_id,
        approver_id="sec-alpha",
        approve=True,
        note="Security checks passed",
    )
    assert approved.status == ApprovalStatus.APPROVED
    assert approved.decided_by == "sec-alpha"


def test_access_review_export_and_verified_deletion() -> None:
    """Access review, strictly isolated data export, and approval-gated verified deletion work end-to-end."""
    engine = TenantGovernanceEngine()
    _seed_two_tenants(engine)
    engine.grant_membership(
        tenant_id="tenant-alpha",
        user_id="sec-alpha",
        roles=[Role.SECURITY_REVIEWER],
        project_ids=["proj-a1"],
        granted_by="alice",
    )
    engine.create_service_identity(
        tenant_id="tenant-alpha",
        service_id="svc-alpha-bot",
        name="No-Expiry Bot",
        allowed_projects=["proj-a1"],
        allowed_permissions=[Permission.PROJECT_READ],
        created_by="alice",
        ttl_seconds=None,
    )

    # Trigger one cross-tenant attempt so access review captures it.
    engine.check_access(
        actor_id="bob",
        target_tenant_id="tenant-alpha",
        permission=Permission.PROJECT_READ,
    )

    review = engine.run_access_review(tenant_id="tenant-alpha", reviewer_id="sec-alpha")
    assert review.audit_chain_valid is True
    assert review.permission_change_count >= 1
    assert review.denied_cross_tenant_attempts == 1
    assert any(f.subject_id == "svc-alpha-bot" for f in review.findings)

    # Export Alpha data: must contain ONLY Alpha records, zero Beta records, and a valid SHA-256 digest.
    bundle = engine.export_tenant_data(tenant_id="tenant-alpha", requested_by="alice")
    assert bundle.tenant_id == "tenant-alpha"
    assert len(bundle.projects) == 1
    assert len(bundle.resources) == 4
    assert all(r.tenant_id == "tenant-alpha" for r in bundle.resources)
    assert len(bundle.manifest_sha256) == 64

    # Deletion requires an approved SENSITIVE_DATA gate request.
    del_req = engine.request_collaboration_approval(
        tenant_id="tenant-alpha",
        requester_id="alice",
        category=GateCategory.SENSITIVE_DATA,
        action="tenant:delete_data",
        resource="tenant:tenant-alpha",
        reason="GDPR / customer offboarding",
    )
    with pytest.raises(ApprovalRequiredError):
        engine.delete_tenant_data(
            tenant_id="tenant-alpha",
            requested_by="alice",
            approval_request_id=del_req.request_id,
        )

    engine.decide_collaboration_approval(
        tenant_id="tenant-alpha",
        request_id=del_req.request_id,
        approver_id="sec-alpha",
        approve=True,
        note="Verified offboarding ticket",
    )
    receipt = engine.delete_tenant_data(
        tenant_id="tenant-alpha",
        requested_by="alice",
        approval_request_id=del_req.request_id,
    )
    assert receipt.verified_clean is True
    assert receipt.residual_record_count == 0
    assert receipt.deleted_projects == 1
    assert receipt.deleted_resources_by_kind == {
        "project": 1,
        "secret": 1,
        "memory": 1,
        "artifact": 1,
    }
    assert receipt.revoked_service_identities == 1
    assert len(receipt.receipt_sha256) == 64
    assert engine.get_tenant("tenant-alpha").status == TenantStatus.DELETED

    # Tenant Beta remains completely intact.
    beta_resources = engine.list_tenant_resources(actor_id="bob", target_tenant_id="tenant-beta")
    assert len(beta_resources) == 4
    assert engine.audit_log.verify_integrity() is True


def test_control_plane_api_routes_end_to_end() -> None:
    """FastAPI P9-05 endpoints enforce tenant isolation, quotas, audit, export, and deletion."""
    client = TestClient(app)

    # L3 capability provenance endpoint.
    l3_resp = client.get("/api/v1/governance/tenants/capabilities/l3")
    assert l3_resp.status_code == 200
    assert set(l3_resp.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

    # Create two tenants and register projects + secrets.
    assert (
        client.post(
            "/api/v1/governance/tenants",
            json={"tenant_id": "t1", "name": "Tenant One", "owner_id": "u1"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/governance/tenants",
            json={"tenant_id": "t2", "name": "Tenant Two", "owner_id": "u2"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/governance/tenants/t1/projects",
            json={"project_id": "p1", "name": "Proj 1", "owner_id": "u1"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/governance/tenants/t1/resources",
            json={
                "resource_id": "sec-1",
                "project_id": "p1",
                "kind": "secret",
                "name": "API Key",
                "owner_id": "u1",
                "payload": {"key": "masked"},
            },
        ).status_code
        == 201
    )

    # u1 can list t1 secrets; u2 gets 403 Forbidden.
    ok_list = client.get("/api/v1/governance/tenants/t1/resources", headers={"X-Actor-Id": "u1"})
    assert ok_list.status_code == 200
    assert len(ok_list.json()) == 1

    denied_list = client.get(
        "/api/v1/governance/tenants/t1/resources", headers={"X-Actor-Id": "u2"}
    )
    assert denied_list.status_code == 403

    # Grant reviewer, export, and check audit endpoint.
    assert (
        client.post(
            "/api/v1/governance/tenants/t1/memberships",
            json={
                "user_id": "rev1",
                "roles": ["security_reviewer"],
                "project_ids": ["p1"],
                "granted_by": "u1",
            },
        ).status_code
        == 201
    )
    exp = client.post(
        "/api/v1/governance/tenants/t1/export", json={"requested_by": "u1"}
    )
    assert exp.status_code == 200
    assert exp.json()["tenant_id"] == "t1"

    audit = client.get("/api/v1/governance/tenants/t1/audit", headers={"X-Actor-Id": "rev1"})
    assert audit.status_code == 200
    assert audit.json()["chain_valid"] is True
    assert len(audit.json()["records"]) >= 4
