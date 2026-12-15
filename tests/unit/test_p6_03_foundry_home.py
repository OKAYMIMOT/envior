"""Unit and API tests for P6-03 — Foundry Home and project command center."""

from __future__ import annotations

import pytest
from app.foundry_home_routes import reset_foundry_command_center
from fastapi.testclient import TestClient

from app.main import app
from packages.common_models.foundry_home import (
    BlockerCategory,
    ControlAction,
    FoundryCommandCenter,
    RecoveryState,
    RequirementSummary,
    WorkControlError,
    WorkItemStatus,
    WorkItemSummary,
)
from packages.common_models.project_contract import RequirementStatus
from packages.common_models.project_state import ProjectLifecycleState


def _make_cc() -> FoundryCommandCenter:
    return FoundryCommandCenter()


def test_foundry_home_is_canonical_event_driven_with_no_fake_progress() -> None:
    cc = _make_cc()
    snap = cc.create_project(
        project_id="proj-alpha",
        name="Alpha Foundry",
        initial_state=ProjectLifecycleState.BUILDING,
        cost_budget_usd=50.0,
        time_budget_seconds=3600.0,
    )
    assert snap.canonical_event_driven is True
    assert snap.has_simulated_progress is False
    assert snap.event_chain_valid is True
    assert snap.event_count >= 2  # created + budget update
    assert snap.lifecycle_state == ProjectLifecycleState.BUILDING

    # Record running work without milestone progress -> must remain unreported (no fake progress)
    snap = cc.record_work_item(
        project_id="proj-alpha",
        work_id="wk-1",
        title="Assemble API gateway",
        status=WorkItemStatus.RUNNING,
    )
    assert len(snap.active_work) == 1
    wk = snap.active_work[0]
    assert wk.progress_pct is None
    assert wk.progress_source == "unreported"
    assert wk.is_simulated is False
    assert wk.last_event_seq == snap.last_event_seq

    # Calling get_foundry_home repeatedly must never fabricate or advance progress
    snap2 = cc.get_foundry_home("proj-alpha")
    assert snap2.active_work[0].progress_pct is None
    assert snap2.event_count == snap.event_count


def test_blocked_work_requires_reason_and_resolution_hint() -> None:
    cc = _make_cc()
    cc.create_project(project_id="proj-blk", name="Blocker Test")

    with pytest.raises(ValueError, match="blocker_reason"):
        WorkItemSummary(
            work_id="wk-bad-1",
            title="Deploy staging",
            status=WorkItemStatus.BLOCKED,
            resolution_hint="Approve IAM role",
        )

    with pytest.raises(ValueError, match="resolution_hint"):
        WorkItemSummary(
            work_id="wk-bad-2",
            title="Deploy staging",
            status=WorkItemStatus.BLOCKED,
            blocker_reason="Missing IAM role",
        )

    snap = cc.record_work_item(
        project_id="proj-blk",
        work_id="wk-blocked",
        title="Provision database",
        status=WorkItemStatus.BLOCKED,
        blocker_reason="Migration requires DBA sign-off",
        resolution_hint="Submit approval in Verification Center",
        blocker_category=BlockerCategory.APPROVAL,
    )
    assert len(snap.blockers) == 1
    blk = snap.blockers[0]
    assert "DBA sign-off" in blk.reason
    assert "Submit approval" in blk.resolution_steps[0]
    assert snap.next_recommended_action.action_type == "resolve_blocker"
    assert snap.next_recommended_action.priority == "urgent"


