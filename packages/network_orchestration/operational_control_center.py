"""Operational Control Center for ENVIOR Network Orchestration (PR 17.8).

Exposes pause, resume, cancel, approve, reject, and emergency stop controls
over real orchestrated runs and approval requests, with role-based permission
checks and persistent audit logging.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from pydantic import BaseModel, Field

from packages.network_orchestration.approval_queue import (
    ActorType,
    ApprovalQueue,
    ApprovalRequest,
)
from packages.network_orchestration.master_orchestrator import (
    MasterOrchestrator,
    OrchestratedRun,
    OrchestratorState,
    TERMINAL_STATES,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ControlAction(str, Enum):
    """Supported operational control actions."""

    PAUSE = "pause"
    RESUME = "resume"
    CANCEL = "cancel"
    APPROVE = "approve"
    REJECT = "reject"
    EMERGENCY_STOP = "emergency_stop"


class ControlRole(str, Enum):
    """Roles governing operational control permissions."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    APPROVER = "approver"
    ADMIN = "admin"


ROLE_PERMISSIONS: Dict[ControlRole, Set[ControlAction]] = {
    ControlRole.VIEWER: set(),
    ControlRole.OPERATOR: {
        ControlAction.PAUSE,
        ControlAction.RESUME,
        ControlAction.CANCEL,
    },
    ControlRole.APPROVER: {
        ControlAction.APPROVE,
        ControlAction.REJECT,
    },
    ControlRole.ADMIN: {
        ControlAction.PAUSE,
        ControlAction.RESUME,
        ControlAction.CANCEL,
        ControlAction.APPROVE,
        ControlAction.REJECT,
        ControlAction.EMERGENCY_STOP,
    },
}


class PermissionDeniedError(PermissionError):
    """Raised when an actor lacks permission for a control action."""


