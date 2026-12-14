"""Unit tests for PR 17.3 — Bounded task assignment and scope enforcement."""

from datetime import UTC, datetime, timedelta

import pytest

from packages.agent_orchestration.task_assignment import (
    BudgetExceededError,
    ContractValidationError,
    ExecutionUsage,
    InputContract,
    OutputSchema,
    ScopeViolationError,
    TaskAssignmentManager,
    TaskBudget,
    TaskScope,
)


def _make_manager_and_assignment():
    manager = TaskAssignmentManager()
    now = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
    deadline = now + timedelta(minutes=30)
    assignment = manager.assign_task(
        task_id="task-17-3",
        worker_id="qwen-w3",
        title="Analyze repository module",
        input_contract=InputContract(required_fields=["repo_path", "target_module"]),
        input_payload={
            "repo_path": "/workspace/envior",
            "target_module": "packages/agent_orchestration",
        },
        budget=TaskBudget(
            max_tokens=10000, max_cost_usd=0.50, max_steps=20, max_duration_seconds=600.0
        ),
        deadline=deadline,
        output_schema=OutputSchema(required_fields=["summary", "findings"]),
        scope=TaskScope(
            allowed_actions=["read", "analyze"],
            allowed_tools=["read_file", "search_code"],
            allowed_resources=["packages/agent_orchestration/*"],
            allow_write=False,
            allow_network=False,
        ),
        assigned_at=now,
    )
    return manager, assignment, now


def test_assign_task_success():
    _, assignment, _ = _make_manager_and_assignment()
    assert assignment.task_id == "task-17-3"
    assert assignment.worker_id == "qwen-w3"
    assert assignment.status == "assigned"


def test_assign_task_rejects_missing_input_fields():
    manager = TaskAssignmentManager()
    now = datetime.now(UTC)
    with pytest.raises(ContractValidationError, match="missing required fields"):
        manager.assign_task(
            task_id="t1",
            worker_id="w1",
            title="Test",
            input_contract=InputContract(required_fields=["repo_path"]),
            input_payload={},
            budget=TaskBudget(
                max_tokens=100, max_cost_usd=0.1, max_steps=5, max_duration_seconds=60
            ),
            deadline=now + timedelta(minutes=5),
            output_schema=OutputSchema(required_fields=["result"]),
            scope=TaskScope(allowed_actions=["read"]),
            assigned_at=now,
        )


def test_assign_task_rejects_past_deadline():
    manager = TaskAssignmentManager()
    now = datetime.now(UTC)
    with pytest.raises(ContractValidationError, match="deadline"):
        manager.assign_task(
            task_id="t2",
            worker_id="w1",
            title="Test",
            input_contract=InputContract(required_fields=[]),
            input_payload={},
            budget=TaskBudget(
                max_tokens=100, max_cost_usd=0.1, max_steps=5, max_duration_seconds=60
            ),
            deadline=now - timedelta(seconds=1),
            output_schema=OutputSchema(required_fields=[]),
            scope=TaskScope(allowed_actions=["read"]),
            assigned_at=now,
        )


def test_authorize_action_allows_valid_scope():
    manager, assignment, now = _make_manager_and_assignment()
    assert manager.authorize_action(
        assignment,
        action="read",
        tool="read_file",
        resource="packages/agent_orchestration/task_assignment.py",
        is_write=False,
        uses_network=False,
        now=now + timedelta(minutes=5),
    )


def test_authorize_action_blocks_write_and_network():
    manager, assignment, now = _make_manager_and_assignment()
    with pytest.raises(ScopeViolationError, match="write"):
        manager.authorize_action(
            assignment, action="read", is_write=True, now=now + timedelta(minutes=1)
        )

    with pytest.raises(ScopeViolationError, match="network"):
        manager.authorize_action(
            assignment, action="read", uses_network=True, now=now + timedelta(minutes=1)
        )


def test_authorize_action_blocks_disallowed_action_tool_resource():
    manager, assignment, now = _make_manager_and_assignment()
    t = now + timedelta(minutes=1)

    with pytest.raises(ScopeViolationError, match="Action"):
        manager.authorize_action(assignment, action="delete", now=t)

    with pytest.raises(ScopeViolationError, match="Tool"):
        manager.authorize_action(assignment, action="read", tool="run_command", now=t)

    with pytest.raises(ScopeViolationError, match="Resource"):
        manager.authorize_action(assignment, action="read", resource="etc/passwd", now=t)


def test_authorize_action_blocks_expired_deadline():
    manager, assignment, now = _make_manager_and_assignment()
    with pytest.raises(ScopeViolationError, match="deadline"):
        manager.authorize_action(assignment, action="read", now=now + timedelta(minutes=31))


def test_check_budget_enforces_limits():
    manager, assignment, _ = _make_manager_and_assignment()
    assert manager.check_budget(
        assignment,
        ExecutionUsage(tokens_used=500, cost_usd=0.05, steps_taken=3, elapsed_seconds=12.0),
    )

    with pytest.raises(BudgetExceededError, match="max_tokens"):
        manager.check_budget(assignment, ExecutionUsage(tokens_used=10001))

    with pytest.raises(BudgetExceededError, match="max_cost_usd"):
        manager.check_budget(assignment, ExecutionUsage(cost_usd=0.51))

    with pytest.raises(BudgetExceededError, match="max_steps"):
        manager.check_budget(assignment, ExecutionUsage(steps_taken=21))

    with pytest.raises(BudgetExceededError, match="max_duration_seconds"):
        manager.check_budget(assignment, ExecutionUsage(elapsed_seconds=601.0))


def test_complete_task_validates_output_schema_and_completes():
    manager, assignment, now = _make_manager_and_assignment()
    usage = ExecutionUsage(tokens_used=1200, cost_usd=0.08, steps_taken=4, elapsed_seconds=25.0)

    with pytest.raises(ContractValidationError, match="Output payload"):
        manager.complete_task(
            assignment,
            output_payload={"summary": "Incomplete"},
            usage=usage,
            now=now + timedelta(minutes=5),
        )

    completed = manager.complete_task(
        assignment,
        output_payload={"summary": "Done", "findings": ["clean"]},
        usage=usage,
        now=now + timedelta(minutes=5),
    )
    assert completed.status == "completed"
