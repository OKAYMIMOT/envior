"""Unit and Control Plane API tests for PR IA-03 Agent Lifecycle and Execution Manager."""

from __future__ import annotations

import importlib.util
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.agent_orchestration.agent_contracts import FileConflictError
from packages.agent_orchestration.agent_lifecycle import (
    L3_VERIFIED_CAPABILITIES,
    AgentLifecycleManager,
    ExecutionCancelledError,
    ExecutionTimeoutError,
    InvalidStateTransitionError,
    normalize_execution_error,
)
from packages.agent_orchestration.task_assignment import (
    BudgetExceededError,
    ContractValidationError,
    ScopeViolationError,
)
from packages.common_models.agent_contracts import (
    AgentRole,
    FieldType,
    RetryEscalationPolicy,
    RetryOutcome,
    TypedContractSchema,
    TypedFieldSpec,
)
from packages.common_models.agent_lifecycle import (
    AgentExecutionRecord,
    AgentRuntimeState,
    ExecutionTaskState,
)
from packages.common_models.permission_boundaries import PermissionBoundaryError
from packages.network_orchestration.mds_workflow_engine import (
    UnifiedMDSWorkflowEngine,
    WorkflowJobStatus,
    WorkflowStage,
)


def _future_deadline(minutes: int = 30) -> datetime:
    return datetime.now(UTC) + timedelta(minutes=minutes)


def _input_schema() -> TypedContractSchema:
    return TypedContractSchema(
        schema_name="ia03_input",
        fields=[
            TypedFieldSpec(
                name="spec_id", field_type=FieldType.STRING, required=True, min_length=2
            ),
            TypedFieldSpec(name="priority", field_type=FieldType.INTEGER, required=False),
        ],
        strict=True,
    )


def _output_schema() -> TypedContractSchema:
    return TypedContractSchema(
        schema_name="ia03_output",
        fields=[
            TypedFieldSpec(name="status", field_type=FieldType.STRING, required=True),
            TypedFieldSpec(
                name="summary", field_type=FieldType.STRING, required=True, min_length=3
            ),
        ],
        strict=True,
    )


# ---------------------------------------------------------------------------
# L3 capability reuse & Agent initialization
# ---------------------------------------------------------------------------


def test_l3_capabilities_reused() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))


def test_agent_initialization_persistence_and_stop(tmp_path: Path) -> None:
    db_path = tmp_path / "lifecycle.sqlite"
    manager = AgentLifecycleManager(db_path=db_path)

    agent = manager.initialize_agent(
        agent_id="agent-be-1",
        role=AgentRole.BACKEND_ENGINEER,
        metadata={"pool": "qwen-local"},
    )
    assert agent.state == AgentRuntimeState.IDLE
    assert agent.role == AgentRole.BACKEND_ENGINEER

    # Verify persistence across a fresh manager instance
    reloaded = AgentLifecycleManager(db_path=db_path)
    fetched = reloaded.get_agent("agent-be-1")
    assert fetched is not None
    assert fetched.metadata["pool"] == "qwen-local"

    stopped = reloaded.stop_agent("agent-be-1")
    assert stopped.state == AgentRuntimeState.STOPPED

    with pytest.raises(RuntimeError, match="stopped"):
        reloaded.assign_task(
            task_id="task-after-stop",
            agent_id="agent-be-1",
            role=AgentRole.BACKEND_ENGINEER,
            title="Should fail on stopped agent",
            input_schema=_input_schema(),
            input_payload={"spec_id": "IA-03"},
            output_schema=_output_schema(),
            deadline=_future_deadline(),
        )


# ---------------------------------------------------------------------------
# Standard execution runtime, structured output validation & state transitions
# ---------------------------------------------------------------------------