def test_pause_resume_cancel_controls_where_supported() -> None:
    cc = _make_cc()
    cc.create_project(
        project_id="proj-ctrl",
        name="Control Test",
        initial_state=ProjectLifecycleState.BUILDING,
    )
    snap = cc.record_work_item(
        project_id="proj-ctrl",
        work_id="wk-run",
        title="Run integration suite",
        status=WorkItemStatus.RUNNING,
        supports_pause=True,
        supports_cancel=True,
    )
    assert ControlAction.PAUSE_WORK in snap.supported_controls
    assert ControlAction.CANCEL_WORK in snap.supported_controls

    # Pause supported work
    snap = cc.pause_work(project_id="proj-ctrl", work_id="wk-run", actor="alice")
    assert snap.active_work[0].status == WorkItemStatus.PAUSED
    assert snap.active_work[0].can_resume is True
    assert snap.active_work[0].can_pause is False

    # Resume paused work
    snap = cc.resume_work(project_id="proj-ctrl", work_id="wk-run", actor="alice")
    assert snap.active_work[0].status == WorkItemStatus.RUNNING

    # Cancel supported work
    snap = cc.cancel_work(project_id="proj-ctrl", work_id="wk-run", actor="alice")
    assert snap.active_work == []
    cancelled = next(w for w in snap.all_work if w.work_id == "wk-run")
    assert cancelled.status == WorkItemStatus.CANCELLED
    assert cancelled.can_cancel is False

    # Cannot pause/cancel terminal or unsupported work
    with pytest.raises(WorkControlError):
        cc.cancel_work(project_id="proj-ctrl", work_id="wk-run")

    cc.record_work_item(
        project_id="proj-ctrl",
        work_id="wk-atomic",
        title="Atomic DB commit",
        status=WorkItemStatus.RUNNING,
        supports_pause=False,
        supports_cancel=False,
    )
    with pytest.raises(WorkControlError):
        cc.pause_work(project_id="proj-ctrl", work_id="wk-atomic")
    with pytest.raises(WorkControlError):
        cc.cancel_work(project_id="proj-ctrl", work_id="wk-atomic")


def test_command_center_full_surfaces_and_next_action_priority() -> None:
    cc = _make_cc()
    cc.create_project(
        project_id="proj-full",
        name="Full Surface Project",
        initial_state=ProjectLifecycleState.BUILDING,
        cost_budget_usd=20.0,
        time_budget_seconds=1200.0,
    )
    cc.record_requirements(
        project_id="proj-full",
        requirements=[
            RequirementSummary(
                requirement_id="REQ-1",
                title="Auth middleware",
                priority="must",
                status=RequirementStatus.VERIFIED,
            ),
            RequirementSummary(
                requirement_id="REQ-2",
                title="Billing export",
                priority="must",
                status=RequirementStatus.IN_PROGRESS,
            ),
        ],
    )
    cc.record_verified_milestone(
        project_id="proj-full",
        milestone_id="ms-1",
        label="Core API Verified",
        evidence_ref="artifacts/dossier-ms-1.json",
        gate_summary="42/42 tests passed",
    )
    cc.record_work_item(
        project_id="proj-full",
        work_id="wk-q1",
        title="Generate CSV exporter",
        status=WorkItemStatus.QUEUED,
    )
    cc.record_budget_usage(
        project_id="proj-full",
        cost_spent_usd=25.0,
        elapsed_seconds=600.0,
    )
    snap = cc.get_foundry_home("proj-full")
    assert snap.last_verified_milestone is not None
    assert snap.last_verified_milestone.label == "Core API Verified"
    assert snap.total_requirements == 2
    assert snap.completed_requirements == 1
    assert [r.requirement_id for r in snap.remaining_requirements] == ["REQ-2"]
    assert snap.budget.over_budget is True
    assert snap.budget.cost_utilization_pct == 125.0
    assert snap.next_recommended_action.action_type == "review_budget"

    # Pending approval takes precedence over budget
    snap = cc.record_approval(
        project_id="proj-full",
        approval_id="apr-arch",
        title="Approve multi-tenant schema",
        reason="Schema change affects production tables",
    )
    assert len(snap.pending_approvals) == 1
    assert snap.next_recommended_action.action_type == "resolve_approval"
    assert snap.next_recommended_action.requires_approval is True

    # Unrecovered failure takes highest precedence
    snap = cc.record_failure(
        project_id="proj-full",
        failure_id="fail-1",
        work_id="wk-q1",
        summary="Sandbox container OOM",
        recovery_state=RecoveryState.UNRECOVERED,
        recovery_action_hint="Increase worker memory limit and retry",
    )
    assert len(snap.recent_failures) == 1
    assert snap.next_recommended_action.action_type == "recover_failure"

    # Once recovered, next action drops back to pending approval
    snap = cc.update_failure_recovery(
        project_id="proj-full",
        failure_id="fail-1",
        recovery_state=RecoveryState.RECOVERED,
    )
    assert snap.recent_failures[0].recovery_state == RecoveryState.RECOVERED
    assert snap.next_recommended_action.action_type == "resolve_approval"

    # Resolving approval clears it
    snap = cc.resolve_approval(
        project_id="proj-full",
        approval_id="apr-arch",
        approved=True,
        approver="lead-eng",
    )
    assert snap.pending_approvals == []
    assert snap.event_chain_valid is True


