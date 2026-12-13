"""Pilot management for real-world deployments (PR 15.5).

Tracks pilot scope, participants/roles, consent/authorization, risks, and
operational status. Real-world pilots remain disabled until required approvals
and governance checks pass.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from packages.network_orchestration.approval_queue import (
    ActionCategory,
    ActorType,
    ApprovalBypassError,
    ApprovalQueue,
    ApprovalRequest,
    ApprovalToken,
)


class PilotStatus(StrEnum):
    """Operational status of a pilot."""

    DISABLED = "disabled"
    PENDING_APPROVAL = "pending_approval"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


class ParticipantRole(StrEnum):
    """Role of a participant in a pilot."""

    LEAD = "lead"
    OPERATOR = "operator"
    OBSERVER = "observer"
    SUBJECT = "subject"
    REVIEWER = "reviewer"


class RiskSeverity(StrEnum):
    """Severity level for a pilot risk."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class GovernanceCheckStatus(StrEnum):
    """Status of a governance check."""

    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"


class PilotManagementError(Exception):
    """Base error for pilot management."""


class PilotNotFoundError(PilotManagementError):
    """Raised when a pilot ID cannot be found."""


class PilotActivationBlockedError(PilotManagementError):
    """Raised when a real-world pilot cannot be activated due to missing approvals or governance."""


@dataclass(frozen=True)
class PilotScope:
    """Defines the boundaries and environment of a pilot."""

    objective: str
    target_environment: str
    in_scope_systems: list[str] = field(default_factory=list)
    out_of_scope_systems: list[str] = field(default_factory=list)
    max_duration_days: int = 30
    is_real_world: bool = True


@dataclass
class PilotParticipant:
    """Participant in a pilot with role, consent, and authorization tracking."""

    participant_id: str
    name: str
    role: ParticipantRole
    consent_granted: bool = False
    consent_timestamp: datetime | None = None
    authorization_ref: str | None = None


@dataclass
class PilotRisk:
    """Identified risk for a pilot and its mitigation/acceptance state."""

    risk_id: str
    description: str
    severity: RiskSeverity
    mitigation: str
    accepted: bool = False


@dataclass
class GovernanceCheck:
    """Governance or compliance check required before pilot activation."""

    check_id: str
    name: str
    status: GovernanceCheckStatus = GovernanceCheckStatus.PENDING
    evidence: str = ""
    checked_at: datetime | None = None


@dataclass
class PilotRecord:
    """Full state of a managed pilot."""

    pilot_id: str
    name: str
    scope: PilotScope
    status: PilotStatus = PilotStatus.DISABLED
    participants: dict[str, PilotParticipant] = field(default_factory=dict)
    risks: dict[str, PilotRisk] = field(default_factory=dict)
    governance_checks: dict[str, GovernanceCheck] = field(default_factory=dict)
    approval_request_id: str | None = None
    approval_token: ApprovalToken | None = None
    disable_reason: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    activated_at: datetime | None = None


