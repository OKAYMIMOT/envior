"""Unit tests for PR 10.1 — Investigation workflow engine."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from packages.network_orchestration import (
    StepStatus,
    SystemDescriptor,
    WorkflowCycleError,
    WorkflowEngine,
    WorkflowStatus,
    WorkflowStep,
    WorkflowStore,
    select_systems,
)


def test_workflow_graph_cycle_and_missing_dependency() -> None:
    engine = WorkflowEngine()
    with pytest.raises(WorkflowCycleError):
        engine.create_workflow(
            workflow_id="wf-cycle",
            investigation_id="inv-1",
            steps=[
                WorkflowStep(step_id="a", name="A", depends_on=["b"]),
                WorkflowStep(step_id="b", name="B", depends_on=["a"]),
            ],
        )

    with pytest.raises(WorkflowCycleError):
        engine.create_workflow(
            workflow_id="wf-missing",
            investigation_id="inv-1",
            steps=[WorkflowStep(step_id="a", name="A", depends_on=["nonexistent"])],
        )


def test_system_selection_by_requirements() -> None:
    systems = [
        SystemDescriptor(system_id="sys-a", capabilities=["literature", "synthesis"], priority=20),
        SystemDescriptor(
            system_id="sys-b", capabilities=["literature", "simulation", "synthesis"], priority=10
        ),
        SystemDescriptor(system_id="sys-c", capabilities=["engineering"], priority=5),
    ]
    selected = select_systems(["literature", "synthesis"], systems)
    assert selected == ["sys-b", "sys-a"]


def test_retries_and_failure() -> None:
    attempts = {"count": 0}

    def flaky_executor(_wf, step):
        attempts["count"] += 1
        if step.step_id == "step-1" and attempts["count"] < 2:
            raise RuntimeError("transient error")
        return {"ok": True}

    engine = WorkflowEngine(executor=flaky_executor)
    engine.create_workflow(
        workflow_id="wf-retry",
        investigation_id="inv-2",
        steps=[WorkflowStep(step_id="step-1", name="Flaky", max_retries=2)],
    )
    state = engine.run_workflow("wf-retry")
    assert state.status == WorkflowStatus.COMPLETED
    assert state.steps["step-1"].attempts == 2

    def always_fail(_wf, _step):
        raise RuntimeError("permanent error")

    fail_engine = WorkflowEngine(executor=always_fail)
    fail_engine.create_workflow(
        workflow_id="wf-fail",
        investigation_id="inv-2",
        steps=[WorkflowStep(step_id="step-1", name="Fail", max_retries=1)],
    )
    failed_state = fail_engine.run_workflow("wf-fail")
    assert failed_state.status == WorkflowStatus.FAILED
    assert failed_state.steps["step-1"].status == StepStatus.FAILED
    assert failed_state.steps["step-1"].attempts == 2


def test_cancellation_and_deadline() -> None:
    engine = WorkflowEngine()
    engine.create_workflow(
        workflow_id="wf-cancel",
        investigation_id="inv-3",
        steps=[WorkflowStep(step_id="s1", name="S1")],
    )
    cancelled = engine.cancel_workflow("wf-cancel")
    assert cancelled.status == WorkflowStatus.CANCELLED
    assert cancelled.steps["s1"].status == StepStatus.CANCELLED

    engine.create_workflow(
        workflow_id="wf-timeout",
        investigation_id="inv-3",
        steps=[WorkflowStep(step_id="s1", name="S1")],
        deadline_seconds=10.0,
    )
    future = datetime.now(UTC) + timedelta(seconds=30)
    timed_out = engine.run_workflow("wf-timeout", now=future)
    assert timed_out.status == WorkflowStatus.TIMED_OUT
    assert timed_out.steps["s1"].status == StepStatus.TIMED_OUT


def test_resume_after_restart_without_duplicate_side_effects(tmp_path: Path) -> None:
    store_file = tmp_path / "workflows.json"
    side_effects: list[str] = []

    def executor_part1(_wf, step):
        side_effects.append(step.step_id)
        if step.step_id == "step-2":
            raise RuntimeError("simulated worker crash")
        return {"done": step.step_id}

    store1 = WorkflowStore(storage_path=store_file)
    engine1 = WorkflowEngine(
        store=store1,
        available_systems=[SystemDescriptor(system_id="envior", capabilities=["engineering"])],
        executor=executor_part1,
    )
    engine1.create_workflow(
        workflow_id="wf-resume",
        investigation_id="inv-4",
        steps=[
            WorkflowStep(
                step_id="step-1", name="Step 1", requirements=["engineering"], max_retries=0
            ),
            WorkflowStep(
                step_id="step-2",
                name="Step 2",
                requirements=["engineering"],
                depends_on=["step-1"],
                max_retries=0,
            ),
        ],
    )
    crashed_state = engine1.run_workflow("wf-resume")
    assert crashed_state.status == WorkflowStatus.FAILED
    assert side_effects == ["step-1", "step-2"]

    # Simulate service restart: reset step-2 to PENDING as a recovery handler would,
    # reload from disk into a fresh WorkflowEngine, and verify step-1 is NOT re-executed.
    store2 = WorkflowStore(storage_path=store_file)
    reloaded = store2.get("wf-resume")
    reloaded.status = WorkflowStatus.PENDING
    reloaded.steps["step-2"].status = StepStatus.PENDING
    reloaded.steps["step-2"].attempts = 0
    store2.save(reloaded)

    def executor_part2(_wf, step):
        side_effects.append(f"resumed:{step.step_id}")
        return {"done": step.step_id}

    engine2 = WorkflowEngine(store=store2, executor=executor_part2)
    resumed_state = engine2.run_workflow("wf-resume")
    assert resumed_state.status == WorkflowStatus.COMPLETED
    assert side_effects == ["step-1", "step-2", "resumed:step-2"]
