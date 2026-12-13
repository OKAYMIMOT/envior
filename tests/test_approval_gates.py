"""Tests for human approval gates (PR 21.5)."""

from datetime import timedelta
import pytest

from workers.security.approval_gates import (
    ApprovalBypassError,
    ApprovalDeniedError,
    ApprovalExpiredError,
    ApprovalGateEnforcer,
    ApprovalRequiredError,
    ApprovalStatus,
    GateCategory,
)


@pytest.mark.parametrize(
    "category,action,resource",
    [
        (GateCategory.PRODUCTION, "deploy_release", "env:prod"),
        (GateCategory.EXTERNAL_SIDE_EFFECT, "send_email", "customer:all"),
        (GateCategory.SPENDING, "charge_card", "billing:stripe"),
        (GateCategory.SENSITIVE_DATA, "export_pii", "db:users"),
        (GateCategory.HIGH_IMPACT, "drop_table", "db:orders"),
    ],
)
def test_all_gate_categories_require_and_honor_approval(category, action, resource):
    enforcer = ApprovalGateEnforcer()

    with pytest.raises(ApprovalRequiredError):
        enforcer.enforce(category, action, "agent-1", resource)

    req = enforcer.request_approval(
        category=category,
        action=action,
        actor_id="agent-1",
        resource=resource,
        reason="needed for release",
    )
    assert req.status == ApprovalStatus.PENDING

    with pytest.raises(ApprovalRequiredError):
        enforcer.enforce(category, action, "agent-1", resource, approval_id=req.request_id)

    enforcer.approve(req.request_id, approver_id="human-admin", approver_role="admin")
    approved = enforcer.enforce(
        category, action, "agent-1", resource, approval_id=req.request_id
    )
    assert approved.status == ApprovalStatus.APPROVED
    assert approved.decided_by == "human-admin"


def test_self_approval_bypass_blocked():
    enforcer = ApprovalGateEnforcer()
    req = enforcer.request_approval(
        GateCategory.PRODUCTION, "deploy", "user-1", "env:prod"
    )
    with pytest.raises(ApprovalBypassError, match="Self-approval"):
        enforcer.approve(req.request_id, approver_id="user-1", approver_role="admin")


def test_non_human_role_approval_bypass_blocked():
    enforcer = ApprovalGateEnforcer()
    req = enforcer.request_approval(
        GateCategory.SPENDING, "purchase", "agent-1", "cloud:aws", amount_usd=500.0
    )
    with pytest.raises(ApprovalBypassError, match="not authorized"):
        enforcer.approve(req.request_id, approver_id="agent-2", approver_role="agent")


def test_scope_mismatch_bypass_blocked():
    enforcer = ApprovalGateEnforcer()
    req = enforcer.request_approval(
        GateCategory.SENSITIVE_DATA, "read_pii", "agent-1", "db:staging"
    )
    enforcer.approve(req.request_id, approver_id="human-1", approver_role="reviewer")

    with pytest.raises(ApprovalBypassError, match="scope mismatch"):
        enforcer.enforce(
            GateCategory.SENSITIVE_DATA,
            "read_pii",
            "agent-1",
            "db:prod",
            approval_id=req.request_id,
        )


def test_denied_approval_rejected():
    enforcer = ApprovalGateEnforcer()
    req = enforcer.request_approval(
        GateCategory.HIGH_IMPACT, "delete_cluster", "agent-1", "k8s:prod"
    )
    enforcer.deny(req.request_id, approver_id="human-1", approver_role="owner", note="no")

    with pytest.raises(ApprovalDeniedError):
        enforcer.enforce(
            GateCategory.HIGH_IMPACT,
            "delete_cluster",
            "agent-1",
            "k8s:prod",
            approval_id=req.request_id,
        )


def test_expired_approval_rejected():
    enforcer = ApprovalGateEnforcer()
    req = enforcer.request_approval(
        GateCategory.EXTERNAL_SIDE_EFFECT, "publish_post", "agent-1", "social:x"
    )
    enforcer.approve(req.request_id, approver_id="human-1", approver_role="reviewer")
    req.expires_at = req.created_at - timedelta(seconds=1)

    with pytest.raises(ApprovalExpiredError):
        enforcer.enforce(
            GateCategory.EXTERNAL_SIDE_EFFECT,
            "publish_post",
            "agent-1",
            "social:x",
            approval_id=req.request_id,
        )
