"""Unit tests for Investigation Workspace (PR 19.5)."""

import pytest

from packages.foundry_ui.investigation_workspace import (
    ControlAction,
    DecisionStatus,
    InvestigationDecision,
    InvestigationOutput,
    InvestigationWorkspaceService,
    JobActivity,
    JobStatus,
    ResearchPlan,
    SpecialistTask,
    TaskStatus,
    WorkspaceControlEvent,
)


def test_plan_task_job_output_decision_flow() -> None:
    svc = InvestigationWorkspaceService()
    plan = svc.create_plan(
        ResearchPlan(
            plan_id="plan-1",
            title="Grid Storage Investigation",
            objective="Evaluate LFP vs sodium-ion feasibility",
            problem_id="prob-42",
            milestones=["literature_review", "cost_model"],
            uncertainty_notes=["Supply chain lead times vary by region"],
        )
    )
    assert svc.get_plan("plan-1") == plan
    assert len(svc.list_plans()) == 1

    task = svc.add_task(
        SpecialistTask(
            task_id="task-1",
            plan_id="plan-1",
            title="Analyze cycle life data",
            specialist_role="materials_analyst",
            assigned_to="agent-mat-1",
        )
    )
    assert task.status == TaskStatus.PENDING
    svc.update_task_status("task-1", TaskStatus.IN_PROGRESS)
    assert svc._tasks["task-1"].status == TaskStatus.IN_PROGRESS

    job = svc.record_job(
        JobActivity(job_id="job-1", task_id="task-1", job_type="benchmark_ingest")
    )
    assert job.status == JobStatus.QUEUED
    svc.update_job_status("job-1", JobStatus.RUNNING, progress=0.5, log_summary="Ingesting")
    assert job.started_at is not None
    svc.update_job_status("job-1", JobStatus.SUCCEEDED, progress=1.0, log_summary="Done")
    assert job.finished_at is not None

    output = svc.add_output(
        InvestigationOutput(
            output_id="out-1",
            task_id="task-1",
            summary="LFP shows 4000+ cycles at 80% DoD",
            evidence_refs=["ev-101"],
            confidence_score=0.85,
            is_verified=True,
        )
    )
    assert output.is_verified is True

    decision = svc.record_decision(
        InvestigationDecision(
            decision_id="dec-1",
            plan_id="plan-1",
            title="Proceed with LFP baseline",
            rationale="Stronger cycle-life evidence",
            evidence_refs=["ev-101"],
        )
    )
    assert decision.status == DecisionStatus.PROPOSED
    svc.resolve_decision("dec-1", DecisionStatus.APPROVED, decided_by="lead-researcher")
    assert decision.status == DecisionStatus.APPROVED
    assert decision.decided_by == "lead-researcher"

    snapshot = svc.get_workspace_snapshot("plan-1")
    assert snapshot.plan.plan_id == "plan-1"
    assert len(snapshot.tasks) == 1
    assert len(snapshot.jobs) == 1
    assert len(snapshot.outputs) == 1
    assert len(snapshot.decisions) == 1


def test_verified_output_requires_evidence() -> None:
    svc = InvestigationWorkspaceService()
    svc.create_plan(ResearchPlan(plan_id="p1", title="P1", objective="Obj"))
    svc.add_task(
        SpecialistTask(
            task_id="t1",
            plan_id="p1",
            title="T1",
            specialist_role="analyst",
        )
    )
    with pytest.raises(ValueError, match="evidence_ref"):
        svc.add_output(
            InvestigationOutput(
                output_id="o1",
                task_id="t1",
                summary="Unbacked claim",
                is_verified=True,
                evidence_refs=[],
            )
        )


def test_control_cancel_stops_active_tasks_and_jobs() -> None:
    svc = InvestigationWorkspaceService()
    svc.create_plan(ResearchPlan(plan_id="p1", title="P1", objective="Obj"))
    svc.add_task(
        SpecialistTask(
            task_id="t1",
            plan_id="p1",
            title="Active task",
            specialist_role="analyst",
            status=TaskStatus.IN_PROGRESS,
        )
    )
    svc.add_task(
        SpecialistTask(
            task_id="t2",
            plan_id="p1",
            title="Done task",
            specialist_role="analyst",
            status=TaskStatus.COMPLETED,
        )
    )
    svc.record_job(
        JobActivity(job_id="j1", task_id="t1", job_type="sim", status=JobStatus.RUNNING)
    )

    svc.apply_control(
        WorkspaceControlEvent(
            event_id="ctrl-1",
            plan_id="p1",
            action=ControlAction.CANCEL,
            actor="operator",
            reason="Scope changed",
        )
    )

    snapshot = svc.get_workspace_snapshot("p1")
    statuses = {t.task_id: t.status for t in snapshot.tasks}
    assert statuses["t1"] == TaskStatus.CANCELLED
    assert statuses["t2"] == TaskStatus.COMPLETED
    assert snapshot.jobs[0].status == JobStatus.CANCELLED
    assert len(snapshot.controls) == 1


def test_missing_entities_raise_key_error() -> None:
    svc = InvestigationWorkspaceService()
    with pytest.raises(KeyError):
        svc.add_task(
            SpecialistTask(
                task_id="t1",
                plan_id="missing",
                title="T",
                specialist_role="r",
            )
        )
    with pytest.raises(KeyError):
        svc.get_workspace_snapshot("missing")
