"""Bounded repair and iteration loop for ENVIOR prototypes (PR 9.7)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4


class RepairError(Exception):
    """Raised when a repair loop operation violates bounds or approval rules."""


class RepairStatus(str, Enum):
    """Lifecycle status of a repair session or iteration."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    APPROVAL_REQUIRED = "approval_required"
    EXHAUSTED = "exhausted"


class ApprovalAction(str, Enum):
    """High-risk actions that require explicit human approval."""

    BROAD_PERMISSIONS = "broad_permissions"
    PRODUCTION_DEPLOYMENT = "production_deployment"


@dataclass
class RepairApproval:
    """Approval record for a high-risk repair action."""

    action: ApprovalAction
    reason: str
    approved: bool = False
    approved_by: str | None = None
    requested_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    decided_at: datetime | None = None


@dataclass(frozen=True)
class RepairIteration:
    """Immutable record of a single repair attempt with diff and test evidence."""

    iteration_number: int
    attempt_id: str
    diff_summary: str
    changed_files: tuple[str, ...]
    test_evidence: dict[str, Any]
    status: RepairStatus
    failure_reason: str | None = None
    reproducible_seed: str | None = None
    workspace_snapshot_ref: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class RepairSession:
    """Bounded repair session tracking all iterations and approvals."""

    session_id: str
    request_id: str
    workspace_id: str
    max_attempts: int
    iterations: list[RepairIteration] = field(default_factory=list)
    status: RepairStatus = RepairStatus.PENDING
    approvals: dict[ApprovalAction, RepairApproval] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class RepairLoopManager:
    """Manages bounded repair iterations with diff/test evidence and approval gates."""

    def __init__(self) -> None:
        self._sessions: dict[str, RepairSession] = {}

    def start_session(
        self,
        request_id: str,
        workspace_id: str,
        max_attempts: int = 3,
    ) -> RepairSession:
        """Start a new bounded repair session."""
        if max_attempts < 1:
            raise RepairError("max_attempts must be at least 1.")
        session = RepairSession(
            session_id=f"rep_{uuid4().hex[:12]}",
            request_id=request_id,
            workspace_id=workspace_id,
            max_attempts=max_attempts,
        )
        self._sessions[session.session_id] = session
        return session

    def get_session(self, session_id: str) -> RepairSession:
        """Retrieve an existing repair session."""
        session = self._sessions.get(session_id)
        if session is None:
            raise RepairError(f"Unknown repair session: {session_id}")
        return session

    def request_approval(
        self,
        session_id: str,
        action: ApprovalAction,
        reason: str,
    ) -> RepairApproval:
        """Register an approval requirement for a high-risk action."""
        session = self.get_session(session_id)
        approval = RepairApproval(action=action, reason=reason, approved=False)
        session.approvals[action] = approval
        session.status = RepairStatus.APPROVAL_REQUIRED
        session.updated_at = datetime.now(timezone.utc)
        return approval

    def grant_approval(
        self,
        session_id: str,
        action: ApprovalAction,
        approved_by: str,
    ) -> RepairApproval:
        """Grant approval for a previously requested or new high-risk action."""
        session = self.get_session(session_id)
        approval = session.approvals.get(action)
        if approval is None:
            approval = RepairApproval(action=action, reason="Explicitly granted")
            session.approvals[action] = approval
        approval.approved = True
        approval.approved_by = approved_by
        approval.decided_at = datetime.now(timezone.utc)
        if session.status == RepairStatus.APPROVAL_REQUIRED:
            session.status = RepairStatus.IN_PROGRESS
        session.updated_at = datetime.now(timezone.utc)
        return approval

    def _check_approval(self, session: RepairSession, action: ApprovalAction) -> None:
        approval = session.approvals.get(action)
        if approval is None or not approval.approved:
            session.status = RepairStatus.APPROVAL_REQUIRED
            session.updated_at = datetime.now(timezone.utc)
            raise RepairError(f"Approval required for {action.value} before proceeding.")

    def record_iteration(
        self,
        session_id: str,
        diff_summary: str,
        changed_files: list[str],
        test_evidence: dict[str, Any],
        passed: bool,
        failure_reason: str | None = None,
        reproducible_seed: str | None = None,
        workspace_snapshot_ref: str | None = None,
        requires_broad_permissions: bool = False,
        requires_production_deployment: bool = False,
    ) -> RepairIteration:
        """Record a bounded repair iteration with diff and test evidence."""
        session = self.get_session(session_id)

        if session.status == RepairStatus.SUCCEEDED:
            raise RepairError(f"Repair session {session_id} has already succeeded.")

        if len(session.iterations) >= session.max_attempts:
            session.status = RepairStatus.EXHAUSTED
            session.updated_at = datetime.now(timezone.utc)
            raise RepairError(
                f"Repair session {session_id} exhausted max_attempts ({session.max_attempts})."
            )

        if requires_broad_permissions:
            self._check_approval(session, ApprovalAction.BROAD_PERMISSIONS)
        if requires_production_deployment:
            self._check_approval(session, ApprovalAction.PRODUCTION_DEPLOYMENT)

        if not diff_summary.strip():
            raise RepairError("diff_summary is required for reproducibility.")
        if not test_evidence:
            raise RepairError("test_evidence is required for every repair iteration.")

        iteration_number = len(session.iterations) + 1
        iter_status = RepairStatus.SUCCEEDED if passed else RepairStatus.FAILED
        iteration = RepairIteration(
            iteration_number=iteration_number,
            attempt_id=f"att_{uuid4().hex[:10]}",
            diff_summary=diff_summary,
            changed_files=tuple(changed_files),
            test_evidence=dict(test_evidence),
            status=iter_status,
            failure_reason=None if passed else (failure_reason or "Tests failed"),
            reproducible_seed=reproducible_seed,
            workspace_snapshot_ref=workspace_snapshot_ref,
        )
        session.iterations.append(iteration)

        if passed:
            session.status = RepairStatus.SUCCEEDED
        elif len(session.iterations) >= session.max_attempts:
            session.status = RepairStatus.EXHAUSTED
        else:
            session.status = RepairStatus.IN_PROGRESS

        session.updated_at = datetime.now(timezone.utc)
        return iteration

    def list_failures(self, session_id: str) -> list[RepairIteration]:
        """Return all failed iterations in chronological order."""
        session = self.get_session(session_id)
        return [it for it in session.iterations if it.status == RepairStatus.FAILED]

    @staticmethod
    def is_reproducible(iteration: RepairIteration) -> bool:
        """Verify an iteration has diff, test evidence, and a seed or snapshot reference."""
        has_ref = bool(iteration.reproducible_seed or iteration.workspace_snapshot_ref)
        return bool(iteration.diff_summary.strip() and iteration.test_evidence and has_ref)
