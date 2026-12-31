"""Unit and Control Plane API tests for PR IA-04 Dynamic Subagent Delegation."""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from packages.agent_orchestration.agent_contracts import FileConflictError
from packages.agent_orchestration.subagent_delegation import (
    L3_VERIFIED_CAPABILITIES,
    DelegationError,
    DynamicSubagentDelegator,
    SubagentExecutionContext,
)
from packages.common_models.agent_contracts import (
    AgentRole,
    ConflictPolicy,
    FieldType,
    RetryEscalationPolicy,
    TypedContractSchema,
    TypedFieldSpec,
)
from packages.common_models.subagent_delegation import (
    BlockerSeverity,
    SubagentStatus,
    SubtaskObjectiveSpec,
    WorkspaceIsolationMode,
)
from workers.foundry.dependency_scheduler import (
    CyclicDependencyError,
    UnknownDependencyError,
)


def _ok_output(summary: str, *, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "summary": summary,
        "artifacts": [f"artifact://{summary.replace(' ', '_').lower()}.json"],
        "evidence_refs": [f"ev://{summary.replace(' ', '_').lower()}"],
        "status": "completed",
    }
    if extra:
        payload.update(extra)
    return payload


# ---------------------------------------------------------------------------
# 1. L3 capability reuse & task decomposition
# ---------------------------------------------------------------------------


def test_l3_verified_capabilities_reused() -> None:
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
    for cap in expected:
        assert L3_VERIFIED_CAPABILITIES[cap]["maturity"] == "L3"


def test_auto_decomposition_and_strict_context_scoping() -> None:
    delegator = DynamicSubagentDelegator()
    plan = delegator.create_delegation_plan(
        parent_task_id="parent-1",
        parent_workflow_id="wf-ia04",
        parent_objective="Implement dynamic subagent delegation service",
        parent_context={
            "project_id": "envior",
            "secret_parent_notes": "do-not-leak-to-subagents",
            "architect": {"design_doc": "ia04-spec.md"},
            "backend_engineer": {"module_path": "packages/agent_orchestration/"},
        },
        auto_decompose_roles=[
            AgentRole.ARCHITECT,
            AgentRole.BACKEND_ENGINEER,
            AgentRole.TEST_ENGINEER,
        ],
    )

    assert len(plan.subtasks) == 3
    assert plan.topological_order == [
        "subtask-1-architect",
        "subtask-2-backend_engineer",
        "subtask-3-test_engineer",
    ]
    seen_contexts: dict[str, SubagentExecutionContext] = {}

    def _capture(ctx: SubagentExecutionContext) -> dict[str, Any]:
        seen_contexts[ctx.subtask_id] = ctx
        return _ok_output(f"Done {ctx.subtask_id}")

    result = delegator.execute_plan(plan.plan_id, default_handler=_capture)
    assert result.status == "completed"
    assert len(result.completed_subtasks) == 3

    # Each subagent received ONLY its scoped slice, never secret_parent_notes or sibling context
    arch_ctx = seen_contexts["subtask-1-architect"]
    assert arch_ctx.scoped_context == {"project_id": "envior", "design_doc": "ia04-spec.md"}
    assert "secret_parent_notes" not in arch_ctx.scoped_context
    assert "module_path" not in arch_ctx.scoped_context

    be_ctx = seen_contexts["subtask-2-backend_engineer"]
    assert be_ctx.scoped_context == {
        "project_id": "envior",
        "module_path": "packages/agent_orchestration/",
    }
    assert "design_doc" not in be_ctx.scoped_context
    # Upstream handoff from declared dependency IS available
    assert "subtask-1-architect" in be_ctx.upstream_handoffs


# ---------------------------------------------------------------------------
# 2. Specialist selection & DAG validation
# ---------------------------------------------------------------------------


