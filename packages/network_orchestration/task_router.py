"""Cross-system task routing for Discovery Network orchestration (PR 10.3).

Routes evidence reviews, workflow analyses, pattern searches, simulations, and
engineering requests to systems registered in CapabilityRegistry while retaining
correlation and provenance across tasks and results.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from packages.network_orchestration.capability_registry import (
    CapabilityRegistry,
    SystemRegistration,
)


class TaskType(StrEnum):
    """Supported cross-system task types."""

    EVIDENCE_REVIEW = "evidence_review"
    WORKFLOW_ANALYSIS = "workflow_analysis"
    PATTERN_SEARCH = "pattern_search"
    SIMULATION = "simulation"
    ENGINEERING_REQUEST = "engineering_request"


class TaskStatus(StrEnum):
    """Lifecycle status of a routed cross-system task."""

    PENDING = "pending"
    ROUTED = "routed"
    COMPLETED = "completed"
    FAILED = "failed"


class TaskNotFoundError(KeyError):
    """Raised when a task_id or result is not found in the router."""


@dataclass(frozen=True)
class TaskProvenance:
    """Correlation and provenance metadata retained across tasks and results."""

    correlation_id: str
    investigation_id: str
    workflow_id: str | None = None
    step_id: str | None = None
    parent_task_id: str | None = None
    source_system: str = "orchestrator"
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class CrossSystemTask:
    """A task routed across Discovery Network systems."""

    task_type: TaskType
    payload: dict[str, Any]
    provenance: TaskProvenance
    task_id: str = field(default_factory=lambda: f"task-{uuid4().hex[:12]}")
    required_capability: str | None = None
    preferred_system_id: str | None = None
    min_version: str | None = None
    max_cost: float | None = None
    required_output_fields: set[str] | None = None
    status: TaskStatus = TaskStatus.PENDING
    routed_system_id: str | None = None
    routed_contract_version: str | None = None

    @property
    def capability_name(self) -> str:
        """Return explicit required_capability or default to task_type value."""
        return self.required_capability or self.task_type.value


@dataclass(frozen=True)
class TaskResult:
    """Result of executing a CrossSystemTask with preserved provenance."""

    task_id: str
    task_type: TaskType
    system_id: str
    contract_version: str
    status: TaskStatus
    output: dict[str, Any]
    provenance: TaskProvenance
    error: str | None = None
    completed_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


TaskHandler = Callable[[CrossSystemTask, SystemRegistration], dict[str, Any]]


class TaskRouter:
    """Routes cross-system tasks via CapabilityRegistry with provenance tracking."""

    def __init__(self, registry: CapabilityRegistry) -> None:
        self._registry = registry
        self._tasks: dict[str, CrossSystemTask] = {}
        self._results: dict[str, TaskResult] = {}

    def route(self, task: CrossSystemTask) -> SystemRegistration:
        """Select a matching system from CapabilityRegistry and record routing."""
        system = self._registry.route(
            task.capability_name,
            input_payload=task.payload,
            required_output_fields=task.required_output_fields,
            max_cost=task.max_cost,
            min_version=task.min_version,
            preferred_system_id=task.preferred_system_id,
        )
        matching_contracts = [
            c
            for c in system.capabilities
            if self._registry.matches_contract(
                c,
                task.capability_name,
                input_payload=task.payload,
                required_output_fields=task.required_output_fields,
                max_cost=task.max_cost,
                min_version=task.min_version,
            )
        ]
        contract_version = matching_contracts[0].version if matching_contracts else system.version
        task.status = TaskStatus.ROUTED
        task.routed_system_id = system.system_id
        task.routed_contract_version = contract_version
        self._tasks[task.task_id] = task
        return system

    def dispatch(self, task: CrossSystemTask, handler: TaskHandler) -> TaskResult:
        """Route (if needed) and execute a task, returning a provenance-preserving result."""
        system = self.route(task)
        contract_version = task.routed_contract_version or system.version
        try:
            output = handler(task, system)
            task.status = TaskStatus.COMPLETED
            result = TaskResult(
                task_id=task.task_id,
                task_type=task.task_type,
                system_id=system.system_id,
                contract_version=contract_version,
                status=TaskStatus.COMPLETED,
                output=output,
                provenance=task.provenance,
            )
        except Exception as exc:
            task.status = TaskStatus.FAILED
            result = TaskResult(
                task_id=task.task_id,
                task_type=task.task_type,
                system_id=system.system_id,
                contract_version=contract_version,
                status=TaskStatus.FAILED,
                output={},
                provenance=task.provenance,
                error=str(exc),
            )
        self._results[task.task_id] = result
        return result

    def get_task(self, task_id: str) -> CrossSystemTask:
        """Retrieve a routed task by ID."""
        if task_id not in self._tasks:
            raise TaskNotFoundError(f"Task not found: {task_id}")
        return self._tasks[task_id]

    def get_result(self, task_id: str) -> TaskResult:
        """Retrieve a task result by task ID."""
        if task_id not in self._results:
            raise TaskNotFoundError(f"Result not found for task: {task_id}")
        return self._results[task_id]