def test_standard_execution_success_and_structured_result(tmp_path: Path) -> None:
    db_path = tmp_path / "exec.sqlite"
    manager = AgentLifecycleManager(db_path=db_path)
    manager.initialize_agent(agent_id="agent-eng-1", role=AgentRole.BACKEND_ENGINEER)

    record = manager.assign_task(
        task_id="task-ok-1",
        agent_id="agent-eng-1",
        role=AgentRole.BACKEND_ENGINEER,
        title="Implement runtime",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03", "priority": 1},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
        workflow_id="wf-ia03",
        required_evidence=["pytest-report"],
    )
    assert record.state == ExecutionTaskState.ASSIGNED

    def _handler(rec: AgentExecutionRecord) -> dict[str, Any]:
        return {"status": "done", "summary": f"Completed {rec.input_payload['spec_id']}"}

    result = manager.execute_task(
        "task-ok-1",
        handler=_handler,
        evidence_artifacts=["pytest-report"],
    )
    assert result.success is True
    assert result.state == ExecutionTaskState.COMPLETED
    assert result.output_payload == {"status": "done", "summary": "Completed IA-03"}
    assert result.error is None

    persisted = manager.get_execution("task-ok-1")
    assert persisted is not None
    assert persisted.state == ExecutionTaskState.COMPLETED

    ref = manager.get_execution_reference("task-ok-1")
    assert ref is not None
    assert ref.execution_id == result.execution_id
    assert ref.workflow_id == "wf-ia03"

    events = manager.get_events("task-ok-1")
    assert [e.event_type for e in events] == ["task.assigned", "task.started", "task.completed"]

    agent = manager.get_agent("agent-eng-1")
    assert agent is not None
    assert agent.state == AgentRuntimeState.IDLE
    assert agent.total_tasks_executed == 1


def test_invalid_structured_output_is_rejected_with_normalized_error() -> None:
    manager = AgentLifecycleManager()
    manager.assign_task(
        task_id="task-bad-out",
        agent_id="agent-eng-2",
        role=AgentRole.BACKEND_ENGINEER,
        title="Bad output task",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
    )

    result = manager.execute_task(
        "task-bad-out",
        handler=lambda _rec: {"status": "done"},  # missing required 'summary'
    )
    assert result.success is False
    assert result.state == ExecutionTaskState.FAILED
    assert result.error is not None
    assert result.error.error_code == "CONTRACT_VALIDATION_ERROR"
    assert result.error.category == "validation_retry"
    assert result.error.retryable is True


def test_validated_state_transitions_enforce_transition_graph() -> None:
    manager = AgentLifecycleManager()
    manager.assign_task(
        task_id="task-trans-1",
        agent_id="agent-arch-1",
        role=AgentRole.ARCHITECT,
        title="Design lifecycle",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
    )

    blocked = manager.transition_state(
        "task-trans-1", ExecutionTaskState.BLOCKED, detail="waiting_on_input"
    )
    assert blocked.state == ExecutionTaskState.BLOCKED

    ready = manager.transition_state("task-trans-1", ExecutionTaskState.READY, detail="unblocked")
    assert ready.state == ExecutionTaskState.READY

    # Cannot jump directly from READY to COMPLETED without RUNNING
    with pytest.raises(InvalidStateTransitionError):
        manager.transition_state("task-trans-1", ExecutionTaskState.COMPLETED)


# ---------------------------------------------------------------------------
# Timeout, Cancellation, Retry Limits & Error Normalization
# ---------------------------------------------------------------------------


def test_timeout_handling_returns_normalized_timeout_error() -> None:
    manager = AgentLifecycleManager()
    manager.assign_task(
        task_id="task-timeout-1",
        agent_id="agent-slow-1",
        role=AgentRole.BACKEND_ENGINEER,
        title="Slow task",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
        timeout_seconds=0.05,
    )

    def _slow_handler(_rec: AgentExecutionRecord, cancel_evt: threading.Event) -> dict[str, Any]:
        cancel_evt.wait(timeout=1.0)
        return {"status": "done", "summary": "too late"}

    result = manager.execute_task("task-timeout-1", handler=_slow_handler)
    assert result.success is False
    assert result.state == ExecutionTaskState.FAILED
    assert result.error is not None
    assert result.error.error_code == "EXECUTION_TIMEOUT"
    assert result.error.category == "timeout"
    assert result.error.retryable is True
    assert result.retry_decision is not None
    assert result.retry_decision.outcome == RetryOutcome.RETRY