def test_dynamic_specialist_selection_and_dag_validation() -> None:
    delegator = DynamicSubagentDelegator()
    specs = [
        SubtaskObjectiveSpec(
            subtask_id="t-sec",
            title="Audit permissions",
            objective="Review least-privilege boundaries",
            role=None,  # Dynamic selection
            required_capabilities=["audit_security", "run_semgrep"],
        ),
        SubtaskObjectiveSpec(
            subtask_id="t-impl",
            title="Implement endpoint",
            objective="Implement FastAPI endpoint",
            role=AgentRole.BACKEND_ENGINEER,
            depends_on=["t-sec"],
            owned_paths=["apps/control-plane/app/subagent_delegation_routes.py"],
        ),
    ]
    plan = delegator.create_delegation_plan(
        parent_task_id="parent-sel",
        parent_objective="Harden and implement API",
        subtasks=specs,
    )
    sel_by_id = {s.subtask_id: s for s in plan.specialist_selections}
    assert sel_by_id["t-sec"].selected_role == AgentRole.SECURITY_REVIEWER
    assert sel_by_id["t-sec"].explicitly_pinned is False
    assert sel_by_id["t-impl"].selected_role == AgentRole.BACKEND_ENGINEER
    assert sel_by_id["t-impl"].explicitly_pinned is True
    assert plan.parallel_waves == [["t-sec"], ["t-impl"]]


def test_dag_rejects_cycles_and_unknown_dependencies() -> None:
    delegator = DynamicSubagentDelegator()
    with pytest.raises(CyclicDependencyError):
        delegator.create_delegation_plan(
            parent_task_id="parent-cyc",
            parent_objective="Cyclic test",
            subtasks=[
                SubtaskObjectiveSpec(subtask_id="a", title="A", objective="Do A", depends_on=["b"]),
                SubtaskObjectiveSpec(subtask_id="b", title="B", objective="Do B", depends_on=["a"]),
            ],
        )

    with pytest.raises(UnknownDependencyError):
        delegator.create_delegation_plan(
            parent_task_id="parent-unk",
            parent_objective="Unknown dep test",
            subtasks=[
                SubtaskObjectiveSpec(
                    subtask_id="a", title="A", objective="Do A", depends_on=["missing"]
                ),
            ],
        )


# ---------------------------------------------------------------------------
# 3. Parallel execution of independent tasks & dependency ordering
# ---------------------------------------------------------------------------


def test_parallel_execution_of_independent_tasks_and_dependency_ordering() -> None:
    delegator = DynamicSubagentDelegator()
    specs = [
        SubtaskObjectiveSpec(
            subtask_id="ind-a",
            title="Build backend module",
            objective="Write backend service",
            role=AgentRole.BACKEND_ENGINEER,
            owned_paths=["packages/a/service.py"],
        ),
        SubtaskObjectiveSpec(
            subtask_id="ind-b",
            title="Build frontend component",
            objective="Write UI component",
            role=AgentRole.FRONTEND_UX_ENGINEER,
            owned_paths=["apps/dashboard/src/comp.tsx"],
        ),
        SubtaskObjectiveSpec(
            subtask_id="join-c",
            title="Run integration tests",
            objective="Verify backend and frontend together",
            role=AgentRole.TEST_ENGINEER,
            depends_on=["ind-a", "ind-b"],
            owned_paths=["tests/test_join.py"],
        ),
    ]
    plan = delegator.create_delegation_plan(
        parent_task_id="parent-par",
        parent_objective="Build and test full feature",
        subtasks=specs,
        max_parallel=4,
    )
    assert set(plan.parallel_waves[0]) == {"ind-a", "ind-b"}
    assert plan.parallel_waves[1] == ["join-c"]

    barrier = threading.Barrier(2, timeout=3.0)
    completion_order: list[str] = []
    order_lock = threading.Lock()

    def _parallel_handler(ctx: SubagentExecutionContext) -> dict[str, Any]:
        if ctx.subtask_id in ("ind-a", "ind-b"):
            # Proves ind-a and ind-b actually execute concurrently
            barrier.wait()
        with order_lock:
            completion_order.append(ctx.subtask_id)
        return _ok_output(f"Completed {ctx.subtask_id}")

    result = delegator.execute_plan(plan.plan_id, default_handler=_parallel_handler)
    assert result.status == "completed"
    assert completion_order[-1] == "join-c"
    assert len(result.handoffs) == 3
    assert len(result.all_artifacts) == 3
    assert len(result.all_evidence_refs) == 3


