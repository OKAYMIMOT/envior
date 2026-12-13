"""Unit tests for PR 15.5 — Pilot management."""

from __future__ import annotations

import pytest

from packages.network_orchestration.approval_queue import ActorType, ApprovalQueue
from packages.network_orchestration.pilot_management import (
    GovernanceCheckStatus,
    ParticipantRole,
    PilotActivationBlockedError,
    PilotManager,
    PilotNotFoundError,
    PilotScope,
    PilotStatus,
    RiskSeverity,
)


def _make_scope(is_real_world: bool = True) -> PilotScope:
    return PilotScope(
        objective="Validate clinical triage workflow",
        target_environment="production" if is_real_world else "sandbox",
        in_scope_systems=["instructor-api-subsystem"],
        out_of_scope_systems=["billing"],
        max_duration_days=14,
        is_real_world=is_real_world,
    )


def test_real_world_pilot_starts_disabled() -> None:
    manager = PilotManager()
    pilot = manager.create_pilot("Triage Pilot", _make_scope(is_real_world=True))
    assert pilot.status == PilotStatus.DISABLED
    assert pilot.activated_at is None


def test_activation_blocked_without_participants() -> None:
    manager = PilotManager()
    pilot = manager.create_pilot("Triage Pilot", _make_scope(is_real_world=True))
    with pytest.raises(PilotActivationBlockedError, match="participant"):
        manager.activate_pilot(pilot.pilot_id)
    assert manager.get_pilot(pilot.pilot_id).status == PilotStatus.DISABLED


def test_activation_blocked_without_consent_or_authorization() -> None:
    manager = PilotManager()
    pilot = manager.create_pilot("Triage Pilot", _make_scope(is_real_world=True))
    manager.add_participant(
        pilot.pilot_id,
        participant_id="u-1",
        name="Dr. Ada",
        role=ParticipantRole.LEAD,
        consent_granted=False,
    )
    with pytest.raises(PilotActivationBlockedError, match="consent or authorization"):
        manager.activate_pilot(pilot.pilot_id)


def test_activation_blocked_when_governance_check_not_passed() -> None:
    manager = PilotManager()
    pilot = manager.create_pilot("Triage Pilot", _make_scope(is_real_world=True))
    manager.add_participant(
        pilot.pilot_id,
        participant_id="u-1",
        name="Dr. Ada",
        role=ParticipantRole.LEAD,
        consent_granted=True,
        authorization_ref="AUTH-001",
    )
    check = manager.register_governance_check(pilot.pilot_id, "IRB Review")
    manager.record_governance_check(
        pilot.pilot_id, check.check_id, GovernanceCheckStatus.FAILED, "Missing signature"
    )
    with pytest.raises(PilotActivationBlockedError, match="Governance check"):
        manager.activate_pilot(pilot.pilot_id)


def test_activation_blocked_with_unaccepted_high_risk() -> None:
    manager = PilotManager()
    pilot = manager.create_pilot("Triage Pilot", _make_scope(is_real_world=True))
    manager.add_participant(
        pilot.pilot_id,
        participant_id="u-1",
        name="Dr. Ada",
        role=ParticipantRole.LEAD,
        consent_granted=True,
        authorization_ref="AUTH-001",
    )
    check = manager.register_governance_check(pilot.pilot_id, "Security Review")
    manager.record_governance_check(
        pilot.pilot_id, check.check_id, GovernanceCheckStatus.PASSED, "OK"
    )
    manager.add_risk(
        pilot.pilot_id,
        description="Data exfiltration risk",
        severity=RiskSeverity.HIGH,
        mitigation="Network isolation",
        accepted=False,
    )
    with pytest.raises(PilotActivationBlockedError, match="Unaccepted high risk"):
        manager.activate_pilot(pilot.pilot_id)


def test_activation_blocked_without_approval_token() -> None:
    manager = PilotManager()
    pilot = manager.create_pilot("Triage Pilot", _make_scope(is_real_world=True))
    manager.add_participant(
        pilot.pilot_id,
        participant_id="u-1",
        name="Dr. Ada",
        role=ParticipantRole.LEAD,
        consent_granted=True,
        authorization_ref="AUTH-001",
    )
    check = manager.register_governance_check(pilot.pilot_id, "Security Review")
    manager.record_governance_check(
        pilot.pilot_id, check.check_id, GovernanceCheckStatus.PASSED, "OK"
    )
    with pytest.raises(PilotActivationBlockedError, match="Human approval token"):
        manager.activate_pilot(pilot.pilot_id)


def test_real_world_pilot_activates_when_all_checks_and_approval_pass() -> None:
    queue = ApprovalQueue()
    manager = PilotManager(approval_queue=queue)
    pilot = manager.create_pilot("Triage Pilot", _make_scope(is_real_world=True))

    manager.add_participant(
        pilot.pilot_id,
        participant_id="u-1",
        name="Dr. Ada",
        role=ParticipantRole.LEAD,
    )
    manager.grant_consent(pilot.pilot_id, "u-1", authorization_ref="IRB-2026-01")

    risk = manager.add_risk(
        pilot.pilot_id,
        description="Latency spike",
        severity=RiskSeverity.CRITICAL,
        mitigation="Fallback to manual triage",
    )
    manager.accept_risk(pilot.pilot_id, risk.risk_id)

    check = manager.register_governance_check(pilot.pilot_id, "Privacy & Consent Audit")
    manager.record_governance_check(
        pilot.pilot_id, check.check_id, GovernanceCheckStatus.PASSED, "Verified"
    )

    req = manager.request_approval(pilot.pilot_id, requested_by="operator-1")
    assert pilot.status == PilotStatus.PENDING_APPROVAL

    _, token = queue.approve(
        req.request_id,
        reviewer_id="director-1",
        reviewer_type=ActorType.HUMAN,
        rationale="All checks passed",
    )
    manager.attach_approval_token(pilot.pilot_id, token)

    activated = manager.activate_pilot(pilot.pilot_id)
    assert activated.status == PilotStatus.ACTIVE
    assert activated.activated_at is not None


def test_pilot_operational_lifecycle_and_listing() -> None:
    manager = PilotManager()
    p1 = manager.create_pilot("Sandbox Pilot", _make_scope(is_real_world=False))
    p2 = manager.create_pilot("Prod Pilot", _make_scope(is_real_world=True))

    manager.activate_pilot(p1.pilot_id)
    assert p1.status == PilotStatus.ACTIVE
    assert len(manager.list_pilots(status=PilotStatus.ACTIVE)) == 1
    assert len(manager.list_pilots(status=PilotStatus.DISABLED)) == 1

    manager.pause_pilot(p1.pilot_id)
    assert p1.status == PilotStatus.PAUSED

    manager.complete_pilot(p1.pilot_id)
    assert p1.status == PilotStatus.COMPLETED

    manager.disable_pilot(p2.pilot_id, reason="Scope changed")
    assert p2.status == PilotStatus.DISABLED
    assert p2.disable_reason == "Scope changed"


def test_get_unknown_pilot_raises() -> None:
    manager = PilotManager()
    with pytest.raises(PilotNotFoundError):
        manager.get_pilot("pilot-does-not-exist")
