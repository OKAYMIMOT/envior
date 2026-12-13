"""Global and per-job autonomous shutdown (kill switch) enforcement (PR 21.8)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional


class ShutdownScope(str, Enum):
    """Scope of an autonomous shutdown."""

    GLOBAL = "global"
    JOB = "job"


class ShutdownError(PermissionError):
    """Base error for autonomous shutdown enforcement."""


class GlobalShutdownActiveError(ShutdownError):
    """Raised when execution is blocked by an active global kill switch."""


class JobShutdownActiveError(ShutdownError):
    """Raised when execution is blocked by an active per-job kill switch."""


class ShutdownAuthorizationError(ShutdownError):
    """Raised when an unauthorized actor attempts to trigger, clear, or bypass a kill switch."""


AUTHORIZED_SHUTDOWN_ROLES = frozenset({"admin", "owner", "security_officer", "operator"})


@dataclass
class ShutdownRecord:
    """Audit record for a global or per-job kill switch event."""

    scope: ShutdownScope
    reason: str
    triggered_by: str
    triggered_at: datetime
    job_id: Optional[str] = None
    active: bool = True
    cleared_by: Optional[str] = None
    cleared_at: Optional[datetime] = None


class ShutdownManager:
    """Server-side global and per-job kill switch manager."""

    def __init__(self) -> None:
        self._global_shutdown: Optional[ShutdownRecord] = None
        self._job_shutdowns: Dict[str, ShutdownRecord] = {}
        self._history: List[ShutdownRecord] = []

    @staticmethod
    def _validate_actor(actor_id: str, actor_role: str) -> None:
        if not actor_id or not actor_id.strip():
            raise ShutdownAuthorizationError("actor_id is required to manage kill switches.")
        if actor_role not in AUTHORIZED_SHUTDOWN_ROLES:
            raise ShutdownAuthorizationError(
                f"Role '{actor_role}' is not authorized to manage kill switches."
            )

    def trigger_global_shutdown(
        self, actor_id: str, actor_role: str, reason: str
    ) -> ShutdownRecord:
        """Activate the global kill switch, halting all autonomous jobs."""
        self._validate_actor(actor_id, actor_role)
        if not reason or not reason.strip():
            raise ValueError("A non-empty reason is required for global shutdown.")
        record = ShutdownRecord(
            scope=ShutdownScope.GLOBAL,
            reason=reason.strip(),
            triggered_by=actor_id,
            triggered_at=datetime.now(timezone.utc),
            active=True,
        )
        self._global_shutdown = record
        self._history.append(record)
        return record

    def clear_global_shutdown(self, actor_id: str, actor_role: str) -> ShutdownRecord:
        """Deactivate the global kill switch."""
        self._validate_actor(actor_id, actor_role)
        if self._global_shutdown is None or not self._global_shutdown.active:
            raise ValueError("No active global shutdown to clear.")
        self._global_shutdown.active = False
        self._global_shutdown.cleared_by = actor_id
        self._global_shutdown.cleared_at = datetime.now(timezone.utc)
        return self._global_shutdown

    def trigger_job_shutdown(
        self, job_id: str, actor_id: str, actor_role: str, reason: str
    ) -> ShutdownRecord:
        """Activate a per-job kill switch for a specific job_id."""
        self._validate_actor(actor_id, actor_role)
        if not job_id or not job_id.strip():
            raise ValueError("job_id is required for per-job shutdown.")
        if not reason or not reason.strip():
            raise ValueError("A non-empty reason is required for per-job shutdown.")
        record = ShutdownRecord(
            scope=ShutdownScope.JOB,
            job_id=job_id,
            reason=reason.strip(),
            triggered_by=actor_id,
            triggered_at=datetime.now(timezone.utc),
            active=True,
        )
        self._job_shutdowns[job_id] = record
        self._history.append(record)
        return record

    def clear_job_shutdown(self, job_id: str, actor_id: str, actor_role: str) -> ShutdownRecord:
        """Deactivate a per-job kill switch."""
        self._validate_actor(actor_id, actor_role)
        record = self._job_shutdowns.get(job_id)
        if record is None or not record.active:
            raise ValueError(f"No active shutdown for job '{job_id}'.")
        record.active = False
        record.cleared_by = actor_id
        record.cleared_at = datetime.now(timezone.utc)
        return record

    def is_global_shutdown_active(self) -> bool:
        """Return True if the global kill switch is currently active."""
        return self._global_shutdown is not None and self._global_shutdown.active

    def is_job_shutdown_active(self, job_id: str) -> bool:
        """Return True if the job is halted by either global or per-job kill switch."""
        if self.is_global_shutdown_active():
            return True
        record = self._job_shutdowns.get(job_id)
        return record is not None and record.active

    def assert_can_execute(self, job_id: Optional[str] = None) -> None:
        """Enforce kill switches server-side before any autonomous step executes."""
        if self.is_global_shutdown_active():
            reason = self._global_shutdown.reason if self._global_shutdown else "global shutdown"
            raise GlobalShutdownActiveError(f"Execution blocked by global shutdown: {reason}")
        if job_id is not None:
            record = self._job_shutdowns.get(job_id)
            if record is not None and record.active:
                raise JobShutdownActiveError(
                    f"Execution blocked for job '{job_id}': {record.reason}"
                )

    def list_active_shutdowns(self) -> List[ShutdownRecord]:
        """Return all currently active global and per-job shutdown records."""
        active: List[ShutdownRecord] = []
        if self._global_shutdown is not None and self._global_shutdown.active:
            active.append(self._global_shutdown)
        for record in self._job_shutdowns.values():
            if record.active:
                active.append(record)
        return active

    def get_history(self) -> List[ShutdownRecord]:
        """Return full audit history of shutdown events."""
        return list(self._history)