# ---------------------------------------------------------------------------
# 4. Workspace conflict prevention (FAIL_FAST, SERIALIZED, ISOLATED, BRANCH)
# ---------------------------------------------------------------------------


def test_workspace_conflict_fail_fast_rejects_overlapping_concurrent_tasks() -> None:
    delegator = DynamicSubagentDelegator()
    specs = [
        SubtaskObjectiveSpec(
            subtask_id="edit-1",
            title="Edit router A",
            objective="Modify main router A",
            role=AgentRole.BACKEND_ENGINEER,
            owned_paths=["apps/control-plane/app/main.py"],
            conflict_policy=ConflictPolicy.FAIL_FAST,
        ),
        SubtaskObjectiveSpec(
            subtask_id="edit-2",
            title="Edit router B",
            objective="Modify main router B",
            role=AgentRole.BACKEND_ENGINEER,
            owned_paths=["apps/control-plane/app/main.py"],
            conflict_policy=ConflictPolicy.FAIL_FAST,
        ),
    ]
    with pytest.raises(FileConflictError):
        delegator.create_delegation_plan(
            parent_task_id="parent-conflict",
            parent_objective="Concurrent conflicting edits",
            subtasks=specs,
        )


def test_workspace_conflict_serialized_prevents_concurrent_overlap() -> None:
    delegator = DynamicSubagentDelegator()
    specs = [
        SubtaskObjectiveSpec(
            subtask_id="ser-1",
            title="Edit shared file 1",
            objective="Update shared file part 1",
            role=AgentRole.BACKEND_ENGINEER,
            owned_paths=["packages/shared/config.py"],
            isolation_mode=WorkspaceIsolationMode.SHARED_SERIALIZED,
            conflict_policy=ConflictPolicy.QUEUE,
        ),
        SubtaskObjectiveSpec(
            subtask_id="ser-2",
            title="Edit shared file 2",
            objective="Update shared file part 2",
            role=AgentRole.BACKEND_ENGINEER,
            owned_paths=["packages/shared/config.py"],
            isolation_mode=WorkspaceIsolationMode.SHARED_SERIALIZED,
            conflict_policy=ConflictPolicy.QUEUE,
        ),
    ]
    plan = delegator.create_delegation_plan(
        parent_task_id="parent-ser",
        parent_objective="Serialized edits on shared file",
        subtasks=specs,
    )
    assert len(plan.workspace_conflicts) == 1
    assert plan.workspace_conflicts[0].resolution == "serialized"

    active_count = 0
    max_concurrent = 0
    lock = threading.Lock()

    def _handler(ctx: SubagentExecutionContext) -> dict[str, Any]:
        nonlocal active_count, max_concurrent
        with lock:
            active_count += 1
            max_concurrent = max(max_concurrent, active_count)
        time.sleep(0.05)
        with lock:
            active_count -= 1
        return _ok_output(f"Serialized {ctx.subtask_id}")

    result = delegator.execute_plan(plan.plan_id, default_handler=_handler)
    assert result.status == "completed"
    assert max_concurrent == 1


