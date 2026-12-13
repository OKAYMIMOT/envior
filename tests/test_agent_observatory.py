"""Unit tests for PR 18.5 — Agent Observatory."""

import pytest

from packages.foundry_ui.agent_observatory import (
    AgentAssignment,
    AgentDecision,
    AgentObservatoryService,
    ApprovalState,
    AssignmentStatus,
    ToolCallRecord,
    ToolCallStatus,
)


def test_empty_observatory_has_no_fabricated_telemetry() -> None:
    service = AgentObservatoryService()
    snapshot = service.get_snapshot()

    assert snapshot.total_assignments == 0
    assert snapshot.active_count == 0
    assert snapshot.completed_count == 0
    assert snapshot.failed_count == 0
    assert snapshot.pending_approvals_count == 0
    assert snapshot.total_tool_calls == 0
    assert snapshot.total_errors == 0
    assert snapshot.assignments == []


def test_record_assignment_tool_calls_decisions_outputs_and_errors() -> None:
    service = AgentObservatoryService()
    assignment = AgentAssignment(
        assignment_id="asgn-1",
        agent_id="agent-coder-1",
        role="PR Builder",
        task_title="Implement Agent Observatory",
        status=AssignmentStatus.ACTIVE,
    )
    service.record_assignment(assignment)

    service.record_tool_call(
        "asgn-1",
        ToolCallRecord(
            call_id="tc-1",
            tool_name="run_command",
            arguments_summary="pytest tests/test_agent_observatory.py",
            status=ToolCallStatus.SUCCESS,
            output_summary="3 passed",
            duration_ms=120,
        ),
    )
    service.record_tool_call(
        "asgn-1",
        ToolCallRecord(
            call_id="tc-2",
            tool_name="read_file",
            arguments_summary="missing.py",
            status=ToolCallStatus.ERROR,
            error_message="FileNotFoundError: missing.py",
            duration_ms=5,
        ),
    )
    service.record_decision(
        "asgn-1",
        AgentDecision(
            decision_id="dec-1",
            summary="Use Pydantic models",
            rationale="Matches foundry_ui conventions",
            approval_state=ApprovalState.PENDING,
        ),
    )
    service.record_output("asgn-1", "packages/foundry_ui/agent_observatory.py")
    service.record_error("asgn-1", "Non-blocking lint warning")

    stored = service.get_assignment("asgn-1")
    assert stored is not None
    assert len(stored.tool_calls) == 2
    assert len(stored.decisions) == 1
    assert stored.outputs == ["packages/foundry_ui/agent_observatory.py"]
    assert stored.errors == ["FileNotFoundError: missing.py", "Non-blocking lint warning"]
    assert stored.approval_state == ApprovalState.PENDING

    snapshot = service.get_snapshot()
    assert snapshot.total_assignments == 1
    assert snapshot.active_count == 1
    assert snapshot.pending_approvals_count == 1
    assert snapshot.total_tool_calls == 2
    assert snapshot.total_errors == 2


def test_update_approval_state_and_filtering() -> None:
    service = AgentObservatoryService()
    service.record_assignment(
        AgentAssignment(
            assignment_id="asgn-1",
            agent_id="agent-1",
            role="Builder",
            task_title="Task 1",
            status=AssignmentStatus.COMPLETED,
            approval_state=ApprovalState.PENDING,
        )
    )
    service.record_decision(
        "asgn-1",
        AgentDecision(
            decision_id="dec-1",
            summary="Deploy to staging",
            approval_state=ApprovalState.PENDING,
        ),
    )
    service.record_assignment(
        AgentAssignment(
            assignment_id="asgn-2",
            agent_id="agent-2",
            role="Reviewer",
            task_title="Task 2",
            status=AssignmentStatus.FAILED,
            approval_state=ApprovalState.REJECTED,
        )
    )

    updated = service.update_approval_state(
        "asgn-1", ApprovalState.APPROVED, approved_by="miles"
    )
    assert updated.approval_state == ApprovalState.APPROVED
    assert updated.decisions[0].approval_state == ApprovalState.APPROVED
    assert updated.decisions[0].approved_by == "miles"

    failed_snapshot = service.get_snapshot(status_filter=AssignmentStatus.FAILED)
    assert len(failed_snapshot.assignments) == 1
    assert failed_snapshot.assignments[0].assignment_id == "asgn-2"
    assert failed_snapshot.total_assignments == 2

    approved_snapshot = service.get_snapshot(approval_filter=ApprovalState.APPROVED)
    assert len(approved_snapshot.assignments) == 1
    assert approved_snapshot.assignments[0].assignment_id == "asgn-1"


def test_missing_assignment_raises_key_error() -> None:
    service = AgentObservatoryService()
    with pytest.raises(KeyError, match="not found"):
        service.update_approval_state("unknown", ApprovalState.APPROVED)
