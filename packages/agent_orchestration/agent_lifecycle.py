"""PR IA-03 — Agent Lifecycle and Execution Manager runtime engine.

Provides a single standard, persistent runtime for executing specialist agents:
- Agent initialization and persisted runtime state
- Task assignment backed by `AgentContractEngine` (reusing IA-02 / P7-04)
- Validated task state transitions and event audit trail
- Structured output validation and normalized failure reporting
- Deterministic timeout enforcement and cooperative/cascading cancellation
- Bounded retry limits via `AgentContractEngine.evaluate_failure`
- Parent-child task relationship tracking and cycle protection
- Persistent execution references in SQLite (WAL) with interrupted-task recovery
- Native integration with `UnifiedMDSWorkflowEngine` (zero duplicate workflow engine)
"""

from __future__ import annotations

import inspect
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from packages.agent_orchestration.agent_contracts import (
    L3_VERIFIED_CAPABILITIES,
    AgentContractEngine,
    FileConflictError,
)
from packages.agent_orchestration.task_assignment import (
    BudgetExceededError,
    ContractValidationError,
    ExecutionUsage,
    ScopeViolationError,
    TaskBudget,
)
from packages.common_models.agent_contracts import (
    AgentRole,
    AgentTaskContract,
    ConflictPolicy,
    FieldType,
    RetryDecision,
    RetryEscalationPolicy,
    RetryOutcome,
    ToolPermissionScope,
    TypedContractSchema,
    TypedFieldSpec,
)
from packages.common_models.agent_lifecycle import (
    TERMINAL_TASK_STATES,
    VALID_TASK_TRANSITIONS,
    AgentExecutionRecord,
    AgentExecutionResult,
    AgentInstanceRecord,
    AgentRuntimeState,
    ExecutionEvent,
    ExecutionReference,
    ExecutionTaskState,
    NormalizedExecutionError,
)
from packages.common_models.permission_boundaries import PermissionBoundaryError
from packages.network_orchestration.mds_workflow_engine import (
    DurableWorkflowJob,
    UnifiedMDSWorkflowEngine,
    WorkflowStage,
)

AgentTaskHandler = Callable[..., dict[str, Any]]


class InvalidStateTransitionError(ValueError):
    """Raised when a requested task state transition violates VALID_TASK_TRANSITIONS."""


class ExecutionTimeoutError(TimeoutError):
    """Raised when an agent task execution exceeds its configured timeout."""


class ExecutionCancelledError(RuntimeError):
    """Raised when an agent task execution is cancelled before or during execution."""


def normalize_execution_error(
    exc: BaseException,
    *,
    task_id: str | None = None,
    execution_id: str | None = None,
    extra_details: dict[str, Any] | None = None,
) -> NormalizedExecutionError:
    """Normalize any runtime, contract, permission, budget, or timeout error."""
    details: dict[str, Any] = dict(extra_details or {})
    if task_id:
        details.setdefault("task_id", task_id)
    if execution_id:
        details.setdefault("execution_id", execution_id)

    if isinstance(exc, (ExecutionTimeoutError, TimeoutError, FuturesTimeoutError)):
        return NormalizedExecutionError(
            error_code="EXECUTION_TIMEOUT",
            category="timeout",
            message=str(exc) or "Agent execution timed out.",
            retryable=True,
            exception_type=type(exc).__name__,
            details=details,
        )
    if isinstance(exc, ExecutionCancelledError):
        return NormalizedExecutionError(
            error_code="EXECUTION_CANCELLED",
            category="cancelled",
            message=str(exc) or "Agent execution was cancelled.",
            retryable=False,
            exception_type=type(exc).__name__,
            details=details,
        )
    if isinstance(exc, ContractValidationError):
        return NormalizedExecutionError(
            error_code="CONTRACT_VALIDATION_ERROR",
            category="validation_retry",
            message=str(exc) or "Agent input/output failed contract validation.",
            retryable=True,
            exception_type=type(exc).__name__,
            details=details,
        )
    if isinstance(exc, BudgetExceededError):
        return NormalizedExecutionError(
            error_code="BUDGET_EXCEEDED",
            category="budget_exceeded",
            message=str(exc) or "Agent execution exceeded budget.",
            retryable=False,
            exception_type=type(exc).__name__,
            details=details,
        )
    if isinstance(exc, PermissionBoundaryError):
        return NormalizedExecutionError(
            error_code="PERMISSION_BOUNDARY_VIOLATION",
            category="security_violation",
            message=str(exc) or "Agent violated permission boundary.",
            retryable=False,
            exception_type=type(exc).__name__,
            details=details,
        )
    if isinstance(exc, ScopeViolationError):
        return NormalizedExecutionError(
            error_code="SCOPE_VIOLATION",
            category="permission_violation",
            message=str(exc) or "Agent violated task scope.",
            retryable=False,
            exception_type=type(exc).__name__,
            details=details,
        )
    if isinstance(exc, FileConflictError):
        details["conflict_count"] = len(exc.conflicts)
        return NormalizedExecutionError(
            error_code="FILE_OWNERSHIP_CONFLICT",
            category="file_conflict",
            message=str(exc) or "File ownership conflict detected.",
            retryable=False,
            exception_type=type(exc).__name__,
            details=details,
        )
    return NormalizedExecutionError(
        error_code="AGENT_EXECUTION_ERROR",
        category="transient_error",
        message=str(exc) or f"Unhandled {type(exc).__name__} during agent execution.",
        retryable=True,
        exception_type=type(exc).__name__,
        details=details,
    )