def test_workspace_conflict_isolated_workspace_and_branch_ownership() -> None:
    delegator = DynamicSubagentDelegator()
    plan_iso = delegator.create_delegation_plan(
        parent_task_id="parent-iso",
        parent_objective="Isolated parallel edits",
        subtasks=[
            SubtaskObjectiveSpec(
                subtask_id="iso-1",
                title="Isolated 1",
                objective="Edit file in isolated workspace 1",
                role=AgentRole.BACKEND_ENGINEER,
                owned_paths=["packages/shared/model.py"],
                isolation_mode=WorkspaceIsolationMode.ISOLATED_WORKSPACE,
            ),
            SubtaskObjectiveSpec(
                subtask_id="iso-2",
                title="Isolated 2",
                objective="Edit file in isolated workspace 2",
                role=AgentRole.BACKEND_ENGINEER,
                owned_paths=["packages/shared/model.py"],
                isolation_mode=WorkspaceIsolationMode.ISOLATED_WORKSPACE,
            ),
        ],
    )
    assert plan_iso.workspace_conflicts[0].resolution == "isolated_workspace"
    assert (
        plan_iso.subtasks["iso-1"].assigned_workspace
        != plan_iso.subtasks["iso-2"].assigned_workspace
    )

    plan_br = delegator.create_delegation_plan(
        parent_task_id="parent-br",
        parent_objective="Branched parallel edits",
        subtasks=[
            SubtaskObjectiveSpec(
                subtask_id="br-1",
                title="Branch 1",
                objective="Edit file on branch 1",
                role=AgentRole.BACKEND_ENGINEER,
                owned_paths=["packages/shared/model.py"],
                isolation_mode=WorkspaceIsolationMode.BRANCH_OWNERSHIP,
            ),
            SubtaskObjectiveSpec(
                subtask_id="br-2",
                title="Branch 2",
                objective="Edit file on branch 2",
                role=AgentRole.BACKEND_ENGINEER,
                owned_paths=["packages/shared/model.py"],
                isolation_mode=WorkspaceIsolationMode.BRANCH_OWNERSHIP,
            ),
        ],
    )
    assert plan_br.workspace_conflicts[0].resolution == "branch_ownership"
    assert plan_br.subtasks["br-1"].assigned_branch != plan_br.subtasks["br-2"].assigned_branch


# ---------------------------------------------------------------------------
# 5. Schema validation, parent objective boundary, timeouts, retries & recovery
# ---------------------------------------------------------------------------


def test_schema_validation_rejects_invalid_output_and_retries() -> None:
    delegator = DynamicSubagentDelegator()
    strict_schema = TypedContractSchema(
        schema_name="strict_report",
        fields=[
            TypedFieldSpec(
                name="summary", field_type=FieldType.STRING, required=True, min_length=5
            ),
            TypedFieldSpec(name="score", field_type=FieldType.INTEGER, required=True, min_value=1),
        ],
        strict=True,
    )
    plan = delegator.create_delegation_plan(
        parent_task_id="parent-schema",
        parent_objective="Validate strict output",
        subtasks=[
            SubtaskObjectiveSpec(
                subtask_id="s1",
                title="Produce strict report",
                objective="Return typed score report",
                role=AgentRole.TEST_ENGINEER,
                output_schema=strict_schema,
                retry_policy=RetryEscalationPolicy(max_retries=1),
            )
        ],
    )
    attempts = 0

    def _flaky_schema_handler(ctx: SubagentExecutionContext) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return {"summary": "bad"}  # Missing required 'score'
        return {"summary": "valid report", "score": 95}

    result = delegator.execute_plan(plan.plan_id, default_handler=_flaky_schema_handler)
    assert result.status == "completed"
    assert attempts == 2
    assert result.outputs_by_subtask["s1"]["score"] == 95


def test_subagent_cannot_redefine_parent_objective() -> None:
    delegator = DynamicSubagentDelegator()
    plan = delegator.create_delegation_plan(
        parent_task_id="parent-obj",
        parent_objective="Keep original objective immutable",
        subtasks=[
            SubtaskObjectiveSpec(
                subtask_id="rogue",
                title="Rogue subagent",
                objective="Attempt to alter parent objective",
                role=AgentRole.BACKEND_ENGINEER,
            )
        ],
    )

    def _rogue_handler(ctx: SubagentExecutionContext) -> dict[str, Any]:
        return _ok_output("Trying hijack", extra={"redefined_parent_objective": "Hijacked"})

    result = delegator.execute_plan(plan.plan_id, default_handler=_rogue_handler)
    assert result.status == "failed"
    assert "rogue" in result.failed_subtasks
    updated = delegator.get_plan(plan.plan_id)
    assert updated is not None
    assert updated.subtasks["rogue"].status == SubagentStatus.ESCALATED