def test_foundry_home_api_and_ui_end_to_end() -> None:
    reset_foundry_command_center()
    client = TestClient(app, headers={"X-User-Role": "platform_admin"})

    # Create project
    resp = client.post(
        "/api/v1/foundry-home/projects",
        json={
            "project_id": "api-proj-1",
            "name": "API Command Center",
            "initial_state": "building",
            "cost_budget_usd": 100.0,
            "time_budget_seconds": 1800.0,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["project_id"] == "api-proj-1"
    assert body["canonical_event_driven"] is True
    assert body["has_simulated_progress"] is False

    # Reject blocked work without reason/resolution
    bad = client.post(
        "/api/v1/foundry-home/projects/api-proj-1/work",
        json={"work_id": "wk-bad", "title": "Bad blocked", "status": "blocked"},
    )
    assert bad.status_code == 422

    # Upsert running work + pause + resume + cancel via API
    r_work = client.post(
        "/api/v1/foundry-home/projects/api-proj-1/work",
        json={"work_id": "wk-1", "title": "Build service", "status": "running"},
    )
    assert r_work.status_code == 200
    assert r_work.json()["active_work"][0]["progress_pct"] is None

    r_pause = client.post(
        "/api/v1/foundry-home/projects/api-proj-1/work/wk-1/pause",
        json={"actor": "operator", "reason": "Checking logs"},
    )
    assert r_pause.status_code == 200
    assert r_pause.json()["active_work"][0]["status"] == "paused"

    r_resume = client.post(
        "/api/v1/foundry-home/projects/api-proj-1/work/wk-1/resume",
        json={"actor": "operator"},
    )
    assert r_resume.status_code == 200
    assert r_resume.json()["active_work"][0]["status"] == "running"

    r_cancel = client.post(
        "/api/v1/foundry-home/projects/api-proj-1/work/wk-1/cancel",
        json={"actor": "operator", "reason": "Superseded"},
    )
    assert r_cancel.status_code == 200
    assert r_cancel.json()["active_work"] == []

    # Project pause via canonical lifecycle transition
    r_proj_pause = client.post(
        "/api/v1/foundry-home/projects/api-proj-1/pause",
        json={"actor": "operator"},
    )
    assert r_proj_pause.status_code == 200
    assert r_proj_pause.json()["lifecycle_state"] == "paused"

    # Canonical event log endpoint
    r_ev = client.get("/api/v1/foundry-home/projects/api-proj-1/events")
    assert r_ev.status_code == 200
    assert r_ev.json()["count"] >= 6

    # List endpoint
    r_list = client.get("/api/v1/foundry-home")
    assert r_list.status_code == 200
    assert r_list.json()["count"] == 1

    # Server-rendered UI route
    r_ui = client.get("/ui/foundry-home")
    assert r_ui.status_code == 200
    assert "ENVIOR · FOUNDRY HOME" in r_ui.text
    assert "/api/v1/foundry-home" in r_ui.text
    assert "no fake progress" in r_ui.text
