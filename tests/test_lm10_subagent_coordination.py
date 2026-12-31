"""Unit and FastAPI integration tests for LM-10 — Dynamic Subagent Coordination."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.agent_orchestration.agent_contracts import FileConflictError
from packages.agent_orchestration.subagent_coordination import (
    DynamicSubagentCoordinator,
    UnauthorizedProfileError,
)
from packages.agent_orchestration.subagent_delegation import SubagentExecutionContext
from packages.common_models.agent_contracts import AgentRole
from packages.common_models.subagent_coordination import CoordinatedSubtaskSpec
from packages.common_models.subagent_delegation import WorkspaceIsolationMode


def _load_coordination_routes():
    routes_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "subagent_coordination_routes.py"
    )
    spec = importlib.util.spec_from_file_location("subagent_coordination_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _build_test_client() -> TestClient:
    routes_mod = _load_coordination_routes()
    routes_mod.reset_subagent_coordinator()
    test_app = FastAPI()
    test_app.include_router(routes_mod.router)
    return TestClient(test_app)


def test_multiple_subagents_share_single_model_session() -> None:
    """Multiple logical subagents reuse a single shared model session (no duplicate loads)."""
    coordinator = DynamicSubagentCoordinator()
    plan = coordinator.create_coordination_plan(
        parent_task_id="task-lm10-1",
        parent_workflow_id="wf-lm10-1",
        parent_objective="Analyze repo and implement backend feature",
        subtasks=[
            CoordinatedSubtaskSpec(
                subtask_id="analyze",
                title="Analyze repository",
                objective="Map modules and interfaces",
                role=AgentRole.REPO_REVERSE_ENGINEER,
                specialist_profile_id="repo_architecture_analysis",
                owned_paths=["docs/arch.md"],
            ),
            CoordinatedSubtaskSpec(
                subtask_id="implement",
                title="Implement endpoint",
                objective="Add coordination endpoint",
                role=AgentRole.BACKEND_ENGINEER,
                specialist_profile_id="coding_implementation",
                depends_on=["analyze"],
                owned_paths=["apps/control-plane/app/new_route.py"],
                workspace_mode=WorkspaceIsolationMode.ISOLATED_WORKSPACE,
            ),
            CoordinatedSubtaskSpec(
                subtask_id="review",
                title="Review implementation",
                objective="Verify requirements and security",
                role=AgentRole.INDEPENDENT_VERIFIER,
                specialist_profile_id="review_critique",
                depends_on=["implement"],
            ),
        ],
    )

    report = coordinator.execute_plan(plan.plan_id)

    assert report.status == "completed"
    assert report.shared_model_usage.total_subtasks == 3
    assert report.shared_model_usage.distinct_agents == 3
    assert report.shared_model_usage.distinct_models_used == 1
    assert report.shared_model_usage.distinct_sessions_used == 1
    assert report.shared_model_usage.session_reuse_count == 2
    assert report.shared_model_usage.duplicate_loads_prevented >= 2
    assert len(report.profile_switches) == 3


def test_unauthorized_specialist_profile_rejected() -> None:
    """Agents may only use specialist profiles permitted by their policy."""
    coordinator = DynamicSubagentCoordinator()
    with pytest.raises(UnauthorizedProfileError):
        coordinator.create_coordination_plan(
            parent_task_id="task-lm10-unauth",
            parent_workflow_id="wf-lm10-unauth",
            parent_objective="Disallowed profile test",
            subtasks=[
                CoordinatedSubtaskSpec(
                    subtask_id="bad-profile",
                    title="Attempt disallowed profile",
                    objective="Try coding profile as security reviewer",
                    role=AgentRole.SECURITY_REVIEWER,
                    specialist_profile_id="coding_implementation",
                )
            ],
        )


def test_profile_switching_is_traceable_and_preserves_permissions() -> None:
    """When an agent role switches specialist profiles across subtasks, traces record it."""
    coordinator = DynamicSubagentCoordinator()
    plan = coordinator.create_coordination_plan(
        parent_task_id="task-lm10-switch",
        parent_workflow_id="wf-lm10-switch",
        parent_objective="Implement then debug backend feature",
        subtasks=[
            CoordinatedSubtaskSpec(
                subtask_id="step-code",
                title="Write code",
                objective="Implement feature",
                role=AgentRole.BACKEND_ENGINEER,
                specialist_profile_id="coding_implementation",
                owned_paths=["src/feature.py"],
            ),
            CoordinatedSubtaskSpec(
                subtask_id="step-debug",
                title="Debug failure",
                objective="Diagnose test failure",
                role=AgentRole.BACKEND_ENGINEER,
                specialist_profile_id="debugging_repair",
                depends_on=["step-code"],
                owned_paths=["tests/test_feature.py"],
            ),
        ],
    )

    report = coordinator.execute_plan(plan.plan_id)

    assert report.status == "completed"
    assert len(report.profile_switches) == 2
    first, second = report.profile_switches
    assert first.from_profile_id is None
    assert first.to_profile_id == "coding_implementation"
    assert second.from_profile_id == "coding_implementation"
    assert second.to_profile_id == "debugging_repair"
    assert (
        report.subtask_routing["step-code"]["allowed_tools_preserved"]
        == (report.subtask_routing["step-debug"]["allowed_tools_preserved"])
    )


def test_conflicting_parallel_writes_rejected() -> None:
    """Independent parallel subtasks with overlapping owned_paths are rejected."""
    coordinator = DynamicSubagentCoordinator()
    with pytest.raises(FileConflictError):
        coordinator.create_coordination_plan(
            parent_task_id="task-lm10-conflict",
            parent_workflow_id="wf-lm10-conflict",
            parent_objective="Conflicting writes",
            subtasks=[
                CoordinatedSubtaskSpec(
                    subtask_id="w1",
                    title="Writer 1",
                    objective="Edit shared file",
                    role=AgentRole.BACKEND_ENGINEER,
                    owned_paths=["apps/control-plane/app/main.py"],
                    workspace_mode=WorkspaceIsolationMode.SHARED_SERIALIZED,
                ),
                CoordinatedSubtaskSpec(
                    subtask_id="w2",
                    title="Writer 2",
                    objective="Also edit shared file",
                    role=AgentRole.INTEGRATION_ENGINEER,
                    owned_paths=["apps/control-plane/app/main.py"],
                    workspace_mode=WorkspaceIsolationMode.SHARED_SERIALIZED,
                ),
            ],
        )


def test_failure_recovery_restores_workflow() -> None:
    """Failed subtasks can be recovered via retry with a succeeding handler."""
    coordinator = DynamicSubagentCoordinator()
    plan = coordinator.create_coordination_plan(
        parent_task_id="task-lm10-recover",
        parent_workflow_id="wf-lm10-recover",
        parent_objective="Recover from transient failure",
        subtasks=[
            CoordinatedSubtaskSpec(
                subtask_id="flaky",
                title="Flaky subtask",
                objective="Run flaky step",
                role=AgentRole.TEST_ENGINEER,
                specialist_profile_id="debugging_repair",
            )
        ],
    )

    def _failing_handler(_ctx: SubagentExecutionContext) -> dict[str, object]:
        raise RuntimeError("Transient runtime error")

    def _succeeding_handler(_ctx: SubagentExecutionContext) -> dict[str, object]:
        return {
            "summary": "Recovered successfully",
            "artifacts": ["test-report.json"],
            "evidence_refs": ["pytest:passed"],
            "status": "completed",
        }

    initial = coordinator.execute_plan(plan.plan_id, handlers={"flaky": _failing_handler})
    assert initial.status != "completed"

    recovery = coordinator.recover_subtask(
        plan.plan_id,
        "flaky",
        action="retry",
        handler=_succeeding_handler,
    )
    assert recovery["status"] == "completed"


def test_control_plane_api_live_wiring() -> None:
    """Verify LM-10 routes work and are mounted live in apps/control-plane/app/main.py."""
    main_py = (
        Path(__file__).resolve().parents[1] / "apps" / "control-plane" / "app" / "main.py"
    ).read_text(encoding="utf-8")
    assert (
        "from app.subagent_coordination_routes import router as subagent_coordination_router"
        in main_py
    )
    assert "app.include_router(subagent_coordination_router)" in main_py

    client = _build_test_client()

    policies_resp = client.get("/api/v1/subagent-coordination/policies")
    assert policies_resp.status_code == 200
    assert len(policies_resp.json()) >= 10

    create_resp = client.post(
        "/api/v1/subagent-coordination/plans",
        json={
            "parent_task_id": "api-task-1",
            "parent_workflow_id": "api-wf-1",
            "parent_objective": "Coordinate parallel research and coding",
            "subtasks": [
                {
                    "subtask_id": "s1",
                    "title": "Repo analysis",
                    "objective": "Inspect repo",
                    "role": "repo_reverse_engineer",
                    "specialist_profile_id": "repo_architecture_analysis",
                },
                {
                    "subtask_id": "s2",
                    "title": "Backend implementation",
                    "objective": "Implement feature",
                    "role": "backend_engineer",
                    "specialist_profile_id": "coding_implementation",
                    "depends_on": ["s1"],
                },
            ],
        },
    )
    assert create_resp.status_code == 201
    plan_id = create_resp.json()["plan_id"]

    exec_resp = client.post(f"/api/v1/subagent-coordination/plans/{plan_id}/execute")
    assert exec_resp.status_code == 200
    body = exec_resp.json()
    assert body["status"] == "completed"
    assert body["shared_model_usage"]["distinct_sessions_used"] == 1
    assert body["shared_model_usage"]["session_reuse_count"] == 1

    summary_resp = client.get("/api/v1/subagent-coordination/sessions/summary")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["total_subtasks"] == 2