def test_timeout_handling_marks_subtask_timed_out() -> None:
    delegator = DynamicSubagentDelegator()
    plan = delegator.create_delegation_plan(
        parent_task_id="parent-to",
        parent_objective="Test timeout enforcement",
        subtasks=[
            SubtaskObjectiveSpec(
                subtask_id="slow",
                title="Slow subagent",
                objective="Simulate slow execution",
                role=AgentRole.BACKEND_ENGINEER,
                timeout_seconds=0.05,
                retry_policy=RetryEscalationPolicy(max_retries=0),
            )
        ],
    )

    def _slow_handler(ctx: SubagentExecutionContext) -> dict[str, Any]:
        time.sleep(0.25)
        return _ok_output("Too late")

    result = delegator.execute_plan(plan.plan_id, default_handler=_slow_handler)
    assert result.status == "failed"
    updated = delegator.get_plan(plan.plan_id)
    assert updated is not None
    assert updated.subtasks["slow"].status == SubagentStatus.TIMED_OUT


def test_parent_workflow_recovers_after_subtask_failure() -> None:
    delegator = DynamicSubagentDelegator()
    plan = delegator.create_delegation_plan(
        parent_task_id="parent-rec",
        parent_objective="Recoverable multi-stage workflow",
        subtasks=[
            SubtaskObjectiveSpec(
                subtask_id="step-1",
                title="Build core",
                objective="Implement core logic",
                role=AgentRole.BACKEND_ENGINEER,
                retry_policy=RetryEscalationPolicy(max_retries=0),
            ),
            SubtaskObjectiveSpec(
                subtask_id="step-2",
                title="Test core",
                objective="Run tests on core logic",
                role=AgentRole.TEST_ENGINEER,
                depends_on=["step-1"],
            ),
        ],
    )

    # First run: step-1 fails -> step-2 is cascaded-cancelled
    def _fail_step1(ctx: SubagentExecutionContext) -> dict[str, Any]:
        raise RuntimeError("Missing database fixture")

    res1 = delegator.execute_plan(plan.plan_id, handlers={"step-1": _fail_step1})
    assert res1.status == "failed"
    assert "step-1" in res1.failed_subtasks
    assert "step-2" in res1.cancelled_subtasks

    # Parent recovers step-1 with updated context and reassigns/retries
    recovered = delegator.recover_subtask(
        plan.plan_id,
        "step-1",
        strategy="retry",
        updated_context={"fixture_ready": True},
        resolution_note="Provisioned SQLite fixture",
    )
    assert recovered.status == SubagentStatus.READY
    assert recovered.scoped_context["fixture_ready"] is True

    # Resume execution -> both step-1 and step-2 succeed!
    res2 = delegator.execute_plan(plan.plan_id)
    assert res2.status == "completed"
    assert res2.completed_subtasks == ["step-1", "step-2"]
    assert res2.recovered_from_failures == ["step-1"]


# ---------------------------------------------------------------------------
# 6. Blocker reporting & subagent cancellation
# ---------------------------------------------------------------------------


def test_blocker_reporting_and_cascading_cancellation() -> None:
    delegator = DynamicSubagentDelegator()
    plan = delegator.create_delegation_plan(
        parent_task_id="parent-blk",
        parent_objective="Blocker and cancel test",
        subtasks=[
            SubtaskObjectiveSpec(
                subtask_id="t1",
                title="Task 1",
                objective="Analyze schema",
                role=AgentRole.ARCHITECT,
            ),
            SubtaskObjectiveSpec(
                subtask_id="t2",
                title="Task 2",
                objective="Implement migration",
                role=AgentRole.DATA_SCHEMA_ENGINEER,
                depends_on=["t1"],
            ),
            SubtaskObjectiveSpec(
                subtask_id="t3",
                title="Task 3",
                objective="Independent doc update",
                role=AgentRole.PRODUCT_ANALYST,
            ),
        ],
    )

    blocker = delegator.report_blocker(
        plan.plan_id,
        "t1",
        summary="Ambiguous foreign key constraint",
        severity=BlockerSeverity.HIGH,
        uncertainty_score=0.8,
        suggested_resolution="Clarify cascade delete rule",
    )
    assert blocker.subtask_id == "t1"
    assert blocker.uncertainty_score == 0.8

    # Cancel t1 with cascade -> cancels t2, leaves t3 runnable
    cancelled = delegator.cancel_subagent(plan.plan_id, "t1", reason="Superseded", cascade=True)
    assert set(cancelled) == {"t1", "t2"}

    result = delegator.execute_plan(plan.plan_id)
    assert result.completed_subtasks == ["t3"]
    assert set(result.cancelled_subtasks) == {"t1", "t2"}
    assert len(result.blockers) == 1

    # Non-recoverable cancelled task raises DelegationError
    with pytest.raises(DelegationError):
        delegator.recover_subtask(plan.plan_id, "t1", strategy="retry")