class ControlAuditEntry(BaseModel):
    """Immutable audit record for an operational control attempt."""

    audit_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = Field(default_factory=_utc_now)
    action: ControlAction
    actor: str
    role: ControlRole
    target_id: str
    outcome: str  # "allowed" or "denied"
    reason: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class OperationalControlCenter:
    """Centralized, permission-checked, audited control plane for real jobs."""

    def __init__(
        self,
        orchestrator: MasterOrchestrator,
        approval_queue: Optional[ApprovalQueue] = None,
        actor_roles: Optional[Dict[str, ControlRole]] = None,
        storage_path: Optional[Path] = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.approval_queue = approval_queue or ApprovalQueue()
        self.actor_roles: Dict[str, ControlRole] = dict(actor_roles or {})
        self.storage_path = storage_path
        self._audit_log: List[ControlAuditEntry] = []
        self._paused_from_state: Dict[str, OrchestratorState] = {}
        self.emergency_stopped: bool = False

        if self.storage_path and self.storage_path.exists():
            self._load()

    def set_actor_role(self, actor: str, role: ControlRole) -> None:
        """Assign or update an actor's control role."""
        self.actor_roles[actor] = role

    def get_actor_role(self, actor: str) -> ControlRole:
        """Return the actor's role, defaulting to VIEWER."""
        return self.actor_roles.get(actor, ControlRole.VIEWER)

    def _authorize(
        self,
        actor: str,
        action: ControlAction,
        target_id: str,
        reason: Optional[str] = None,
    ) -> ControlRole:
        role = self.get_actor_role(actor)
        allowed = action in ROLE_PERMISSIONS.get(role, set())
        if not allowed:
            self._record_audit(
                action=action,
                actor=actor,
                role=role,
                target_id=target_id,
                outcome="denied",
                reason=reason or f"Role '{role.value}' cannot perform '{action.value}'",
            )
            raise PermissionDeniedError(
                f"Actor '{actor}' with role '{role.value}' is not permitted to perform '{action.value}'"
            )
        return role

    def _record_audit(
        self,
        action: ControlAction,
        actor: str,
        role: ControlRole,
        target_id: str,
        outcome: str,
        reason: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ControlAuditEntry:
        entry = ControlAuditEntry(
            action=action,
            actor=actor,
            role=role,
            target_id=target_id,
            outcome=outcome,
            reason=reason,
            metadata=metadata or {},
        )
        self._audit_log.append(entry)
        self._persist()
        return entry

    def pause(
        self,
        run_id: str,
        actor: str,
        reason: Optional[str] = None,
    ) -> OrchestratedRun:
        """Pause an active orchestrated run."""
        role = self._authorize(actor, ControlAction.PAUSE, run_id, reason)
        run = self.orchestrator.get_run(run_id)
        previous_state = run.state
        updated = self.orchestrator.transition(
            run_id=run_id,
            to_state=OrchestratorState.PAUSED,
            actor=actor,
            reason=reason or "Paused via OperationalControlCenter",
        )
        self._paused_from_state[run_id] = previous_state
        self._record_audit(
            action=ControlAction.PAUSE,
            actor=actor,
            role=role,
            target_id=run_id,
            outcome="allowed",
            reason=reason,
            metadata={"previous_state": previous_state.value},
        )
        return updated

    def resume(
        self,
        run_id: str,
        actor: str,
        reason: Optional[str] = None,
    ) -> OrchestratedRun:
        """Resume a paused orchestrated run."""
        role = self._authorize(actor, ControlAction.RESUME, run_id, reason)
        target_state = self._paused_from_state.get(run_id, OrchestratorState.RUNNING)
        if target_state == OrchestratorState.PAUSED or target_state in TERMINAL_STATES:
            target_state = OrchestratorState.RUNNING
        updated = self.orchestrator.transition(
            run_id=run_id,
            to_state=target_state,
            actor=actor,
            reason=reason or "Resumed via OperationalControlCenter",
        )
        self._paused_from_state.pop(run_id, None)
        self._record_audit(
            action=ControlAction.RESUME,
            actor=actor,
            role=role,
            target_id=run_id,
            outcome="allowed",
            reason=reason,
            metadata={"resumed_to_state": target_state.value},
        )
        return updated

    def cancel(
        self,
        run_id: str,
        actor: str,
        reason: Optional[str] = None,
    ) -> OrchestratedRun:
        """Cancel an orchestrated run."""
        role = self._authorize(actor, ControlAction.CANCEL, run_id, reason)
        updated = self.orchestrator.transition(
            run_id=run_id,
            to_state=OrchestratorState.CANCELLED,
            actor=actor,
            reason=reason or "Cancelled via OperationalControlCenter",
        )
        self._paused_from_state.pop(run_id, None)
        self._record_audit(
            action=ControlAction.CANCEL,
            actor=actor,
            role=role,
            target_id=run_id,
            outcome="allowed",
            reason=reason,
        )
        return updated

    def approve(
        self,
        request_id: str,
        actor: str,
        reason: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> ApprovalRequest:
        """Approve a pending approval request and optionally advance its linked run."""
        role = self._authorize(actor, ControlAction.APPROVE, request_id, reason)
        req, _ = self.approval_queue.approve(
            request_id=request_id,
            reviewer_id=actor,
            reviewer_type=ActorType.HUMAN,
            rationale=reason or "Approved via OperationalControlCenter",
        )
        if run_id is not None:
            run = self.orchestrator.get_run(run_id)
            if run.state == OrchestratorState.WAITING_APPROVAL:
                self.orchestrator.transition(
                    run_id=run_id,
                    to_state=OrchestratorState.RUNNING,
                    actor=actor,
                    reason=reason or f"Approved request {request_id}",
                )
        self._record_audit(
            action=ControlAction.APPROVE,
            actor=actor,
            role=role,
            target_id=request_id,
            outcome="allowed",
            reason=reason,
            metadata={"run_id": run_id} if run_id else {},
        )
        return req

    def reject(
        self,
        request_id: str,
        actor: str,
        reason: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> ApprovalRequest:
        """Reject a pending approval request and optionally cancel its linked run."""
        role = self._authorize(actor, ControlAction.REJECT, request_id, reason)
        req = self.approval_queue.reject(
            request_id=request_id,
            reviewer_id=actor,
            reviewer_type=ActorType.HUMAN,
            rationale=reason or "Rejected via OperationalControlCenter",
        )
        if run_id is not None:
            run = self.orchestrator.get_run(run_id)
            if run.state == OrchestratorState.WAITING_APPROVAL:
                self.orchestrator.transition(
                    run_id=run_id,
                    to_state=OrchestratorState.CANCELLED,
                    actor=actor,
                    reason=reason or f"Rejected request {request_id}",
                )
        self._record_audit(
            action=ControlAction.REJECT,
            actor=actor,
            role=role,
            target_id=request_id,
            outcome="allowed",
            reason=reason,
            metadata={"run_id": run_id} if run_id else {},
        )
        return req

    def emergency_stop(
        self,
        actor: str,
        reason: Optional[str] = None,
    ) -> List[OrchestratedRun]:
        """Immediately cancel all non-terminal orchestrated runs."""
        role = self._authorize(actor, ControlAction.EMERGENCY_STOP, "ALL_RUNS", reason)
        self.emergency_stopped = True
        stopped_runs: List[OrchestratedRun] = []
        stop_reason = reason or "Emergency stop triggered via OperationalControlCenter"
        for run in self.orchestrator.list_runs():
            if run.state not in TERMINAL_STATES:
                updated = self.orchestrator.transition(
                    run_id=run.run_id,
                    to_state=OrchestratorState.CANCELLED,
                    actor=actor,
                    reason=stop_reason,
                )
                stopped_runs.append(updated)
        self._paused_from_state.clear()
        self._record_audit(
            action=ControlAction.EMERGENCY_STOP,
            actor=actor,
            role=role,
            target_id="ALL_RUNS",
            outcome="allowed",
            reason=stop_reason,
            metadata={"cancelled_run_ids": [r.run_id for r in stopped_runs]},
        )
        return stopped_runs

    def get_audit_log(
        self,
        target_id: Optional[str] = None,
        actor: Optional[str] = None,
        action: Optional[ControlAction] = None,
    ) -> List[ControlAuditEntry]:
        """Query control audit entries with optional filters."""
        entries = self._audit_log
        if target_id is not None:
            entries = [e for e in entries if e.target_id == target_id]
        if actor is not None:
            entries = [e for e in entries if e.actor == actor]
        if action is not None:
            entries = [e for e in entries if e.action == action]
        return list(entries)

    def _persist(self) -> None:
        if not self.storage_path:
            return
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "emergency_stopped": self.emergency_stopped,
            "audit_log": [e.model_dump(mode="json") for e in self._audit_log],
        }
        self.storage_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _load(self) -> None:
        if not self.storage_path or not self.storage_path.exists():
            return
        raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
        self.emergency_stopped = bool(raw.get("emergency_stopped", False))
        self._audit_log = [
            ControlAuditEntry.model_validate(item) for item in raw.get("audit_log", [])
        ]
