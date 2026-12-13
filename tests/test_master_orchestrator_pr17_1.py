"""Unit tests for PR 17.1 — Master orchestrator."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.network_orchestration.master_orchestrator import (
    DuplicateWorkflowRunError,
    InvalidTransitionError,
    MasterOrchestrator,
    OrchestratorState,
    WorkflowDomain,
    WorkflowRunNotFoundError,
)


def test_create_and_list_runs() -> None:
    orchestrator = MasterOrchestrator()
    inv = orchestrator.create_run(
        run_id="run-inv-1",
        domain=WorkflowDomain.INVESTIGATION,
        title="Investigate capability gap",
        workflow_id="wf-1",
        metadata={"priority": "high"},
    )
    eng = orchestrator.create_run(
        run_id="run-eng-1",
        domain=WorkflowDomain.ENGINEERING,
        title="Build adapter",
    )

    assert inv.state == OrchestratorState.CREATED
    assert inv.workflow_id == "wf-1"
    assert inv.metadata == {"priority": "high"}
    assert eng.state == OrchestratorState.CREATED

    assert len(orchestrator.list_runs()) == 2
    assert [r.run_id for r in orchestrator.list_runs(domain=WorkflowDomain.INVESTIGATION)] == [
        "run-inv-1"
    ]
    assert [r.run_id for r in orchestrator.list_runs(state=OrchestratorState.CREATED)] == [
        "run-inv-1",
        "run-eng-1",
    ]


def test_duplicate_run_id_raises() -> None:
    orchestrator = MasterOrchestrator()
    orchestrator.create_run("dup-1", WorkflowDomain.ENGINEERING, "First")
    with pytest.raises(DuplicateWorkflowRunError):
        orchestrator.create_run("dup-1", WorkflowDomain.ENGINEERING, "Second")


def test_valid_transitions_and_audit_log() -> None:
    orchestrator = MasterOrchestrator()
    orchestrator.create_run("run-1", WorkflowDomain.ENGINEERING, "Build service")

    assert orchestrator.can_transition("run-1", OrchestratorState.PLANNING) is True
    assert orchestrator.can_transition("run-1", OrchestratorState.COMPLETED) is False

    orchestrator.transition(
        "run-1",
        OrchestratorState.PLANNING,
        actor="planner",
        reason="Start planning",
    )
    orchestrator.transition(
        "run-1",
        OrchestratorState.WAITING_APPROVAL,
        actor="planner",
        reason="Needs human sign-off",
    )
    orchestrator.transition(
        "run-1",
        OrchestratorState.RUNNING,
        actor="operator",
        reason="Approved",
        metadata={"ticket": "ENG-42"},
    )
    orchestrator.transition(
        "run-1",
        OrchestratorState.RECONCILING,
        actor="reconciler",
        reason="Merge specialist outputs",
    )
    run = orchestrator.transition(
        "run-1",
        OrchestratorState.COMPLETED,
        actor="system",
        reason="All checks passed",
    )

    assert run.state == OrchestratorState.COMPLETED
    log = orchestrator.get_audit_log("run-1")
    assert len(log) == 5
    assert [r.sequence for r in log] == [1, 2, 3, 4, 5]
    assert log[0].from_state == OrchestratorState.CREATED
    assert log[0].to_state == OrchestratorState.PLANNING
    assert log[2].metadata == {"ticket": "ENG-42"}
    assert log[-1].to_state == OrchestratorState.COMPLETED


def test_invalid_and_terminal_transitions_raise() -> None:
    orchestrator = MasterOrchestrator()
    orchestrator.create_run("run-2", WorkflowDomain.INVESTIGATION, "Analyze repo")

    with pytest.raises(InvalidTransitionError):
        orchestrator.transition("run-2", OrchestratorState.COMPLETED)

    orchestrator.transition("run-2", OrchestratorState.CANCELLED, actor="user", reason="Abort")
    with pytest.raises(InvalidTransitionError):
        orchestrator.transition("run-2", OrchestratorState.RUNNING)


def test_missing_run_raises() -> None:
    orchestrator = MasterOrchestrator()
    with pytest.raises(WorkflowRunNotFoundError):
        orchestrator.get_run("does-not-exist")
    with pytest.raises(WorkflowRunNotFoundError):
        orchestrator.transition("does-not-exist", OrchestratorState.RUNNING)


def test_durable_persistence_across_restarts(tmp_path: Path) -> None:
    store_file = tmp_path / "orchestrator_state.json"

    orch1 = MasterOrchestrator(storage_path=store_file)
    orch1.create_run("run-persist", WorkflowDomain.INVESTIGATION, "Durable run")
    orch1.transition("run-persist", OrchestratorState.PLANNING, actor="agent", reason="Init")
    orch1.transition("run-persist", OrchestratorState.PAUSED, actor="operator", reason="Hold")

    orch2 = MasterOrchestrator(storage_path=store_file)
    restored = orch2.get_run("run-persist")
    assert restored.state == OrchestratorState.PAUSED
    assert len(restored.audit_log) == 2
    assert restored.audit_log[1].reason == "Hold"

    orch2.transition("run-persist", OrchestratorState.RUNNING, actor="operator", reason="Resume")
    orch3 = MasterOrchestrator(storage_path=store_file)
    assert orch3.get_run("run-persist").state == OrchestratorState.RUNNING
    assert len(orch3.get_audit_log("run-persist")) == 3