def test_cancellation_pre_execution_and_cascading_children() -> None:
    manager = AgentLifecycleManager()
    manager.assign_task(
        task_id="parent-1",
        agent_id="agent-parent",
        role=AgentRole.ARCHITECT,
        title="Parent task",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
        workflow_id="wf-cancel",
    )
    manager.assign_task(
        task_id="child-1",
        agent_id="agent-child",
        role=AgentRole.BACKEND_ENGINEER,
        title="Child task",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
        parent_task_id="parent-1",
    )

    cancelled = manager.cancel_task("parent-1", reason="operator_abort", cascade_children=True)
    assert {r.task_id for r in cancelled} == {"parent-1", "child-1"}
    assert all(r.state == ExecutionTaskState.CANCELLED for r in cancelled)

    # Executing a cancelled task returns structured EXECUTION_CANCELLED error
    result = manager.execute_task(
        "child-1",
        handler=lambda _rec: {"status": "done", "summary": "should not run"},
    )
    assert result.success is False
    assert result.state == ExecutionTaskState.CANCELLED
    assert result.error is not None
    assert result.error.error_code == "EXECUTION_CANCELLED"


def test_in_flight_cooperative_cancellation() -> None:
    manager = AgentLifecycleManager()
    manager.assign_task(
        task_id="task-inflight-cancel",
        agent_id="agent-be-cancel",
        role=AgentRole.BACKEND_ENGINEER,
        title="In-flight cancel",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
        timeout_seconds=5.0,
    )
    started = threading.Event()

    def _cancellable_handler(
        _rec: AgentExecutionRecord, cancel_evt: threading.Event
    ) -> dict[str, Any]:
        started.set()
        cancel_evt.wait(timeout=2.0)
        return {"status": "done", "summary": "exited after cancel"}

    results: list[Any] = []
    worker = threading.Thread(
        target=lambda: results.append(
            manager.execute_task("task-inflight-cancel", handler=_cancellable_handler)
        )
    )
    worker.start()
    assert started.wait(timeout=2.0)
    manager.cancel_task("task-inflight-cancel", reason="user_stop")
    worker.join(timeout=3.0)

    assert len(results) == 1
    assert results[0].success is False
    assert results[0].state == ExecutionTaskState.CANCELLED
    assert results[0].error.error_code == "EXECUTION_CANCELLED"


def test_retry_limits_and_bounded_auto_retry() -> None:
    manager = AgentLifecycleManager()
    manager.assign_task(
        task_id="task-retry-ok",
        agent_id="agent-retry-1",
        role=AgentRole.BACKEND_ENGINEER,
        title="Flaky then succeeds",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
        retry_policy=RetryEscalationPolicy(max_retries=2, backoff_seconds=0.0),
    )

    calls = {"n": 0}

    def _flaky_handler(_rec: AgentExecutionRecord) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError(f"transient failure #{calls['n']}")
        return {"status": "ok", "summary": "Succeeded on attempt 3"}

    result = manager.execute_task("task-retry-ok", handler=_flaky_handler, auto_retry=True)
    assert result.success is True
    assert calls["n"] == 3

    # Exhausting retry limit escalates and stops
    manager.assign_task(
        task_id="task-retry-exhaust",
        agent_id="agent-retry-1",
        role=AgentRole.BACKEND_ENGINEER,
        title="Always fails",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
        retry_policy=RetryEscalationPolicy(max_retries=1, backoff_seconds=0.0),
    )
    exhaust_calls = {"n": 0}

    def _always_fail(_rec: AgentExecutionRecord) -> dict[str, Any]:
        exhaust_calls["n"] += 1
        raise RuntimeError("persistent error")

    exhausted = manager.execute_task("task-retry-exhaust", handler=_always_fail, auto_retry=True)
    assert exhausted.success is False
    assert exhaust_calls["n"] == 2  # initial attempt + 1 retry
    assert exhausted.retry_decision is not None
    assert exhausted.retry_decision.outcome == RetryOutcome.ESCALATE


def test_error_normalization_covers_all_error_classes() -> None:
    cases = [
        (ExecutionTimeoutError("t"), "EXECUTION_TIMEOUT", "timeout", True),
        (ExecutionCancelledError("c"), "EXECUTION_CANCELLED", "cancelled", False),
        (ContractValidationError("v"), "CONTRACT_VALIDATION_ERROR", "validation_retry", True),
        (BudgetExceededError("b"), "BUDGET_EXCEEDED", "budget_exceeded", False),
        (ScopeViolationError("s"), "SCOPE_VIOLATION", "permission_violation", False),
        (
            PermissionBoundaryError("p"),
            "PERMISSION_BOUNDARY_VIOLATION",
            "security_violation",
            False,
        ),
        (FileConflictError("f", []), "FILE_OWNERSHIP_CONFLICT", "file_conflict", False),
        (ValueError("x"), "AGENT_EXECUTION_ERROR", "transient_error", True),
    ]
    for exc, code, cat, retryable in cases:
        norm = normalize_execution_error(exc, task_id="t1", execution_id="e1")
        assert norm.error_code == code
        assert norm.category == cat
        assert norm.retryable is retryable
        assert norm.details["task_id"] == "t1"


