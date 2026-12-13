"""PR 17.1 — Master orchestrator.

Coordinates investigation and engineering workflows through explicit state
machines with validated, durable, and auditable state transitions.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from pydantic import BaseModel, Field


class WorkflowDomain(str, Enum):
    """Supported autonomous operating system workflow domains."""

    INVESTIGATION = "investigation"
    ENGINEERING = "engineering"


class OrchestratorState(str, Enum):
    """Explicit lifecycle states for orchestrated workflows."""

    CREATED = "created"
    PLANNING = "planning"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    PAUSED = "paused"
    RECONCILING = "reconciling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATES: Set[OrchestratorState] = {
    OrchestratorState.COMPLETED,
    OrchestratorState.FAILED,
    OrchestratorState.CANCELLED,
}

ALLOWED_TRANSITIONS: Dict[OrchestratorState, Set[OrchestratorState]] = {
    OrchestratorState.CREATED: {
        OrchestratorState.PLANNING,
        OrchestratorState.RUNNING,
        OrchestratorState.FAILED,
        OrchestratorState.CANCELLED,
    },
    OrchestratorState.PLANNING: {
        OrchestratorState.RUNNING,
        OrchestratorState.WAITING_APPROVAL,
        OrchestratorState.PAUSED,
        OrchestratorState.FAILED,
        OrchestratorState.CANCELLED,
    },
    OrchestratorState.RUNNING: {
        OrchestratorState.WAITING_APPROVAL,
        OrchestratorState.PAUSED,
        OrchestratorState.RECONCILING,
        OrchestratorState.COMPLETED,
        OrchestratorState.FAILED,
        OrchestratorState.CANCELLED,
    },
    OrchestratorState.WAITING_APPROVAL: {
        OrchestratorState.RUNNING,
        OrchestratorState.PAUSED,
        OrchestratorState.FAILED,
        OrchestratorState.CANCELLED,
    },
    OrchestratorState.PAUSED: {
        OrchestratorState.PLANNING,
        OrchestratorState.RUNNING,
        OrchestratorState.WAITING_APPROVAL,
        OrchestratorState.FAILED,
        OrchestratorState.CANCELLED,
    },
    OrchestratorState.RECONCILING: {
        OrchestratorState.COMPLETED,
        OrchestratorState.RUNNING,
        OrchestratorState.FAILED,
        OrchestratorState.CANCELLED,
    },
    OrchestratorState.COMPLETED: set(),
    OrchestratorState.FAILED: set(),
    OrchestratorState.CANCELLED: set(),
}


class InvalidTransitionError(ValueError):
    """Raised when a workflow state transition violates the state machine."""


class WorkflowRunNotFoundError(KeyError):
    """Raised when an orchestrated run ID does not exist."""


class DuplicateWorkflowRunError(ValueError):
    """Raised when attempting to create a run with an existing run_id."""


class TransitionRecord(BaseModel):
    """Immutable audit record for a single state transition."""

    sequence: int
    from_state: OrchestratorState
    to_state: OrchestratorState
    actor: str = "system"
    reason: str = ""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: Dict[str, Any] = Field(default_factory=dict)


class OrchestratedRun(BaseModel):
    """Durable state and audit history for an orchestrated workflow run."""

    run_id: str
    domain: WorkflowDomain
    title: str
    state: OrchestratorState = OrchestratorState.CREATED
    workflow_id: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: Dict[str, Any] = Field(default_factory=dict)
    audit_log: List[TransitionRecord] = Field(default_factory=list)


class MasterOrchestrator:
    """Coordinates investigation and engineering workflows via an explicit state machine."""

    def __init__(self, storage_path: Optional[Path] = None) -> None:
        self._storage_path = Path(storage_path) if storage_path is not None else None
        self._runs: Dict[str, OrchestratedRun] = {}
        if self._storage_path is not None and self._storage_path.exists():
            self._load()

    def create_run(
        self,
        run_id: str,
        domain: WorkflowDomain,
        title: str,
        workflow_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> OrchestratedRun:
        """Register a new workflow run in CREATED state and persist it."""
        if run_id in self._runs:
            raise DuplicateWorkflowRunError(f"Workflow run '{run_id}' already exists")

        now = datetime.now(timezone.utc)
        run = OrchestratedRun(
            run_id=run_id,
            domain=domain,
            title=title,
            state=OrchestratorState.CREATED,
            workflow_id=workflow_id,
            created_at=now,
            updated_at=now,
            metadata=dict(metadata or {}),
        )
        self._runs[run_id] = run
        self._persist()
        return run

    def transition(
        self,
        run_id: str,
        to_state: OrchestratorState,
        actor: str = "system",
        reason: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> OrchestratedRun:
        """Validate, record, and persist a state transition for a workflow run."""
        run = self.get_run(run_id)
        allowed = ALLOWED_TRANSITIONS.get(run.state, set())
        if to_state not in allowed:
            raise InvalidTransitionError(
                f"Cannot transition run '{run_id}' from {run.state.value} to {to_state.value}"
            )

        now = datetime.now(timezone.utc)
        record = TransitionRecord(
            sequence=len(run.audit_log) + 1,
            from_state=run.state,
            to_state=to_state,
            actor=actor,
            reason=reason,
            timestamp=now,
            metadata=dict(metadata or {}),
        )
        run.audit_log.append(record)
        run.state = to_state
        run.updated_at = now
        self._persist()
        return run

    def can_transition(self, run_id: str, to_state: OrchestratorState) -> bool:
        """Return True if transitioning the run to `to_state` is valid."""
        run = self.get_run(run_id)
        return to_state in ALLOWED_TRANSITIONS.get(run.state, set())

    def get_run(self, run_id: str) -> OrchestratedRun:
        """Retrieve a workflow run by ID or raise WorkflowRunNotFoundError."""
        if run_id not in self._runs:
            raise WorkflowRunNotFoundError(f"Workflow run '{run_id}' not found")
        return self._runs[run_id]

    def list_runs(
        self,
        domain: Optional[WorkflowDomain] = None,
        state: Optional[OrchestratorState] = None,
    ) -> List[OrchestratedRun]:
        """List workflow runs, optionally filtered by domain and/or state."""
        runs = list(self._runs.values())
        if domain is not None:
            runs = [r for r in runs if r.domain == domain]
        if state is not None:
            runs = [r for r in runs if r.state == state]
        return runs

    def get_audit_log(self, run_id: str) -> List[TransitionRecord]:
        """Return the ordered transition audit log for a workflow run."""
        return list(self.get_run(run_id).audit_log)

    def _persist(self) -> None:
        if self._storage_path is None:
            return
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "runs": {run_id: run.model_dump(mode="json") for run_id, run in self._runs.items()}
        }
        self._storage_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _load(self) -> None:
        raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
        runs_data = raw.get("runs", {})
        self._runs = {
            run_id: OrchestratedRun.model_validate(data)
            for run_id, data in runs_data.items()
        }
