"""UI-10 — Workshop unit, API, truthfulness, and DESIGN.md contract tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.workshop_routes import reset_workshop_engine
from fastapi.testclient import TestClient

from app.main import app as control_plane_app
from packages.common_models.workshop import (
    ApprovalDecision,
    ApprovalDecisionRequest,
    BuildTestRunKind,
    BuildTestRunStatus,
    CreateWorkshopTaskRequest,
    FileDiffRef,
    TaskControlRequest,
    WorkshopControlAction,
    WorkshopExperienceMode,
    WorkshopTaskStatus,
)
from packages.foundry_ui.workshop import (
    L3_VERIFIED_CAPABILITIES,
    WorkshopEngine,
    WorkshopValidationError,
    render_workshop_html,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_l3_capabilities_reused_complete() -> None:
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
    for cap_id in expected:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"


def test_dependency_order_blocks_unmet_dependencies_and_detects_cycles() -> None:
    engine = WorkshopEngine()
    t1 = engine.add_task(
        "proj-1",
        CreateWorkshopTaskRequest(
            task_id="T-1",
            requirement_id="REQ-1",
            title="Implement data models",
            agent_id="agent-models",
        ),
    )
    t2 = engine.add_task(
        "proj-1",
        CreateWorkshopTaskRequest(
            task_id="T-2",
            requirement_id="REQ-2",
            title="Wire API endpoints",
            depends_on=["T-1"],
            agent_id="agent-api",
        ),
    )

    ws = engine.get_workspace("proj-1")
    assert ws.dependency_order == ["T-1", "T-2"]
    assert WorkshopControlAction.START in t1.supported_controls
    assert WorkshopControlAction.START not in t2.supported_controls

    # Starting T-2 before T-1 completes must fail
    with pytest.raises(WorkshopValidationError):
        engine.control_task(
            "proj-1",
            "T-2",
            TaskControlRequest(action=WorkshopControlAction.START),
        )

    # Self-dependency must be rejected
    with pytest.raises(WorkshopValidationError):
        engine.add_task(
            "proj-1",
            CreateWorkshopTaskRequest(
                task_id="T-3",
                title="Self loop",
                depends_on=["T-3"],
            ),
        )

    # Complete T-1 -> T-2 becomes startable
    engine.control_task(
        "proj-1",
        "T-1",
        TaskControlRequest(
            action=WorkshopControlAction.START,
            complete_immediately=True,
        ),
    )
    ws_after = engine.get_workspace("proj-1")
    t2_after = next(t for t in ws_after.tasks if t.task_id == "T-2")
    assert WorkshopControlAction.START in t2_after.supported_controls


def test_truthful_active_agent_and_all_distinct_task_states() -> None:
    engine = WorkshopEngine()
    engine.add_task(
        "proj-2",
        CreateWorkshopTaskRequest(
            task_id="T-run",
            title="Run build pipeline",
            agent_id="agent-builder",
            agent_role="PR Builder",
            model_name="gemini-hydrogen-low",
            tools=["pytest", "ruff"],
        ),
    )

    # Queued task must NEVER show agent as active
    ws_queued = engine.get_workspace("proj-2")
    assert ws_queued.active_agent_count == 0
    assert ws_queued.tasks[0].status == WorkshopTaskStatus.QUEUED
    assert ws_queued.tasks[0].agent is not None
    assert ws_queued.tasks[0].agent.is_backend_active is False

    # Start -> RUNNING and backend active
    started = engine.control_task(
        "proj-2",
        "T-run",
        TaskControlRequest(
            action=WorkshopControlAction.START,
            backend_run_id="run-live-1",
            actual_cost_usd=1.25,
            tokens_used=4200,
        ),
    )
    assert started.status == WorkshopTaskStatus.RUNNING
    assert started.agent is not None and started.agent.is_backend_active is True
    assert engine.get_workspace("proj-2").active_agent_count == 1

    # Pause -> PAUSED and agent no longer active
    paused = engine.control_task(
        "proj-2",
        "T-run",
        TaskControlRequest(action=WorkshopControlAction.PAUSE),
    )
    assert paused.status == WorkshopTaskStatus.PAUSED
    assert paused.agent is not None and paused.agent.is_backend_active is False
    assert engine.get_workspace("proj-2").active_agent_count == 0

    # Resume -> RUNNING again
    resumed = engine.control_task(
        "proj-2",
        "T-run",
        TaskControlRequest(action=WorkshopControlAction.RESUME),
    )
    assert resumed.status == WorkshopTaskStatus.RUNNING
    assert resumed.agent is not None and resumed.agent.is_backend_active is True

    # Cancel -> CANCELLED and RERUN supported
    cancelled = engine.control_task(
        "proj-2",
        "T-run",
        TaskControlRequest(action=WorkshopControlAction.CANCEL),
    )
    assert cancelled.status == WorkshopTaskStatus.CANCELLED
    assert cancelled.supported_controls == [WorkshopControlAction.RERUN]

    # Rerun -> QUEUED -> fail -> FAILED
    rerun = engine.control_task(
        "proj-2",
        "T-run",
        TaskControlRequest(action=WorkshopControlAction.RERUN),
    )
    assert rerun.status == WorkshopTaskStatus.QUEUED
    failed = engine.control_task(
        "proj-2",
        "T-run",
        TaskControlRequest(
            action=WorkshopControlAction.START,
            fail_reason="Unit test failure in module X",
        ),
    )
    assert failed.status == WorkshopTaskStatus.FAILED
    assert any("Unit test failure" in b.reason for b in failed.blockers)


def test_human_approval_queue_approve_and_reject() -> None:
    engine = WorkshopEngine()
    t_ok = engine.add_task(
        "proj-3",
        CreateWorkshopTaskRequest(
            task_id="T-approve",
            title="Deploy schema migration",
            requires_approval=True,
            approval_risk_level="high",
        ),
    )
    t_rej = engine.add_task(
        "proj-3",
        CreateWorkshopTaskRequest(
            task_id="T-reject",
            title="Drop legacy table",
            requires_approval=True,
            approval_risk_level="high",
        ),
    )
    assert t_ok.status == WorkshopTaskStatus.WAITING_FOR_APPROVAL
    assert t_rej.status == WorkshopTaskStatus.WAITING_FOR_APPROVAL

    ws = engine.get_workspace("proj-3")
    apr_ok = next(a for a in ws.approvals if a.task_id == "T-approve")
    apr_rej = next(a for a in ws.approvals if a.task_id == "T-reject")

    decided_ok = engine.decide_approval(
        "proj-3",
        apr_ok.approval_id,
        ApprovalDecisionRequest(
            decision=ApprovalDecision.APPROVED,
            actor="lead-engineer",
            rationale="Reviewed migration script.",
        ),
    )
    assert decided_ok.status == ApprovalDecision.APPROVED

    decided_rej = engine.decide_approval(
        "proj-3",
        apr_rej.approval_id,
        ApprovalDecisionRequest(
            decision=ApprovalDecision.REJECTED,
            actor="security-reviewer",
            rationale="Requires backup snapshot first.",
        ),
    )
    assert decided_rej.status == ApprovalDecision.REJECTED

    ws_after = engine.get_workspace("proj-3")
    task_ok_after = next(t for t in ws_after.tasks if t.task_id == "T-approve")
    task_rej_after = next(t for t in ws_after.tasks if t.task_id == "T-reject")
    assert task_ok_after.status == WorkshopTaskStatus.QUEUED
    assert task_rej_after.status == WorkshopTaskStatus.FAILED
    assert any("backup snapshot" in b.reason for b in task_rej_after.blockers)


def test_mode_projection_budget_and_code_diff_access() -> None:
    engine = WorkshopEngine()
    engine.update_budget("proj-4", 2.0)
    engine.add_task(
        "proj-4",
        CreateWorkshopTaskRequest(
            task_id="T-diff",
            title="Refactor router",
            agent_id="agent-1",
            model_name="gemini-hydrogen-low",
            tools=["edit_file", "pytest"],
            affected_files=[
                FileDiffRef(
                    path="apps/control-plane/app/workshop_routes.py",
                    module="control-plane",
                    change_type="added",
                    additions=120,
                    deletions=0,
                    diff_supported=True,
                    diff_preview="+router = APIRouter(prefix='/api/v1/ux/workshop')",
                ),
                FileDiffRef(
                    path="assets/diagram.png",
                    module="assets",
                    change_type="binary",
                    diff_supported=False,
                    unavailable_reason="Binary file diff not supported",
                ),
            ],
        ),
    )
    engine.control_task(
        "proj-4",
        "T-diff",
        TaskControlRequest(
            action=WorkshopControlAction.START,
            actual_cost_usd=2.5,
            tokens_used=8000,
        ),
    )

    guided = engine.get_workspace("proj-4", mode=WorkshopExperienceMode.GUIDED)
    expert = engine.get_workspace("proj-4", mode=WorkshopExperienceMode.EXPERT)

    assert guided.tasks[0].agent is not None
    assert guided.tasks[0].agent.tools == []
    assert guided.tasks[0].agent.model_name == "managed-default"
    assert guided.tasks[0].affected_files[0].diff_preview is None

    assert expert.tasks[0].agent is not None
    assert expert.tasks[0].agent.tools == ["edit_file", "pytest"]
    assert expert.tasks[0].affected_files[0].diff_preview is not None
    assert expert.budget.over_budget is True
    assert expert.budget.token_count == 8000

    diff_payload = engine.get_task_diff("proj-4", "T-diff")
    assert diff_payload["diff_available"] is True
    assert diff_payload["file_count"] == 2
    assert diff_payload["files"][1]["unavailable_reason"] == "Binary file diff not supported"


def test_workshop_api_endpoints_and_html_ui_and_design_md() -> None:
    reset_workshop_engine()
    client = TestClient(control_plane_app)

    caps_res = client.get("/api/v1/ux/workshop/capabilities/l3")
    assert caps_res.status_code == 200
    assert "instructor-api-subsystem" in caps_res.json()

    create_res = client.post(
        "/api/v1/ux/workshop/projects/demo-proj/tasks",
        json={
            "task_id": "T-10",
            "requirement_id": "REQ-10",
            "title": "Build Workshop view",
            "agent_id": "qwen-w10",
            "agent_role": "PR Builder",
            "affected_files": [
                {
                    "path": "packages/foundry_ui/workshop.py",
                    "module": "foundry_ui",
                    "change_type": "added",
                    "additions": 200,
                    "deletions": 0,
                    "diff_supported": True,
                    "diff_preview": "+class WorkshopEngine:",
                }
            ],
        },
    )
    assert create_res.status_code == 201

    run_res = client.post(
        "/api/v1/ux/workshop/projects/demo-proj/runs",
        json={
            "kind": BuildTestRunKind.TEST.value,
            "command": "pytest tests/unit/test_ui10_workshop.py -q",
            "status": BuildTestRunStatus.NOT_RUN.value,
            "summary": "Scheduled test run",
        },
    )
    assert run_res.status_code == 201
    assert run_res.json()["status"] == "not_run"

    ws_res = client.get("/api/v1/ux/workshop/projects/demo-proj?mode=builder")
    assert ws_res.status_code == 200
    body = ws_res.json()
    assert body["simulated"] is False
    assert body["active_agent_count"] == 0
    assert len(body["tasks"]) == 1
    assert body["build_test_runs"][0]["status"] == "not_run"

    diff_res = client.get("/api/v1/ux/workshop/projects/demo-proj/tasks/T-10/diff")
    assert diff_res.status_code == 200
    assert diff_res.json()["diff_available"] is True

    ui_res = client.get("/api/v1/ux/workshop/projects/demo-proj/ui")
    assert ui_res.status_code == 200
    assert "text/html" in ui_res.headers["content-type"]
    assert "Dependency-Ordered Task Board" in ui_res.text
    assert "Human Approval Queue" in ui_res.text
    assert "#0b0c0e" in ui_res.text

    # Direct HTML renderer check for empty runs shows NOT_RUN explicitly
    empty_ws = WorkshopEngine().get_workspace("empty-proj")
    empty_html = render_workshop_html(empty_ws)
    assert "NOT_RUN" in empty_html

    # Verify DESIGN.md documents UI-10 Workshop tokens for Google Stitch Canvas
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Workshop (`UI-10`)" in design_md
    assert "/api/v1/ux/workshop/*" in design_md