class PilotManager:
    """Manages pilot lifecycle, consent, risks, governance checks, and approvals."""

    def __init__(self, approval_queue: ApprovalQueue | None = None) -> None:
        self._approval_queue = approval_queue or ApprovalQueue()
        self._pilots: dict[str, PilotRecord] = {}

    def create_pilot(self, name: str, scope: PilotScope) -> PilotRecord:
        """Create a new pilot. Real-world pilots always start disabled."""
        pilot_id = f"pilot-{uuid4().hex[:12]}"
        record = PilotRecord(
            pilot_id=pilot_id,
            name=name,
            scope=scope,
            status=PilotStatus.DISABLED,
        )
        self._pilots[pilot_id] = record
        return record

    def get_pilot(self, pilot_id: str) -> PilotRecord:
        """Return a pilot record or raise PilotNotFoundError."""
        if pilot_id not in self._pilots:
            raise PilotNotFoundError(f"Pilot {pilot_id!r} not found")
        return self._pilots[pilot_id]

    def list_pilots(self, status: PilotStatus | None = None) -> list[PilotRecord]:
        """List all pilots, optionally filtered by status."""
        pilots = list(self._pilots.values())
        if status is not None:
            pilots = [p for p in pilots if p.status == status]
        return pilots

    def add_participant(
        self,
        pilot_id: str,
        participant_id: str,
        name: str,
        role: ParticipantRole,
        consent_granted: bool = False,
        authorization_ref: str | None = None,
    ) -> PilotParticipant:
        """Register a participant and their role in the pilot."""
        pilot = self.get_pilot(pilot_id)
        now = datetime.now(UTC)
        participant = PilotParticipant(
            participant_id=participant_id,
            name=name,
            role=role,
            consent_granted=consent_granted,
            consent_timestamp=now if consent_granted else None,
            authorization_ref=authorization_ref,
        )
        pilot.participants[participant_id] = participant
        pilot.updated_at = now
        return participant

    def grant_consent(
        self,
        pilot_id: str,
        participant_id: str,
        authorization_ref: str,
    ) -> PilotParticipant:
        """Record explicit consent and authorization reference for a participant."""
        pilot = self.get_pilot(pilot_id)
        if participant_id not in pilot.participants:
            raise PilotManagementError(
                f"Participant {participant_id!r} not found in pilot {pilot_id!r}"
            )
        now = datetime.now(UTC)
        participant = pilot.participants[participant_id]
        participant.consent_granted = True
        participant.consent_timestamp = now
        participant.authorization_ref = authorization_ref
        pilot.updated_at = now
        return participant

    def add_risk(
        self,
        pilot_id: str,
        description: str,
        severity: RiskSeverity,
        mitigation: str,
        accepted: bool = False,
    ) -> PilotRisk:
        """Register a risk for the pilot."""
        pilot = self.get_pilot(pilot_id)
        risk_id = f"risk-{uuid4().hex[:8]}"
        risk = PilotRisk(
            risk_id=risk_id,
            description=description,
            severity=severity,
            mitigation=mitigation,
            accepted=accepted,
        )
        pilot.risks[risk_id] = risk
        pilot.updated_at = datetime.now(UTC)
        return risk

    def accept_risk(self, pilot_id: str, risk_id: str) -> PilotRisk:
        """Mark a pilot risk as accepted."""
        pilot = self.get_pilot(pilot_id)
        if risk_id not in pilot.risks:
            raise PilotManagementError(f"Risk {risk_id!r} not found in pilot {pilot_id!r}")
        risk = pilot.risks[risk_id]
        risk.accepted = True
        pilot.updated_at = datetime.now(UTC)
        return risk

    def register_governance_check(self, pilot_id: str, name: str) -> GovernanceCheck:
        """Register a required governance check for the pilot."""
        pilot = self.get_pilot(pilot_id)
        check_id = f"gov-{uuid4().hex[:8]}"
        check = GovernanceCheck(check_id=check_id, name=name)
        pilot.governance_checks[check_id] = check
        pilot.updated_at = datetime.now(UTC)
        return check

    def record_governance_check(
        self,
        pilot_id: str,
        check_id: str,
        status: GovernanceCheckStatus,
        evidence: str = "",
    ) -> GovernanceCheck:
        """Record the outcome of a governance check."""
        pilot = self.get_pilot(pilot_id)
        if check_id not in pilot.governance_checks:
            raise PilotManagementError(
                f"Governance check {check_id!r} not found in pilot {pilot_id!r}"
            )
        now = datetime.now(UTC)
        check = pilot.governance_checks[check_id]
        check.status = status
        check.evidence = evidence
        check.checked_at = now
        pilot.updated_at = now
        return check

    def request_approval(self, pilot_id: str, requested_by: str) -> ApprovalRequest:
        """Submit an approval request to the centralized ApprovalQueue."""
        pilot = self.get_pilot(pilot_id)
        req = self._approval_queue.submit_request(
            investigation_id=pilot.pilot_id,
            category=ActionCategory.DEPLOYMENT,
            action_name=f"activate_pilot:{pilot.pilot_id}",
            action_payload={
                "pilot_id": pilot.pilot_id,
                "name": pilot.name,
                "target_environment": pilot.scope.target_environment,
                "is_real_world": pilot.scope.is_real_world,
            },
            requester_id=requested_by,
            justification=f"Activate pilot {pilot.name}",
        )
        pilot.approval_request_id = req.request_id
        pilot.status = PilotStatus.PENDING_APPROVAL
        pilot.updated_at = datetime.now(UTC)
        return req

    def attach_approval_token(self, pilot_id: str, token: ApprovalToken) -> None:
        """Attach an issued ApprovalToken to the pilot."""
        pilot = self.get_pilot(pilot_id)
        pilot.approval_token = token
        pilot.updated_at = datetime.now(UTC)

    def _validate_real_world_readiness(self, pilot: PilotRecord) -> None:
        """Enforce that real-world pilots cannot activate without consent, governance, and approval."""
        if not pilot.participants:
            raise PilotActivationBlockedError("At least one participant is required")

        for participant in pilot.participants.values():
            if not participant.consent_granted or not participant.authorization_ref:
                raise PilotActivationBlockedError(
                    f"Participant {participant.participant_id!r} lacks consent or authorization"
                )

        if not pilot.governance_checks:
            raise PilotActivationBlockedError("At least one governance check is required")

        for check in pilot.governance_checks.values():
            if check.status != GovernanceCheckStatus.PASSED:
                raise PilotActivationBlockedError(
                    f"Governance check {check.name!r} has not passed (status={check.status})"
                )

        for risk in pilot.risks.values():
            if risk.severity in {RiskSeverity.HIGH, RiskSeverity.CRITICAL} and not risk.accepted:
                raise PilotActivationBlockedError(
                    f"Unaccepted {risk.severity} risk: {risk.description}"
                )

        if pilot.approval_token is None:
            raise PilotActivationBlockedError("Human approval token is required")

        try:
            self._approval_queue.verify_and_consume(
                token=pilot.approval_token,
                category=ActionCategory.DEPLOYMENT,
                action_name=f"activate_pilot:{pilot.pilot_id}",
                action_payload={
                    "pilot_id": pilot.pilot_id,
                    "name": pilot.name,
                    "target_environment": pilot.scope.target_environment,
                    "is_real_world": pilot.scope.is_real_world,
                },
            )
        except ApprovalBypassError as exc:
            raise PilotActivationBlockedError(f"Approval verification failed: {exc}") from exc

    def activate_pilot(self, pilot_id: str) -> PilotRecord:
        """Activate a pilot if all required approvals and governance checks pass."""
        pilot = self.get_pilot(pilot_id)
        if pilot.scope.is_real_world:
            self._validate_real_world_readiness(pilot)

        now = datetime.now(UTC)
        pilot.status = PilotStatus.ACTIVE
        pilot.activated_at = now
        pilot.updated_at = now
        return pilot

    def pause_pilot(self, pilot_id: str) -> PilotRecord:
        """Pause an active pilot."""
        pilot = self.get_pilot(pilot_id)
        pilot.status = PilotStatus.PAUSED
        pilot.updated_at = datetime.now(UTC)
        return pilot

    def complete_pilot(self, pilot_id: str) -> PilotRecord:
        """Mark a pilot as completed."""
        pilot = self.get_pilot(pilot_id)
        pilot.status = PilotStatus.COMPLETED
        pilot.updated_at = datetime.now(UTC)
        return pilot

    def disable_pilot(self, pilot_id: str, reason: str = "") -> PilotRecord:
        """Disable a pilot."""
        pilot = self.get_pilot(pilot_id)
        pilot.status = PilotStatus.DISABLED
        pilot.disable_reason = reason
        pilot.updated_at = datetime.now(UTC)
        return pilot