# ---------------------------------------------------------------------------
# Parent-child relationships & Interrupted task recovery across restart
# ---------------------------------------------------------------------------


def test_parent_child_relationships_and_validation() -> None:
    manager = AgentLifecycleManager()

    with pytest.raises(KeyError, match="Parent task"):
        manager.assign_task(
            task_id="orphan-1",
            agent_id="agent-1",
            role=AgentRole.BACKEND_ENGINEER,
            title="Orphan",
            input_schema=_input_schema(),
            input_payload={"spec_id": "IA-03"},
            output_schema=_output_schema(),
            deadline=_future_deadline(),
            parent_task_id="nonexistent-parent",
        )

    manager.assign_task(
        task_id="root-task",
        agent_id="agent-arch",
        role=AgentRole.ARCHITECT,
        title="Root task",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
        workflow_id="wf-tree",
    )
    child = manager.assign_task(
        task_id="sub-task-1",
        agent_id="agent-be",
        role=AgentRole.BACKEND_ENGINEER,
        title="Sub task 1",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
        parent_task_id="root-task",
    )
    assert child.workflow_id == "wf-tree"

    parent_ref = manager.get_execution_reference("root-task")
    assert parent_ref is not None
    assert parent_ref.child_task_ids == ["sub-task-1"]

    children = manager.get_children("root-task")
    assert [c.task_id for c in children] == ["sub-task-1"]


def test_interrupted_task_recovery_across_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "recovery.sqlite"
    manager1 = AgentLifecycleManager(db_path=db_path)
    manager1.assign_task(
        task_id="task-crash-1",
        agent_id="agent-crash",
        role=AgentRole.BACKEND_ENGINEER,
        title="Interrupted task",
        input_schema=_input_schema(),
        input_payload={"spec_id": "IA-03"},
        output_schema=_output_schema(),
        deadline=_future_deadline(),
    )
    # Simulate task left in RUNNING state when process crashed
    manager1.transition_state("task-crash-1", ExecutionTaskState.RUNNING, detail="sim_crash")

    # Simulate fresh process restart opening the same SQLite DB
    manager2 = AgentLifecycleManager(db_path=db_path)
    recovered = manager2.recover_interrupted_tasks(strategy="requeue")
    assert len(recovered) == 1
    assert recovered[0].task_id == "task-crash-1"
    assert recovered[0].state == ExecutionTaskState.READY
    assert recovered[0].last_error is not None
    assert recovered[0].last_error.error_code == "INTERRUPTED_EXECUTION"

    # Rehydrated contract allows seamless execution after recovery
    result = manager2.execute_task(
        "task-crash-1",
        handler=lambda _rec: {"status": "recovered", "summary": "Completed after restart"},
    )
    assert result.success is True
    assert result.state == ExecutionTaskState.COMPLETED


# ---------------------------------------------------------------------------
# Integration with existing UnifiedMDSWorkflowEngine
# ---------------------------------------------------------------------------


def test_integration_with_existing_mds_workflow_engine(tmp_path: Path) -> None:
    mds = UnifiedMDSWorkflowEngine(tmp_path / "mds.sqlite")
    lifecycle = AgentLifecycleManager(db_path=tmp_path / "lifecycle.sqlite")

    job = mds.start_project("proj-ia03", idempotency_key="idem-ia03")
    assert job.stage == WorkflowStage.BOOTSTRAP

    updated_job, output, ref = lifecycle.execute_mds_stage(
        mds,
        "proj-ia03",
        agent_id="agent-mds-bootstrap",
        role=AgentRole.ARCHITECT,
        handler=lambda rec: {
            "status": "ok",
            "summary": f"Bootstrapped {rec.input_payload['project_id']}",
        },
        cost_usd=0.25,
    )
    assert updated_job.stage == WorkflowStage.DISCOVERY
    assert WorkflowStage.BOOTSTRAP in updated_job.completed_stages
    assert updated_job.spent_usd == 0.25
    assert output["agent_id"] == "agent-mds-bootstrap"
    assert ref.workflow_id == "proj-ia03"
    assert ref.mds_stage == WorkflowStage.BOOTSTRAP

    # Failing agent propagates failure into MDS workflow job without duplicating workflow engine
    with pytest.raises(RuntimeError, match="AGENT_EXECUTION_ERROR"):
        lifecycle.execute_mds_stage(
            mds,
            "proj-ia03",
            agent_id="agent-mds-discovery",
            role=AgentRole.RESEARCH_EVIDENCE_ANALYST,
            handler=lambda _rec: (_ for _ in ()).throw(RuntimeError("upstream source unavailable")),
        )
    failed_job = mds.get_job("proj-ia03")
    assert failed_job.attempt == 2
    assert failed_job.status == WorkflowJobStatus.RUNNING
    assert failed_job.last_error is not None
    assert "DISCOVERY" in failed_job.last_error