def _invoke_handler(
    handler: AgentTaskHandler,
    record: AgentExecutionRecord,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    """Invoke a task handler, passing cancel_event if the handler accepts it."""
    sig = inspect.signature(handler)
    params = list(sig.parameters.values())
    accepts_cancel = (
        "cancel_event" in sig.parameters
        or len(params) >= 2
        or any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
        or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
    )
    result = handler(record, cancel_event) if accepts_cancel else handler(record)
    if not isinstance(result, dict):
        raise ContractValidationError(
            f"Agent handler must return a dict output payload, got {type(result).__name__}."
        )
    return result


class AgentLifecycleManager:
    """Standard persistent runtime for initializing, executing, tracking, and recovering agents."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        *,
        contract_engine: AgentContractEngine | None = None,
    ) -> None:
        self._is_memory = str(db_path) == ":memory:"
        self.db_path = Path(db_path) if not self._is_memory else Path(":memory:")
        self.contract_engine = contract_engine or AgentContractEngine()
        self._lock = threading.RLock()
        self._mem_conn: sqlite3.Connection | None = (
            sqlite3.connect(":memory:", check_same_thread=False) if self._is_memory else None
        )
        self._handlers: dict[str, AgentTaskHandler] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._init_db()
        self._rehydrate_contracts()

    # ------------------------------------------------------------------
    # SQLite Persistence Helpers
    # ------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        if self._mem_conn is not None:
            return self._mem_conn
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _close_if_needed(self, conn: sqlite3.Connection) -> None:
        if self._mem_conn is None:
            conn.close()

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_instances (
                        agent_id TEXT PRIMARY KEY,
                        payload_json TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_executions (
                        task_id TEXT PRIMARY KEY,
                        execution_id TEXT UNIQUE NOT NULL,
                        agent_id TEXT NOT NULL,
                        workflow_id TEXT,
                        parent_task_id TEXT,
                        state TEXT NOT NULL,
                        payload_json TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS persisted_contracts (
                        task_id TEXT PRIMARY KEY,
                        payload_json TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS execution_references (
                        task_id TEXT PRIMARY KEY,
                        execution_id TEXT UNIQUE NOT NULL,
                        payload_json TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS execution_events (
                        seq INTEGER PRIMARY KEY AUTOINCREMENT,
                        execution_id TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        from_state TEXT,
                        to_state TEXT,
                        detail TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
            finally:
                self._close_if_needed(conn)

    def _rehydrate_contracts(self) -> None:
        """Restore persisted AgentTaskContracts into contract_engine on startup/restart."""
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT task_id, payload_json FROM persisted_contracts"
                ).fetchall()
            finally:
                self._close_if_needed(conn)

            for task_id, payload_json in rows:
                if self.contract_engine.get_contract(task_id) is None:
                    contract = AgentTaskContract.model_validate_json(payload_json)
                    self.contract_engine._contracts[task_id] = contract  # noqa: SLF001

    def _save_agent(self, agent: AgentInstanceRecord) -> AgentInstanceRecord:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO agent_instances (agent_id, payload_json)
                    VALUES (?, ?)
                    ON CONFLICT(agent_id) DO UPDATE SET payload_json = excluded.payload_json
                    """,
                    (agent.agent_id, agent.model_dump_json()),
                )
                conn.commit()
            finally:
                self._close_if_needed(conn)
        return agent

    def _save_contract(self, contract: AgentTaskContract) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO persisted_contracts (task_id, payload_json)
                    VALUES (?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET payload_json = excluded.payload_json
                    """,
                    (contract.task_id, contract.model_dump_json()),
                )
                conn.commit()
            finally:
                self._close_if_needed(conn)

    def _save_execution(
        self,
        record: AgentExecutionRecord,
        *,
        event_type: str | None = None,
        from_state: ExecutionTaskState | None = None,
        detail: str = "",
    ) -> AgentExecutionRecord:
        ref = ExecutionReference(
            execution_id=record.execution_id,
            task_id=record.task_id,
            agent_id=record.agent_id,
            role=record.role,
            workflow_id=record.workflow_id,
            mds_stage=record.mds_stage,
            parent_task_id=record.parent_task_id,
            child_task_ids=list(record.child_task_ids),
            persisted_at=datetime.now(UTC),
        )
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO agent_executions
                        (task_id, execution_id, agent_id, workflow_id, parent_task_id, state, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        state = excluded.state,
                        payload_json = excluded.payload_json
                    """,
                    (
                        record.task_id,
                        record.execution_id,
                        record.agent_id,
                        record.workflow_id,
                        record.parent_task_id,
                        record.state.value,
                        record.model_dump_json(),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO execution_references (task_id, execution_id, payload_json)
                    VALUES (?, ?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET payload_json = excluded.payload_json
                    """,
                    (record.task_id, record.execution_id, ref.model_dump_json()),
                )
                if event_type is not None:
                    conn.execute(
                        """
                        INSERT INTO execution_events
                            (execution_id, task_id, event_type, from_state, to_state, detail, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            record.execution_id,
                            record.task_id,
                            event_type,
                            from_state.value if from_state else None,
                            record.state.value,
                            detail,
                            datetime.now(UTC).isoformat(),
                        ),
                    )
                conn.commit()
            finally:
                self._close_if_needed(conn)
        return record

    # ------------------------------------------------------------------
    # Agent Initialization & Lifecycle
    # ------------------------------------------------------------------

    def initialize_agent(
        self,
        *,
        agent_id: str,
        role: AgentRole,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AgentInstanceRecord:
        """Initialize and persist a logical specialist agent backed by a registered role."""
        role_spec = self.contract_engine.get_role(role)
        now = datetime.now(UTC)
        agent = AgentInstanceRecord(
            agent_id=agent_id,
            role=role,
            name=name or f"{role_spec.title} ({agent_id})",
            state=AgentRuntimeState.IDLE,
            metadata=dict(metadata or {}),
            initialized_at=now,
            updated_at=now,
        )
        return self._save_agent(agent)

    def get_agent(self, agent_id: str) -> AgentInstanceRecord | None:
        """Fetch a persisted agent instance by agent_id."""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT payload_json FROM agent_instances WHERE agent_id = ?",
                    (agent_id,),
                ).fetchone()
            finally:
                self._close_if_needed(conn)
        return AgentInstanceRecord.model_validate_json(row[0]) if row else None

    def list_agents(self) -> list[AgentInstanceRecord]:
        """List all persisted agent instances."""
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT payload_json FROM agent_instances").fetchall()
            finally:
                self._close_if_needed(conn)
        return [AgentInstanceRecord.model_validate_json(r[0]) for r in rows]

    def stop_agent(self, agent_id: str) -> AgentInstanceRecord:
        """Transition an agent instance to STOPPED."""
        agent = self.get_agent(agent_id)
        if agent is None:
            raise KeyError(f"Agent '{agent_id}' is not initialized.")
        updated = agent.model_copy(
            update={
                "state": AgentRuntimeState.STOPPED,
                "active_task_id": None,
                "updated_at": datetime.now(UTC),
            }
        )
        return self._save_agent(updated)

    def register_handler(self, key: str | AgentRole, handler: AgentTaskHandler) -> None:
        """Register a default execution handler by agent_id or AgentRole."""
        handler_key = key.value if isinstance(key, AgentRole) else key
        self._handlers[handler_key] = handler

    # ------------------------------------------------------------------
    # Task Assignment & Parent-Child Relationships
    # ------------------------------------------------------------------

    def assign_task(
        self,
        *,
        task_id: str,
        agent_id: str,
        role: AgentRole,
        title: str,
        input_schema: TypedContractSchema,
        input_payload: dict[str, Any],
        output_schema: TypedContractSchema,
        deadline: datetime,
        objective: str = "",
        timeout_seconds: float = 60.0,
        workflow_id: str | None = None,
        mds_stage: WorkflowStage | None = None,
        parent_task_id: str | None = None,
        tool_scope: ToolPermissionScope | None = None,
        owned_paths: list[str] | None = None,
        conflict_policy: ConflictPolicy = ConflictPolicy.FAIL_FAST,
        budget: TaskBudget | None = None,
        retry_policy: RetryEscalationPolicy | None = None,
        required_evidence: list[str] | None = None,
        requires_independent_review: bool | None = None,
        recoverable: bool = True,
        now: datetime | None = None,
    ) -> AgentExecutionRecord:
        """Assign a contracted task to an agent and persist its execution record & reference."""
        agent = self.get_agent(agent_id)
        if agent is None:
            agent = self.initialize_agent(agent_id=agent_id, role=role)
        if agent.state == AgentRuntimeState.STOPPED:
            raise RuntimeError(f"Agent '{agent_id}' is stopped and cannot accept new tasks.")
        if agent.role != role:
            raise ContractValidationError(
                f"Agent '{agent_id}' is initialized with role '{agent.role.value}', "
                f"cannot be assigned task with role '{role.value}'."
            )

        parent_record: AgentExecutionRecord | None = None
        if parent_task_id is not None:
            if parent_task_id == task_id:
                raise ContractValidationError("Task cannot be its own parent.")
            parent_record = self.get_execution(parent_task_id)
            if parent_record is None:
                raise KeyError(f"Parent task '{parent_task_id}' does not exist.")
            if workflow_id is None:
                workflow_id = parent_record.workflow_id

        contract, _ = self.contract_engine.create_contract(
            task_id=task_id,
            agent_id=agent_id,
            role=role,
            title=title,
            input_schema=input_schema,
            input_payload=input_payload,
            output_schema=output_schema,
            deadline=deadline,
            tool_scope=tool_scope,
            owned_paths=owned_paths,
            conflict_policy=conflict_policy,
            budget=budget,
            retry_policy=retry_policy,
            required_evidence=required_evidence,
            requires_independent_review=requires_independent_review,
            now=now,
        )
        self._save_contract(contract)

        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)

        execution_id = f"exec-{uuid.uuid4().hex[:12]}"
        record = AgentExecutionRecord(
            execution_id=execution_id,
            task_id=task_id,
            agent_id=agent_id,
            role=role,
            title=title,
            objective=objective or title,
            workflow_id=workflow_id,
            mds_stage=mds_stage,
            parent_task_id=parent_task_id,
            state=ExecutionTaskState.ASSIGNED,
            max_retries=contract.retry_policy.max_retries,
            timeout_seconds=timeout_seconds,
            deadline=contract.deadline,
            input_payload=dict(input_payload),
            recoverable=recoverable,
            created_at=current,
            updated_at=current,
        )
        self._save_execution(
            record,
            event_type="task.assigned",
            from_state=None,
            detail=f"agent={agent_id} role={role.value}",
        )

        if parent_record is not None and task_id not in parent_record.child_task_ids:
            updated_parent = parent_record.model_copy(
                update={
                    "child_task_ids": [*parent_record.child_task_ids, task_id],
                    "updated_at": datetime.now(UTC),
                }
            )
            self._save_execution(
                updated_parent,
                event_type="task.child_linked",
                from_state=parent_record.state,
                detail=f"child_task_id={task_id}",
            )

        return record

    # ------------------------------------------------------------------
    # Execution Queries & References
    # ------------------------------------------------------------------

    def get_execution(self, task_id: str) -> AgentExecutionRecord | None:
        """Fetch a persisted execution record by task_id."""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT payload_json FROM agent_executions WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
            finally:
                self._close_if_needed(conn)
        return AgentExecutionRecord.model_validate_json(row[0]) if row else None

    def list_executions(
        self,
        *,
        workflow_id: str | None = None,
        parent_task_id: str | None = None,
        state: ExecutionTaskState | None = None,
    ) -> list[AgentExecutionRecord]:
        """List persisted execution records with optional filters."""
        clauses: list[str] = []
        params: list[Any] = []
        if workflow_id is not None:
            clauses.append("workflow_id = ?")
            params.append(workflow_id)
        if parent_task_id is not None:
            clauses.append("parent_task_id = ?")
            params.append(parent_task_id)
        if state is not None:
            clauses.append("state = ?")
            params.append(state.value)

        query = "SELECT payload_json FROM agent_executions"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)

        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(query, params).fetchall()
            finally:
                self._close_if_needed(conn)
        return [AgentExecutionRecord.model_validate_json(r[0]) for r in rows]

    def get_children(self, parent_task_id: str) -> list[AgentExecutionRecord]:
        """Return all child task execution records linked to a parent task."""
        return self.list_executions(parent_task_id=parent_task_id)

    def get_execution_reference(self, task_id: str) -> ExecutionReference | None:
        """Retrieve the persistent cross-system execution reference for a task."""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT payload_json FROM execution_references WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
            finally:
                self._close_if_needed(conn)
        return ExecutionReference.model_validate_json(row[0]) if row else None

    def get_events(self, task_id: str) -> list[ExecutionEvent]:
        """Return the ordered audit trail of persisted lifecycle events for a task."""
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT seq, execution_id, task_id, event_type, from_state, to_state, detail, created_at
                    FROM execution_events
                    WHERE task_id = ?
                    ORDER BY seq ASC
                    """,
                    (task_id,),
                ).fetchall()
            finally:
                self._close_if_needed(conn)
        return [
            ExecutionEvent(
                seq=r[0],
                execution_id=r[1],
                task_id=r[2],
                event_type=r[3],
                from_state=ExecutionTaskState(r[4]) if r[4] else None,
                to_state=ExecutionTaskState(r[5]) if r[5] else None,
                detail=r[6],
                created_at=datetime.fromisoformat(r[7]),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Validated State Transitions & Cancellation
    # ------------------------------------------------------------------

    def transition_state(
        self,
        task_id: str,
        target_state: ExecutionTaskState,
        *,
        detail: str = "",
    ) -> AgentExecutionRecord:
        """Validate and persist a state transition for an execution record."""
        record = self._require_execution(task_id)
        allowed = VALID_TASK_TRANSITIONS.get(record.state, frozenset())
        if target_state not in allowed:
            raise InvalidStateTransitionError(
                f"Cannot transition task '{task_id}' from '{record.state.value}' "
                f"to '{target_state.value}'."
            )
        now = datetime.now(UTC)
        updates: dict[str, Any] = {"state": target_state, "updated_at": now}
        if target_state == ExecutionTaskState.RUNNING and record.started_at is None:
            updates["started_at"] = now
        if target_state in TERMINAL_TASK_STATES:
            updates["completed_at"] = now
        updated = record.model_copy(update=updates)
        return self._save_execution(
            updated,
            event_type="task.state_changed",
            from_state=record.state,
            detail=detail,
        )

    def cancel_task(
        self,
        task_id: str,
        *,
        reason: str = "cancelled_by_operator",
        cascade_children: bool = True,
    ) -> list[AgentExecutionRecord]:
        """Cancel a task (cooperative if running) and optionally cascade to non-terminal children."""
        record = self._require_execution(task_id)
        cancelled: list[AgentExecutionRecord] = []

        cancel_evt = self._cancel_events.get(task_id)
        if cancel_evt is not None:
            cancel_evt.set()

        if record.state not in TERMINAL_TASK_STATES:
            now = datetime.now(UTC)
            updated = record.model_copy(
                update={
                    "state": ExecutionTaskState.CANCELLED,
                    "cancel_requested": True,
                    "cancel_reason": reason,
                    "updated_at": now,
                    "completed_at": now,
                }
            )
            self._save_execution(
                updated,
                event_type="task.cancelled",
                from_state=record.state,
                detail=reason,
            )
            self.contract_engine.release_files(task_id)
            agent = self.get_agent(record.agent_id)
            if agent is not None and agent.active_task_id == task_id:
                self._save_agent(
                    agent.model_copy(
                        update={
                            "state": AgentRuntimeState.IDLE,
                            "active_task_id": None,
                            "updated_at": now,
                        }
                    )
                )
            cancelled.append(updated)
        else:
            cancelled.append(record)

        if cascade_children:
            for child_id in record.child_task_ids:
                child = self.get_execution(child_id)
                if child is not None and child.state not in TERMINAL_TASK_STATES:
                    cancelled.extend(
                        self.cancel_task(
                            child_id,
                            reason=f"parent_cancelled:{task_id}:{reason}",
                            cascade_children=True,
                        )
                    )

        return cancelled

    # ------------------------------------------------------------------
    # Standard Execution Runtime
    # ------------------------------------------------------------------

    def execute_task(
        self,
        task_id: str,
        *,
        handler: AgentTaskHandler | None = None,
        timeout_seconds: float | None = None,
        usage: ExecutionUsage | None = None,
        evidence_artifacts: list[str] | None = None,
        auto_retry: bool = False,
    ) -> AgentExecutionResult:
        """Execute a contracted task through the standard runtime with timeout, retry, and validation."""
        record = self._require_execution(task_id)
        resolved_handler = (
            handler or self._handlers.get(record.agent_id) or self._handlers.get(record.role.value)
        )
        if resolved_handler is None:
            raise KeyError(
                f"No execution handler provided or registered for agent '{record.agent_id}' "
                f"or role '{record.role.value}'."
            )

        while True:
            result = self._execute_single_attempt(
                task_id=task_id,
                handler=resolved_handler,
                timeout_seconds=timeout_seconds,
                usage=usage,
                evidence_artifacts=evidence_artifacts,
            )
            if (
                not auto_retry
                or result.success
                or result.retry_decision is None
                or result.retry_decision.outcome != RetryOutcome.RETRY
            ):
                return result
            # Transition FAILED -> READY before retrying
            current = self._require_execution(task_id)
            if current.state == ExecutionTaskState.FAILED:
                self.transition_state(
                    task_id,
                    ExecutionTaskState.READY,
                    detail=f"auto_retry_attempt_{current.attempt + 1}",
                )

    def _execute_single_attempt(
        self,
        *,
        task_id: str,
        handler: AgentTaskHandler,
        timeout_seconds: float | None,
        usage: ExecutionUsage | None,
        evidence_artifacts: list[str] | None,
    ) -> AgentExecutionResult:
        record = self._require_execution(task_id)

        # Handle pre-cancelled or terminal states cleanly
        if record.state == ExecutionTaskState.CANCELLED or record.cancel_requested:
            err = normalize_execution_error(
                ExecutionCancelledError(record.cancel_reason or "Task was cancelled."),
                task_id=task_id,
                execution_id=record.execution_id,
            )
            return AgentExecutionResult(
                execution_id=record.execution_id,
                task_id=task_id,
                agent_id=record.agent_id,
                state=ExecutionTaskState.CANCELLED,
                success=False,
                error=err,
            )

        if record.state == ExecutionTaskState.COMPLETED:
            return AgentExecutionResult(
                execution_id=record.execution_id,
                task_id=task_id,
                agent_id=record.agent_id,
                state=ExecutionTaskState.COMPLETED,
                success=True,
                output_payload=record.output_payload,
                evidence_artifacts=record.evidence_artifacts,
                usage=record.usage,
                completed_at=record.completed_at or datetime.now(UTC),
            )

        if record.state == ExecutionTaskState.FAILED:
            record = self.transition_state(
                task_id, ExecutionTaskState.READY, detail="requeued_for_retry"
            )

        effective_timeout = (
            timeout_seconds if timeout_seconds is not None else record.timeout_seconds
        )
        now = datetime.now(UTC)
        attempt_number = record.attempt + 1

        # Enforce deadline before starting
        if now > record.deadline:
            return self._record_execution_failure(
                record=record,
                exc=ScopeViolationError(f"Task '{task_id}' deadline has already passed."),
                elapsed=0.0,
                usage=usage,
            )

        # Persist RUNNING state and update agent instance
        running_record = record.model_copy(
            update={
                "state": ExecutionTaskState.RUNNING,
                "attempt": attempt_number,
                "started_at": record.started_at or now,
                "updated_at": now,
            }
        )
        self._save_execution(
            running_record,
            event_type="task.started",
            from_state=record.state,
            detail=f"attempt={attempt_number} timeout={effective_timeout}s",
        )

        agent = self.get_agent(record.agent_id)
        if agent is not None:
            self._save_agent(
                agent.model_copy(
                    update={
                        "state": AgentRuntimeState.RUNNING,
                        "active_task_id": task_id,
                        "updated_at": now,
                    }
                )
            )

        cancel_event = threading.Event()
        self._cancel_events[task_id] = cancel_event
        start_mono = time.monotonic()

        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(_invoke_handler, handler, running_record, cancel_event)
            try:
                raw_output = future.result(timeout=effective_timeout)
            except FuturesTimeoutError:
                cancel_event.set()
                executor.shutdown(wait=False, cancel_futures=True)
                elapsed = round(time.monotonic() - start_mono, 4)
                return self._record_execution_failure(
                    record=running_record,
                    exc=ExecutionTimeoutError(
                        f"Task '{task_id}' exceeded timeout of {effective_timeout}s."
                    ),
                    elapsed=elapsed,
                    usage=usage,
                )
            except Exception as exc:
                elapsed = round(time.monotonic() - start_mono, 4)
                return self._record_execution_failure(
                    record=running_record,
                    exc=exc,
                    elapsed=elapsed,
                    usage=usage,
                )
            else:
                executor.shutdown(wait=True)
        finally:
            self._cancel_events.pop(task_id, None)

        elapsed = round(time.monotonic() - start_mono, 4)

        # Re-check cancellation requested while handler was in flight
        latest = self._require_execution(task_id)
        if latest.state == ExecutionTaskState.CANCELLED or cancel_event.is_set():
            err = normalize_execution_error(
                ExecutionCancelledError(latest.cancel_reason or "Task cancelled during execution."),
                task_id=task_id,
                execution_id=running_record.execution_id,
            )
            return AgentExecutionResult(
                execution_id=running_record.execution_id,
                task_id=task_id,
                agent_id=running_record.agent_id,
                state=ExecutionTaskState.CANCELLED,
                success=False,
                error=err,
                duration_seconds=elapsed,
            )

        effective_usage = (
            usage.model_copy(update={"elapsed_seconds": max(usage.elapsed_seconds, elapsed)})
            if usage is not None
            else ExecutionUsage(steps_taken=1, elapsed_seconds=elapsed)
        )

        # Validate structured output, budget, deadline, and required evidence via AgentContractEngine
        try:
            completed_contract = self.contract_engine.complete_task(
                task_id,
                output_payload=raw_output,
                usage=effective_usage,
                evidence_artifacts=evidence_artifacts,
            )
            self._save_contract(completed_contract)
        except Exception as exc:
            return self._record_execution_failure(
                record=running_record,
                exc=exc,
                elapsed=elapsed,
                usage=effective_usage,
            )

        finished_at = datetime.now(UTC)
        completed_record = running_record.model_copy(
            update={
                "state": ExecutionTaskState.COMPLETED,
                "output_payload": dict(raw_output),
                "evidence_artifacts": list(evidence_artifacts or []),
                "usage": effective_usage,
                "last_error": None,
                "updated_at": finished_at,
                "completed_at": finished_at,
            }
        )
        self._save_execution(
            completed_record,
            event_type="task.completed",
            from_state=ExecutionTaskState.RUNNING,
            detail=f"duration={elapsed}s",
        )

        agent = self.get_agent(running_record.agent_id)
        if agent is not None:
            self._save_agent(
                agent.model_copy(
                    update={
                        "state": AgentRuntimeState.IDLE,
                        "active_task_id": None,
                        "total_tasks_executed": agent.total_tasks_executed + 1,
                        "updated_at": finished_at,
                    }
                )
            )

        return AgentExecutionResult(
            execution_id=completed_record.execution_id,
            task_id=task_id,
            agent_id=completed_record.agent_id,
            state=ExecutionTaskState.COMPLETED,
            success=True,
            output_payload=dict(raw_output),
            evidence_artifacts=list(evidence_artifacts or []),
            usage=effective_usage,
            duration_seconds=elapsed,
            completed_at=finished_at,
        )

    def _record_execution_failure(
        self,
        *,
        record: AgentExecutionRecord,
        exc: BaseException,
        elapsed: float,
        usage: ExecutionUsage | None,
    ) -> AgentExecutionResult:
        normalized = normalize_execution_error(
            exc,
            task_id=record.task_id,
            execution_id=record.execution_id,
        )
        decision: RetryDecision | None = None
        if self.contract_engine.get_contract(record.task_id) is not None:
            decision = self.contract_engine.evaluate_failure(
                record.task_id,
                error_category=normalized.category,
                error_message=normalized.message,
            )
            contract = self.contract_engine.get_contract(record.task_id)
            if contract is not None:
                self._save_contract(contract)

        now = datetime.now(UTC)
        target_state = (
            ExecutionTaskState.CANCELLED
            if isinstance(exc, ExecutionCancelledError)
            else ExecutionTaskState.FAILED
        )
        updated_history = (
            [*record.retry_history, decision]
            if decision is not None
            else list(record.retry_history)
        )
        effective_usage = usage or record.usage
        failed_record = record.model_copy(
            update={
                "state": target_state,
                "last_error": normalized,
                "retry_history": updated_history,
                "usage": effective_usage,
                "updated_at": now,
                "completed_at": now if target_state == ExecutionTaskState.CANCELLED else None,
            }
        )
        self._save_execution(
            failed_record,
            event_type="task.failed"
            if target_state == ExecutionTaskState.FAILED
            else "task.cancelled",
            from_state=record.state,
            detail=f"{normalized.error_code}: {normalized.message}",
        )

        agent = self.get_agent(record.agent_id)
        if agent is not None:
            self._save_agent(
                agent.model_copy(
                    update={
                        "state": AgentRuntimeState.IDLE,
                        "active_task_id": None,
                        "total_failures": agent.total_failures + 1,
                        "updated_at": now,
                    }
                )
            )

        return AgentExecutionResult(
            execution_id=record.execution_id,
            task_id=record.task_id,
            agent_id=record.agent_id,
            state=target_state,
            success=False,
            usage=effective_usage,
            error=normalized,
            retry_decision=decision,
            duration_seconds=elapsed,
            completed_at=now,
        )

    # ------------------------------------------------------------------
    # Crash / Interrupted Task Recovery
    # ------------------------------------------------------------------

    def recover_interrupted_tasks(
        self,
        *,
        strategy: Literal["requeue", "fail"] = "requeue",
        now: datetime | None = None,
    ) -> list[AgentExecutionRecord]:
        """Recover tasks left in RUNNING state after an unexpected crash or restart."""
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)

        interrupted = self.list_executions(state=ExecutionTaskState.RUNNING)
        recovered: list[AgentExecutionRecord] = []

        for record in interrupted:
            can_requeue = (
                strategy == "requeue"
                and record.recoverable
                and record.attempt <= record.max_retries
                and current < record.deadline
            )
            interrupted_err = NormalizedExecutionError(
                error_code="INTERRUPTED_EXECUTION",
                category="transient_error",
                message="Task was interrupted while in RUNNING state prior to recovery.",
                retryable=can_requeue,
                exception_type="InterruptedError",
                details={"previous_attempt": record.attempt, "strategy": strategy},
                occurred_at=current,
            )
            if can_requeue:
                updated = record.model_copy(
                    update={
                        "state": ExecutionTaskState.READY,
                        "last_error": interrupted_err,
                        "updated_at": current,
                    }
                )
                self._save_execution(
                    updated,
                    event_type="task.recovered",
                    from_state=ExecutionTaskState.RUNNING,
                    detail="requeued_after_interruption",
                )
            else:
                updated = record.model_copy(
                    update={
                        "state": ExecutionTaskState.FAILED,
                        "last_error": interrupted_err,
                        "updated_at": current,
                    }
                )
                self._save_execution(
                    updated,
                    event_type="task.recovery_failed",
                    from_state=ExecutionTaskState.RUNNING,
                    detail=f"marked_failed strategy={strategy}",
                )

            agent = self.get_agent(record.agent_id)
            if agent is not None and agent.active_task_id == record.task_id:
                self._save_agent(
                    agent.model_copy(
                        update={
                            "state": AgentRuntimeState.IDLE,
                            "active_task_id": None,
                            "updated_at": current,
                        }
                    )
                )
            recovered.append(updated)

        return recovered

    # ------------------------------------------------------------------
    # Integration with Existing UnifiedMDSWorkflowEngine
    # ------------------------------------------------------------------

    def bind_mds_stage_executor(
        self,
        *,
        agent_id: str,
        role: AgentRole,
        handler: AgentTaskHandler,
        output_schema: TypedContractSchema | None = None,
        timeout_seconds: float = 60.0,
        auto_retry: bool = False,
    ) -> Callable[[DurableWorkflowJob], dict[str, Any]]:
        """Create an MDS stage executor backed by AgentLifecycleManager (no duplicate engine)."""
        mds_input_schema = TypedContractSchema(
            schema_name="mds_stage_input",
            fields=[
                TypedFieldSpec(name="project_id", field_type=FieldType.STRING, required=True),
                TypedFieldSpec(name="stage", field_type=FieldType.STRING, required=True),
                TypedFieldSpec(name="attempt", field_type=FieldType.INTEGER, required=True),
            ],
            strict=False,
        )
        effective_output_schema = output_schema or TypedContractSchema(
            schema_name="mds_stage_output",
            fields=[
                TypedFieldSpec(name="status", field_type=FieldType.STRING, required=True),
                TypedFieldSpec(name="summary", field_type=FieldType.STRING, required=True),
            ],
            strict=False,
        )

        def _stage_executor(job: DurableWorkflowJob) -> dict[str, Any]:
            task_id = f"mds-{job.project_id}-{job.stage.value.lower()}-a{job.attempt}"
            if self.get_execution(task_id) is None:
                self.assign_task(
                    task_id=task_id,
                    agent_id=agent_id,
                    role=role,
                    title=f"MDS {job.stage.value} for {job.project_id}",
                    objective=f"Execute MDS workflow stage {job.stage.value} for project {job.project_id}.",
                    input_schema=mds_input_schema,
                    input_payload={
                        "project_id": job.project_id,
                        "stage": job.stage.value,
                        "attempt": job.attempt,
                    },
                    output_schema=effective_output_schema,
                    deadline=datetime.now(UTC) + timedelta(seconds=max(timeout_seconds * 2, 60.0)),
                    timeout_seconds=timeout_seconds,
                    workflow_id=job.project_id,
                    mds_stage=job.stage,
                )
            result = self.execute_task(
                task_id,
                handler=handler,
                timeout_seconds=timeout_seconds,
                auto_retry=auto_retry,
            )
            if not result.success:
                err_msg = (
                    result.error.message if result.error else "Unknown agent execution failure"
                )
                err_code = result.error.error_code if result.error else "AGENT_EXECUTION_ERROR"
                raise RuntimeError(f"[{err_code}] {err_msg}")
            return {
                **(result.output_payload or {}),
                "execution_id": result.execution_id,
                "task_id": result.task_id,
                "agent_id": result.agent_id,
            }

        return _stage_executor

    def execute_mds_stage(
        self,
        mds_engine: UnifiedMDSWorkflowEngine,
        project_id: str,
        *,
        agent_id: str,
        role: AgentRole,
        handler: AgentTaskHandler,
        output_schema: TypedContractSchema | None = None,
        timeout_seconds: float = 60.0,
        cost_usd: float = 0.0,
        auto_retry: bool = False,
    ) -> tuple[DurableWorkflowJob, dict[str, Any], ExecutionReference]:
        """Run the current stage of an existing MDS workflow job through a specialist agent."""
        job = mds_engine.get_job(project_id)
        stage_executor = self.bind_mds_stage_executor(
            agent_id=agent_id,
            role=role,
            handler=handler,
            output_schema=output_schema,
            timeout_seconds=timeout_seconds,
            auto_retry=auto_retry,
        )
        updated_job, output = mds_engine.execute_stage(
            project_id,
            executors={job.stage: stage_executor},
            cost_usd=cost_usd,
        )
        ref = self.get_execution_reference(output["task_id"])
        assert ref is not None
        return updated_job, output, ref

    def _require_execution(self, task_id: str) -> AgentExecutionRecord:
        record = self.get_execution(task_id)
        if record is None:
            raise KeyError(f"Execution record for task '{task_id}' not found.")
        return record


__all__ = [
    "L3_VERIFIED_CAPABILITIES",
    "AgentLifecycleManager",
    "AgentTaskHandler",
    "ExecutionCancelledError",
    "ExecutionTimeoutError",
    "InvalidStateTransitionError",
    "normalize_execution_error",
]
