"""Unit and live API tests for PR 1.13 — Tenant Ownership & Forced RLS Enforcement."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.tenant_ownership_engine import TenantOwnershipEngine  # noqa: E402

from app.main import app  # noqa: E402


def test_same_tenant_access_allowed() -> None:
    engine = TenantOwnershipEngine()
    decision = engine.evaluate_access(
        actor_user_id="user_maya",
        session_org_id="org_harborlight_metro",
        record_id="rec_don_101",
        action="read",
    )
    assert decision.allowed is True
    assert decision.database_rls_passed is True
    assert decision.application_auth_passed is True
    assert decision.is_cross_tenant is False


def test_cross_tenant_read_write_delete_denied() -> None:
    engine = TenantOwnershipEngine()
    for action in ("read", "write", "delete"):
        decision = engine.evaluate_access(
            actor_user_id="user_sofia",
            session_org_id="org_cascade_relief",
            record_id="rec_don_101",
            action=action,
        )
        assert decision.allowed is False
        assert decision.database_rls_passed is False
        assert decision.application_auth_passed is False
        assert decision.is_cross_tenant is True
        assert decision.enforcement_layer == "both"


def test_rls_bypass_attempt_denied() -> None:
    engine = TenantOwnershipEngine()
    assert engine.runtime_role.is_restricted is True
    decision = engine.evaluate_access(
        actor_user_id="user_maya",
        session_org_id="org_harborlight_metro",
        record_id="rec_don_101",
        action="read",
        simulate_bypass_rls=True,
    )
    assert decision.allowed is False
    assert decision.database_rls_passed is False
    assert "bypass RLS" in decision.reason


def test_revoked_membership_denied() -> None:
    engine = TenantOwnershipEngine()
    decision = engine.evaluate_access(
        actor_user_id="user_revoked",
        session_org_id="org_harborlight_metro",
        record_id="rec_don_101",
        action="read",
    )
    assert decision.allowed is False
    assert decision.application_auth_passed is False


def test_explicit_record_ownership_and_unforced_rls_rejection() -> None:
    engine = TenantOwnershipEngine()
    with pytest.raises(ValueError, match="Explicit valid owner_org_id required"):
        engine.register_owned_record(
            table_name="donations",
            owner_org_id="",
            resource_type="donation",
            label="Orphan Record",
            created_by="user_maya",
        )

    engine.register_table_policy(
        table_name="unprotected_table",
        tenant_column="organization_id",
        rls_enabled=True,
        rls_forced=False,
    )
    with pytest.raises(ValueError, match="non-compliant"):
        engine.register_owned_record(
            table_name="unprotected_table",
            owner_org_id="org_harborlight_metro",
            resource_type="donation",
            label="Blocked Record",
            created_by="user_maya",
        )


def test_explicit_scoped_cross_tenant_grant_allows_only_granted_action() -> None:
    engine = TenantOwnershipEngine()
    engine.grant_cross_tenant_access(
        source_org_id="org_harborlight_metro",
        target_org_id="org_cascade_relief",
        record_id="rec_don_101",
        allowed_actions=["read"],
        granted_by="user_maya",
    )
    read_decision = engine.evaluate_access(
        actor_user_id="user_sofia",
        session_org_id="org_cascade_relief",
        record_id="rec_don_101",
        action="read",
    )
    assert read_decision.allowed is True
    assert read_decision.is_cross_tenant is True

    write_decision = engine.evaluate_access(
        actor_user_id="user_sofia",
        session_org_id="org_cascade_relief",
        record_id="rec_don_101",
        action="write",
    )
    assert write_decision.allowed is False


def test_isolation_test_suite_passes_100_percent() -> None:
    engine = TenantOwnershipEngine()
    report = engine.run_isolation_test_suite()
    assert report["all_passed"] is True
    assert report["failed_cases"] == 0
    assert report["passed_cases"] == report["total_cases"]


def test_live_control_plane_routes() -> None:
    client = TestClient(app)

    summary_res = client.get("/api/v1/tenant-ownership/summary")
    assert summary_res.status_code == 200
    summary = summary_res.json()
    assert summary["pr"] == "PR 1.13"
    assert summary["rls_compliance_pct"] == 100.0
    assert summary["runtime_role"]["is_restricted"] is True

    eval_allowed = client.post(
        "/api/v1/tenant-ownership/evaluate",
        json={
            "actor_user_id": "user_maya",
            "session_org_id": "org_harborlight_metro",
            "record_id": "rec_don_101",
            "action": "read",
        },
    )
    assert eval_allowed.status_code == 200
    assert eval_allowed.json()["allowed"] is True

    eval_denied = client.post(
        "/api/v1/tenant-ownership/evaluate",
        json={
            "actor_user_id": "user_sofia",
            "session_org_id": "org_cascade_relief",
            "record_id": "rec_don_101",
            "action": "write",
        },
    )
    assert eval_denied.status_code == 200
    assert eval_denied.json()["allowed"] is False

    suite_res = client.post("/api/v1/tenant-ownership/isolation-suite")
    assert suite_res.status_code == 200
    assert suite_res.json()["all_passed"] is True