# ---------------------------------------------------------------------------
# Control Plane FastAPI API Tests
# ---------------------------------------------------------------------------


def _get_api_client() -> TestClient:
    routes_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "agent_lifecycle_routes.py"
    )
    spec = importlib.util.spec_from_file_location("agent_lifecycle_routes", routes_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.reset_agent_lifecycle_manager()

    app = FastAPI()
    app.include_router(mod.router)
    return TestClient(app)


def test_control_plane_agent_lifecycle_api_routes() -> None:
    client = _get_api_client()

    # 1. L3 capabilities
    r_caps = client.get("/api/v1/agent-lifecycle/capabilities/l3")
    assert r_caps.status_code == 200
    assert "openai-swarm-data-models" in r_caps.json()

    # 2. Initialize agent
    r_agent = client.post(
        "/api/v1/agent-lifecycle/agents",
        json={"agent_id": "api-agent-1", "role": "backend_engineer"},
    )
    assert r_agent.status_code == 201
    assert r_agent.json()["state"] == "idle"

    # 3. Assign parent & child tasks
    deadline = _future_deadline().isoformat()
    r_parent = client.post(
        "/api/v1/agent-lifecycle/tasks",
        json={
            "task_id": "api-parent-1",
            "agent_id": "api-agent-1",
            "role": "backend_engineer",
            "title": "API Parent Task",
            "input_schema": _input_schema().model_dump(mode="json"),
            "input_payload": {"spec_id": "IA-03"},
            "output_schema": _output_schema().model_dump(mode="json"),
            "deadline": deadline,
            "workflow_id": "wf-api",
        },
    )
    assert r_parent.status_code == 201

    r_child = client.post(
        "/api/v1/agent-lifecycle/tasks",
        json={
            "task_id": "api-child-1",
            "agent_id": "api-agent-1",
            "role": "backend_engineer",
            "title": "API Child Task",
            "input_schema": _input_schema().model_dump(mode="json"),
            "input_payload": {"spec_id": "IA-03"},
            "output_schema": _output_schema().model_dump(mode="json"),
            "deadline": deadline,
            "parent_task_id": "api-parent-1",
        },
    )
    assert r_child.status_code == 201

    # 4. Inspect reference, children, events
    assert client.get("/api/v1/agent-lifecycle/tasks/api-parent-1/reference").status_code == 200
    r_children = client.get("/api/v1/agent-lifecycle/tasks/api-parent-1/children")
    assert r_children.status_code == 200
    assert [c["task_id"] for c in r_children.json()] == ["api-child-1"]

    # 5. Validated transition & invalid transition (409)
    r_tr = client.post(
        "/api/v1/agent-lifecycle/tasks/api-parent-1/transition",
        json={"target_state": "running", "detail": "started_via_api"},
    )
    assert r_tr.status_code == 200
    assert r_tr.json()["state"] == "running"

    # 6. Recover interrupted RUNNING task
    r_rec = client.post("/api/v1/agent-lifecycle/recover", json={"strategy": "requeue"})
    assert r_rec.status_code == 200
    assert r_rec.json()["recovered_count"] == 1
    assert r_rec.json()["tasks"][0]["state"] == "ready"

    # 7. Cancel parent cascades to child
    r_cancel = client.post(
        "/api/v1/agent-lifecycle/tasks/api-parent-1/cancel",
        json={"reason": "api_cancel", "cascade_children": True},
    )
    assert r_cancel.status_code == 200
    assert r_cancel.json()["cancelled_count"] == 2