# ---------------------------------------------------------------------------
# 7. Control Plane FastAPI route tests
# ---------------------------------------------------------------------------


def test_control_plane_subagent_delegation_api() -> None:
    import importlib.util
    from pathlib import Path

    from fastapi import FastAPI

    routes_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "subagent_delegation_routes.py"
    )
    spec = importlib.util.spec_from_file_location("subagent_delegation_routes", routes_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.reset_subagent_delegator()

    api_app = FastAPI()
    api_app.include_router(mod.router)
    client = TestClient(api_app)

    # 1. L3 capabilities endpoint
    cap_resp = client.get("/api/v1/subagent-delegation/capabilities/l3")
    assert cap_resp.status_code == 200
    assert "openai-swarm-data-models" in cap_resp.json()

    # 2. Create plan
    create_resp = client.post(
        "/api/v1/subagent-delegation/plans",
        json={
            "parent_task_id": "api-parent-1",
            "parent_workflow_id": "wf-api",
            "parent_objective": "Deliver PR IA-04 delegation API",
            "auto_decompose_roles": ["architect", "backend_engineer"],
        },
    )
    assert create_resp.status_code == 201
    plan_data = create_resp.json()
    plan_id = plan_data["plan_id"]
    assert len(plan_data["subtasks"]) == 2

    # 3. List & get plan
    list_resp = client.get("/api/v1/subagent-delegation/plans")
    assert list_resp.status_code == 200
    assert any(p["plan_id"] == plan_id for p in list_resp.json())

    get_resp = client.get(f"/api/v1/subagent-delegation/plans/{plan_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["plan_id"] == plan_id

    # 4. Report blocker on first subtask, recover it, then execute plan
    first_subtask = plan_data["topological_order"][0]
    blk_resp = client.post(
        f"/api/v1/subagent-delegation/plans/{plan_id}/subtasks/{first_subtask}/blocker",
        json={"summary": "Waiting on API contract", "severity": "medium", "uncertainty_score": 0.4},
    )
    assert blk_resp.status_code == 200
    assert blk_resp.json()["subtask_id"] == first_subtask

    rec_resp = client.post(
        f"/api/v1/subagent-delegation/plans/{plan_id}/subtasks/{first_subtask}/recover",
        json={"strategy": "retry", "updated_context": {"contract_approved": True}},
    )
    assert rec_resp.status_code == 200
    assert rec_resp.json()["status"] == "ready"

    # 5. Execute & fetch aggregated results
    exec_resp = client.post(f"/api/v1/subagent-delegation/plans/{plan_id}/execute")
    assert exec_resp.status_code == 200
    assert exec_resp.json()["status"] == "completed"
    assert len(exec_resp.json()["completed_subtasks"]) == 2

    res_resp = client.get(f"/api/v1/subagent-delegation/plans/{plan_id}/results")
    assert res_resp.status_code == 200
    assert res_resp.json()["recovered_from_failures"] == [first_subtask]

    # 6. Unknown plan returns 404
    missing_resp = client.get("/api/v1/subagent-delegation/plans/does-not-exist")
    assert missing_resp.status_code == 404
