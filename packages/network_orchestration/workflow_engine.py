"""PR 10.1 — Investigation workflow engine.

Defines a resumable investigation workflow graph with dependencies, retries,
cancellation, deadlines, system selection, and idempotent side-effect tracking.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set


class WorkflowStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class WorkflowCycleError(ValueError):
    """Raised when a workflow graph contains a dependency cycle or missing dependency."""


class WorkflowNotFoundError(KeyError):
    """Raised when a workflow ID is not found in the store."""


@dataclass
class SystemDescriptor:
    """Describes an intelligence system available for investigation tasks."""

    system_id: str
    capabilities: List[str] = field(default_factory=list)
    priority: int = 100


@dataclass
class WorkflowStep:
    """A single node in an investigation workflow DAG."""

    step_id: str
    name: str
    requirements: List[str] = field(default_factory=list)
    depends_on: List[str] = field(default_factory=list)
    max_retries: int = 2
    deadline_seconds: Optional[float] = None
    idempotency_key: Optional[str] = None
    selected_systems: List[str] = field(default_factory=list)
    status: StepStatus = StepStatus.PENDING
    attempts: int = 0
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

    def effective_idempotency_key(self, workflow_id: str) -> str:
        return self.idempotency_key or f"{workflow_id}:{self.step_id}"


@dataclass
class WorkflowState:
    """Persisted state of an investigation workflow."""

    workflow_id: str
    investigation_id: str
    steps: Dict[str, WorkflowStep] = field(default_factory=dict)
    status: WorkflowStatus = WorkflowStatus.PENDING
    deadline_at: Optional[str] = None
    completed_idempotency_keys: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "investigation_id": self.investigation_id,
            "steps": {
                sid: {
                    **asdict(step),
                    "status": step.status.value,
                }
                for sid, step in self.steps.items()
            },
            "status": self.status.value,
            "deadline_at": self.deadline_at,
            "completed_idempotency_keys": list(self.completed_idempotency_keys),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowState":
        steps: Dict[str, WorkflowStep] = {}
        for sid, raw_step in data.get("steps", {}).items():
            step_copy = dict(raw_step)
            step_copy["status"] = StepStatus(step_copy["status"])
            steps[sid] = WorkflowStep(**step_copy)
        return cls(
            workflow_id=data["workflow_id"],
            investigation_id=data["investigation_id"],
            steps=steps,
            status=WorkflowStatus(data["status"]),
            deadline_at=data.get("deadline_at"),
            completed_idempotency_keys=list(data.get("completed_idempotency_keys", [])),
            created_at=data["created_at"],
            updated_at=data["updated_at"],
            metadata=dict(data.get("metadata", {})),
        )


def select_systems(
    requirements: List[str],
    available_systems: List[SystemDescriptor],
) -> List[str]:
    """Select systems whose capabilities cover the requested requirements."""
    if not requirements:
        return [s.system_id for s in sorted(available_systems, key=lambda x: x.priority)]

    req_set = set(requirements)
    matched = [
        sys_desc
        for sys_desc in available_systems
        if req_set.issubset(set(sys_desc.capabilities))
    ]
    matched.sort(key=lambda x: (x.priority, x.system_id))
    return [sys_desc.system_id for sys_desc in matched]


def validate_workflow_graph(steps: Dict[str, WorkflowStep]) -> None:
    """Validate that all dependencies exist and the graph is acyclic."""
    for step_id, step in steps.items():
        for dep in step.depends_on:
            if dep not in steps:
                raise WorkflowCycleError(f"Step '{step_id}' depends on unknown step '{dep}'.")

    visiting: Set[str] = set()
    visited: Set[str] = set()

    def _visit(node: str) -> None:
        if node in visited:
            return
        if node in visiting:
            raise WorkflowCycleError(f"Cycle detected involving step '{node}'.")
        visiting.add(node)
        for dep in steps[node].depends_on:
            _visit(dep)
        visiting.remove(node)
        visited.add(node)

    for sid in steps:
        _visit(sid)


class WorkflowStore:
    """Persists workflow state to memory and optionally a JSON file for restart recovery."""

    def __init__(self, storage_path: Optional[Path] = None) -> None:
        self._storage_path = Path(storage_path) if storage_path else None
        self._workflows: Dict[str, WorkflowState] = {}
        if self._storage_path and self._storage_path.exists():
            self._load()

    def save(self, state: WorkflowState) -> None:
        state.updated_at = datetime.now(timezone.utc).isoformat()
        self._workflows[state.workflow_id] = state
        if self._storage_path:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {wid: wf.to_dict() for wid, wf in self._workflows.items()}
            self._storage_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def get(self, workflow_id: str) -> WorkflowState:
        if workflow_id not in self._workflows:
            raise WorkflowNotFoundError(f"Workflow '{workflow_id}' not found.")
        return self._workflows[workflow_id]

    def _load(self) -> None:
        raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
        self._workflows = {wid: WorkflowState.from_dict(data) for wid, data in raw.items()}


StepExecutor = Callable[[WorkflowState, WorkflowStep], Dict[str, Any]]


class WorkflowEngine:
    """Executes and resumes investigation workflows with idempotent step tracking."""

    def __init__(
        self,
        store: Optional[WorkflowStore] = None,
        available_systems: Optional[List[SystemDescriptor]] = None,
        executor: Optional[StepExecutor] = None,
    ) -> None:
        self.store = store or WorkflowStore()
        self.available_systems = available_systems or []
        self._executor = executor or (lambda _wf, step: {"step_id": step.step_id, "ok": True})

    def create_workflow(
        self,
        workflow_id: str,
        investigation_id: str,
        steps: List[WorkflowStep],
        deadline_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> WorkflowState:
        step_map = {s.step_id: s for s in steps}
        validate_workflow_graph(step_map)

        for step in step_map.values():
            if not step.selected_systems and self.available_systems:
                step.selected_systems = select_systems(step.requirements, self.available_systems)

        deadline_at = None
        if deadline_seconds is not None:
            deadline_at = (
                datetime.now(timezone.utc) + timedelta(seconds=deadline_seconds)
            ).isoformat()

        state = WorkflowState(
            workflow_id=workflow_id,
            investigation_id=investigation_id,
            steps=step_map,
            deadline_at=deadline_at,
            metadata=metadata or {},
        )
        self.store.save(state)
        return state

    def cancel_workflow(self, workflow_id: str) -> WorkflowState:
        state = self.store.get(workflow_id)
        if state.status in (WorkflowStatus.COMPLETED, WorkflowStatus.CANCELLED):
            return state
        state.status = WorkflowStatus.CANCELLED
        for step in state.steps.values():
            if step.status in (StepStatus.PENDING, StepStatus.RUNNING):
                step.status = StepStatus.CANCELLED
        self.store.save(state)
        return state

    def run_workflow(
        self,
        workflow_id: str,
        now: Optional[datetime] = None,
    ) -> WorkflowState:
        """Run or resume a workflow until completion, failure, cancellation, or timeout."""
        state = self.store.get(workflow_id)
        if state.status in (
            WorkflowStatus.COMPLETED,
            WorkflowStatus.CANCELLED,
            WorkflowStatus.TIMED_OUT,
            WorkflowStatus.FAILED,
        ):
            return state

        current_time = now or datetime.now(timezone.utc)
        if self._is_expired(state.deadline_at, current_time):
            return self._mark_timed_out(state)

        state.status = WorkflowStatus.RUNNING
        self.store.save(state)

        while True:
            if self._is_expired(state.deadline_at, now or datetime.now(timezone.utc)):
                return self._mark_timed_out(state)

            ready_steps = self._get_ready_steps(state)
            if not ready_steps:
                break

            for step in ready_steps:
                idem_key = step.effective_idempotency_key(state.workflow_id)
                if idem_key in state.completed_idempotency_keys:
                    step.status = StepStatus.COMPLETED
                    self.store.save(state)
                    continue

                self._execute_step_with_retries(state, step, idem_key)
                if step.status == StepStatus.FAILED:
                    state.status = WorkflowStatus.FAILED
                    self.store.save(state)
                    return state

        if all(s.status == StepStatus.COMPLETED for s in state.steps.values()):
            state.status = WorkflowStatus.COMPLETED
            self.store.save(state)
        return state

    def _execute_step_with_retries(
        self,
        state: WorkflowState,
        step: WorkflowStep,
        idem_key: str,
    ) -> None:
        while step.attempts <= step.max_retries:
            step.status = StepStatus.RUNNING
            step.attempts += 1
            self.store.save(state)
            try:
                result = self._executor(state, step)
                step.result = result
                step.error = None
                step.status = StepStatus.COMPLETED
                if idem_key not in state.completed_idempotency_keys:
                    state.completed_idempotency_keys.append(idem_key)
                self.store.save(state)
                return
            except Exception as exc:  # noqa: BLE001
                step.error = str(exc)
                if step.attempts > step.max_retries:
                    step.status = StepStatus.FAILED
                    self.store.save(state)
                    return

    @staticmethod
    def _get_ready_steps(state: WorkflowState) -> List[WorkflowStep]:
        ready: List[WorkflowStep] = []
        for step in state.steps.values():
            if step.status != StepStatus.PENDING:
                continue
            if all(
                state.steps[dep].status == StepStatus.COMPLETED
                for dep in step.depends_on
            ):
                ready.append(step)
        return ready

    @staticmethod
    def _is_expired(deadline_at: Optional[str], current_time: datetime) -> bool:
        if not deadline_at:
            return False
        return current_time >= datetime.fromisoformat(deadline_at)

    def _mark_timed_out(self, state: WorkflowState) -> WorkflowState:
        state.status = WorkflowStatus.TIMED_OUT
        for step in state.steps.values():
            if step.status in (StepStatus.PENDING, StepStatus.RUNNING):
                step.status = StepStatus.TIMED_OUT
        self.store.save(state)
        return state
