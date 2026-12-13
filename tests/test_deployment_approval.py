"""Unit tests for PR 15.3 — Deployment approval and audit records."""

from __future__ import annotations

import pytest

from packages.network_orchestration.approval_queue import (
    ActorType,
    ApprovalBypassError,
    ApprovalPolicyError,
)
from packages.network_orchestration.deployment_approval import (
    DeploymentEnvironment,
    DeploymentGate,
    SideEffectType,
)


def test_production_deployment_blocked_without_approval() -> None:
    gate = DeploymentGate()
    executed = False

    def _deploy() -> str:
        nonlocal executed
        executed = True
        return "deployed"

    with pytest.raises(ApprovalBypassError):
        gate.execute_deployment(
            deployment_id="dep-001",
            environment=DeploymentEnvironment.PRODUCTION,
            side_effect_type=SideEffectType.DEPLOYMENT,
            target="api-service",
            actor_id="agent-1",
            actor_type=ActorType.AGENT,
            executor=_deploy,
        )

    assert executed is False
    records = gate.get_audit_records("dep-001")
    assert len(records) == 1
    assert records[0].status == "blocked"
    assert records[0].approval_token_id is None


def test_production_deployment_succeeds_with_human_approval_and_audit() -> None:
    gate = DeploymentGate()
    req = gate.request_deployment_approval(
        deployment_id="dep-002",
        environment=DeploymentEnvironment.PRODUCTION,
        side_effect_type=SideEffectType.DEPLOYMENT,
        target="api-service",
        requested_by="agent-1",
        actor_type=ActorType.AGENT,
        payload={"version": "1.2.3"},
    )
    _, token = gate.approval_queue.approve(
        req.request_id,
        reviewer_id="human-ops-1",
        reviewer_type=ActorType.HUMAN,
        rationale="Approved for release",
    )

    result, audit = gate.execute_deployment(
        deployment_id="dep-002",
        environment=DeploymentEnvironment.PRODUCTION,
        side_effect_type=SideEffectType.DEPLOYMENT,
        target="api-service",
        actor_id="agent-1",
        actor_type=ActorType.AGENT,
        executor=lambda: "ok-v1.2.3",
        token=token,
        payload={"version": "1.2.3"},
    )

    assert result == "ok-v1.2.3"
    assert audit.status == "executed"
    assert audit.approval_request_id == req.request_id
    assert audit.approval_token_id == token.token_id
    assert audit.details["approved_by"] == "human-ops-1"


@pytest.mark.parametrize(
    "side_effect",
    [
        SideEffectType.EXTERNAL_WEBHOOK,
        SideEffectType.EXTERNAL_EMAIL,
        SideEffectType.EXTERNAL_BILLING,
        SideEffectType.FEATURE_FLAG_PROD,
        SideEffectType.DATABASE_MIGRATION,
    ],
)
def test_external_side_effects_require_approval_even_in_staging(
    side_effect: SideEffectType,
) -> None:
    gate = DeploymentGate()

    assert gate.requires_approval(DeploymentEnvironment.STAGING, side_effect) is True

    with pytest.raises(ApprovalBypassError):
        gate.execute_deployment(
            deployment_id=f"dep-{side_effect.value}",
            environment=DeploymentEnvironment.STAGING,
            side_effect_type=side_effect,
            target="external-target",
            actor_id="agent-1",
            actor_type=ActorType.AGENT,
            executor=lambda: "should-not-run",
        )

    records = gate.get_audit_records(f"dep-{side_effect.value}")
    assert len(records) == 1
    assert records[0].status == "blocked"


def test_development_deployment_without_external_side_effect_runs_and_audits() -> None:
    gate = DeploymentGate()

    assert (
        gate.requires_approval(
            DeploymentEnvironment.DEVELOPMENT, SideEffectType.DEPLOYMENT
        )
        is False
    )

    result, audit = gate.execute_deployment(
        deployment_id="dep-dev-1",
        environment=DeploymentEnvironment.DEVELOPMENT,
        side_effect_type=SideEffectType.DEPLOYMENT,
        target="local-sandbox",
        actor_id="agent-1",
        actor_type=ActorType.AGENT,
        executor=lambda: "dev-ok",
    )

    assert result == "dev-ok"
    assert audit.status == "executed"
    assert audit.approval_request_id is None
    assert audit.approval_token_id is None


def test_tampered_target_with_valid_token_is_blocked_and_audited() -> None:
    gate = DeploymentGate()
    req = gate.request_deployment_approval(
        deployment_id="dep-003",
        environment=DeploymentEnvironment.PRODUCTION,
        side_effect_type=SideEffectType.DEPLOYMENT,
        target="staging-db",
        requested_by="agent-1",
    )
    _, token = gate.approval_queue.approve(
        req.request_id,
        reviewer_id="human-ops-1",
        reviewer_type=ActorType.HUMAN,
        rationale="Approved for release",
    )

    with pytest.raises(ApprovalBypassError):
        gate.execute_deployment(
            deployment_id="dep-003",
            environment=DeploymentEnvironment.PRODUCTION,
            side_effect_type=SideEffectType.DEPLOYMENT,
            target="prod-db",
            actor_id="agent-1",
            actor_type=ActorType.AGENT,
            executor=lambda: "tampered",
            token=token,
        )

    records = gate.get_audit_records("dep-003")
    assert len(records) == 1
    assert records[0].status == "blocked"


def test_agent_cannot_self_approve_deployment() -> None:
    gate = DeploymentGate()
    req = gate.request_deployment_approval(
        deployment_id="dep-004",
        environment=DeploymentEnvironment.PRODUCTION,
        side_effect_type=SideEffectType.EXTERNAL_BILLING,
        target="stripe-charge",
        requested_by="agent-1",
    )

    with pytest.raises(ApprovalBypassError):
        gate.approval_queue.approve(
            req.request_id,
            reviewer_id="agent-1",
            reviewer_type=ActorType.AGENT,
            rationale="Self-approval attempt",
        )
