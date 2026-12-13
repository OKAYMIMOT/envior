"""Unit tests for OperationalControlCenter (PR 17.8)."""

from pathlib import Path

import pytest

from packages.network_orchestration.approval_queue import (
    ActionCategory,
    ApprovalQueue,
    ApprovalStatus,
)
from packages.network_orchestration.master_orchestrator import (
    MasterOrchestrator,
    OrchestratorState,
    WorkflowDomain,
)
from packages.network_orchestration.operational_control_center import (
    ControlAction,
    ControlRole,
    OperationalControlCenter,
    PermissionDeniedError,
)


def _setup_center(tmp_path: Path):
    orch = MasterOrchestrator()
    queue = ApprovalQueue()
    center = OperationalControlCenter(
        orchestrator=orch,
        approval_queue=queue,
        actor_roles={
            "viewer-1": ControlRole.VIEWER,
            "op-1": ControlRole.OPERATOR,
            "approver-1": ControlRole.APPROVER,
            "admin-1": ControlRole.ADMIN,
        },
        storage_path=tmp_path / "control_audit.json",
    )
    return orch, queue, center


def test_pause_resume_and_cancel_affect_real_runs(tmp_path: Path):
    orch, _, center = _setup_center(tmp_path)
    orch.create_run("run-1", WorkflowDomain.ENGINEERING, "Test Run 1")
    orch.transition("run-1", OrchestratorState.RUNNING, actor="system")

    paused = center.pause("run-1", actor="op-1", reason="maintenance")
    assert paused.state == OrchestratorState.PAUSED
    assert orch.get_run("run-1").state == OrchestratorState.PAUSED

    resumed = center.resume("run-1", actor="op-1", reason="maintenance done")
    assert resumed.state == OrchestratorState.RUNNING
    assert orch.get_run("run-1").state == OrchestratorState.RUNNING

    cancelled = center.cancel("run-1", actor="op-1", reason="no longer needed")
    assert cancelled.state == OrchestratorState.CANCELLED
    assert orch.get_run("run-1").state == OrchestratorState.CANCELLED

    audit = center.get_audit_log(target_id="run-1")
    assert [e.action for e in audit] == [
        ControlAction.PAUSE,
        ControlAction.RESUME,
        ControlAction.CANCEL,
    ]
    assert all(e.outcome == "allowed" for e in audit)


def test_approve_and_reject_affect_queue_and_linked_runs(tmp_path: Path):
    orch, queue, center = _setup_center(tmp_path)

    orch.create_run("run-approve", WorkflowDomain.ENGINEERING, "Approve Run")
    orch.transition("run-approve", OrchestratorState.RUNNING, actor="system")
    orch.transition("run-approve", OrchestratorState.WAITING_APPROVAL, actor="system")
    req_a = queue.submit_request(
        investigation_id="run-approve",
        category=ActionCategory.SPENDING,
        estimated_cost_usd=10.0,
        action_name="deploy",
        action_payload={"env": "staging"},
        requester_id="agent-a",
        justification="Deploy to staging",
    )

    approved = center.approve(
        req_a.request_id,
        actor="approver-1",
        reason="looks good",
        run_id="run-approve",
    )
    assert approved.status == ApprovalStatus.APPROVED
    assert orch.get_run("run-approve").state == OrchestratorState.RUNNING

    orch.create_run("run-reject", WorkflowDomain.ENGINEERING, "Reject Run")
    orch.transition("run-reject", OrchestratorState.RUNNING, actor="system")
    orch.transition("run-reject", OrchestratorState.WAITING_APPROVAL, actor="system")
    req_r = queue.submit_request(
        investigation_id="run-reject",
        category=ActionCategory.SPENDING,
        estimated_cost_usd=10.0,
        action_name="deploy",
        action_payload={"env": "prod"},
        requester_id="agent-b",
        justification="Deploy to prod",
    )

    rejected = center.reject(
        req_r.request_id,
        actor="approver-1",
        reason="unsafe",
        run_id="run-reject",
    )
    assert rejected.status == ApprovalStatus.REJECTED
    assert orch.get_run("run-reject").state == OrchestratorState.CANCELLED


def test_emergency_stop_cancels_all_non_terminal_runs(tmp_path: Path):
    orch, _, center = _setup_center(tmp_path)

    orch.create_run("r-running", WorkflowDomain.ENGINEERING, "Running Job")
    orch.transition("r-running", OrchestratorState.RUNNING, actor="system")

    orch.create_run("r-paused", WorkflowDomain.ENGINEERING, "Paused Job")
    orch.transition("r-paused", OrchestratorState.PLANNING, actor="system")
    orch.transition("r-paused", OrchestratorState.PAUSED, actor="system")

    orch.create_run("r-done", WorkflowDomain.ENGINEERING, "Done Job")
    orch.transition("r-done", OrchestratorState.RUNNING, actor="system")
    orch.transition("r-done", OrchestratorState.COMPLETED, actor="system")

    stopped = center.emergency_stop(actor="admin-1", reason="incident")
    stopped_ids = {r.run_id for r in stopped}
    assert stopped_ids == {"r-running", "r-paused"}
    assert center.emergency_stopped is True
    assert orch.get_run("r-running").state == OrchestratorState.CANCELLED
    assert orch.get_run("r-paused").state == OrchestratorState.CANCELLED
    assert orch.get_run("r-done").state == OrchestratorState.COMPLETED


def test_permission_checks_and_denied_audit_persistence(tmp_path: Path):
    orch, queue, center = _setup_center(tmp_path)
    orch.create_run("run-perm", WorkflowDomain.ENGINEERING, "Perm Job")
    orch.transition("run-perm", OrchestratorState.RUNNING, actor="system")
    req = queue.submit_request(
        investigation_id="run-perm",
        category=ActionCategory.SPENDING,
        estimated_cost_usd=10.0,
        action_name="deploy",
        action_payload={},
        requester_id="agent-a",
        justification="Permission test",
    )

    with pytest.raises(PermissionDeniedError):
        center.pause("run-perm", actor="viewer-1")

    with pytest.raises(PermissionDeniedError):
        center.approve(req.request_id, actor="op-1")

    with pytest.raises(PermissionDeniedError):
        center.emergency_stop(actor="op-1")

    with pytest.raises(PermissionDeniedError):
        center.cancel("run-perm", actor="approver-1")

    denied_entries = [e for e in center.get_audit_log() if e.outcome == "denied"]
    assert len(denied_entries) == 4

    # Reload from disk and verify audit log persisted
    reloaded = OperationalControlCenter(
        orchestrator=orch,
        approval_queue=queue,
        storage_path=tmp_path / "control_audit.json",
    )
    assert len(reloaded.get_audit_log()) == 4
