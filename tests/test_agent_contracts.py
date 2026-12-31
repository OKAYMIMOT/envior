"""Unit and Control Plane API tests for P7-04 Agent Contracts and Role Specialization."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.agent_orchestration.agent_contracts import (
    L3_VERIFIED_CAPABILITIES,
    ROLE_REGISTRY,
    AgentContractEngine,
    FileConflictError,
    IndependentReviewError,
    validate_typed_payload,
)
from packages.agent_orchestration.task_assignment import (
    BudgetExceededError,
    ContractValidationError,
    ExecutionUsage,
    ScopeViolationError,
    TaskBudget,
)
from packages.common_models.agent_contracts import (
    AgentHandoff,
    AgentRole,
    ConflictPolicy,
    FieldType,
    IndependentReviewRequest,
    RetryEscalationPolicy,
    RetryOutcome,
    ReviewStatus,
    TaskLifecycleStatus,
    ToolPermissionScope,
    TypedContractSchema,
    TypedFieldSpec,
)
from packages.common_models.permission_boundaries import (
    Capability,
    PermissionBoundaryError,
)


def _future_deadline(minutes: int = 30) -> datetime:
    return datetime.now(UTC) + timedelta(minutes=minutes)


def _sample_input_schema() -> TypedContractSchema:
    return TypedContractSchema(
        schema_name="backend_task_input",
        fields=[
            TypedFieldSpec(
                name="spec_id", field_type=FieldType.STRING, required=True, min_length=3
            ),
            TypedFieldSpec(
                name="priority",
                field_type=FieldType.INTEGER,
                required=True,
                min_value=1,
                max_value=5,
            ),
            TypedFieldSpec(name="tags", field_type=FieldType.LIST, required=False),
        ],
        strict=True,
    )


def _sample_output_schema() -> TypedContractSchema:
    return TypedContractSchema(
        schema_name="backend_task_output",
        fields=[
            TypedFieldSpec(
                name="summary", field_type=FieldType.STRING, required=True, min_length=5
            ),
            TypedFieldSpec(
                name="files_changed", field_type=FieldType.LIST, required=True, min_length=1
            ),
            TypedFieldSpec(
                name="tests_passed", field_type=FieldType.INTEGER, required=True, min_value=1
            ),
            TypedFieldSpec(
                name="status",
                field_type=FieldType.STRING,
                required=True,
                allowed_values=["ready_for_review", "blocked"],
            ),
        ],
        strict=True,
    )


def _make_engine_and_contract(
    *,
    task_id: str = "task-be-1",
    agent_id: str = "agent-backend-1",
    role: AgentRole = AgentRole.BACKEND_ENGINEER,
    owned_paths: list[str] | None = None,
    required_evidence: list[str] | None = None,
) -> tuple[AgentContractEngine, str]:
    engine = AgentContractEngine()
    contract, _ = engine.create_contract(
        task_id=task_id,
        agent_id=agent_id,
        role=role,
        title="Implement agent contracts service",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 1},
        output_schema=_sample_output_schema(),
        deadline=_future_deadline(),
        owned_paths=owned_paths if owned_paths is not None else ["packages/agent_orchestration/"],
        required_evidence=required_evidence if required_evidence is not None else ["pytest-report"],
    )
    return engine, contract.task_id


# ---------------------------------------------------------------------------
# Role specialization & L3 capability reuse
# ---------------------------------------------------------------------------


def test_role_registry_covers_all_14_specialist_roles_with_least_privilege() -> None:
    assert len(ROLE_REGISTRY) == 14
    for role in AgentRole:
        spec = ROLE_REGISTRY[role]
        assert spec.role == role
        # No agent role may be granted host shell, secret management, or platform admin
        for prohibited in (
            Capability.EXECUTE_HOST_SHELL,
            Capability.MANAGE_SECRETS,
            Capability.ADMINISTER_PLATFORM,
        ):
            assert prohibited not in spec.default_scope.allowed_capabilities
            assert prohibited in spec.default_scope.denied_capabilities

    assert ROLE_REGISTRY[AgentRole.INDEPENDENT_VERIFIER].can_independently_verify is True
    assert ROLE_REGISTRY[AgentRole.SECURITY_REVIEWER].can_independently_verify is True
    assert ROLE_REGISTRY[AgentRole.BACKEND_ENGINEER].can_independently_verify is False
    assert ROLE_REGISTRY[AgentRole.INDEPENDENT_VERIFIER].default_scope.allow_write is False


def test_l3_verified_capabilities_registered() -> None:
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
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == expected
    assert all(v["maturity"] == "L3" for v in L3_VERIFIED_CAPABILITIES.values())


# ---------------------------------------------------------------------------
# Typed task inputs and outputs (Acceptance: invalid agent output is rejected)
# ---------------------------------------------------------------------------


def test_typed_payload_validation_enforces_types_bounds_and_strict_mode() -> None:
    schema = _sample_input_schema()
    assert (
        validate_typed_payload(schema, {"spec_id": "P7-04", "priority": 2}, direction="input") == []
    )

    # Bool must NOT satisfy INTEGER
    errs = validate_typed_payload(schema, {"spec_id": "P7-04", "priority": True}, direction="input")
    assert any("expected type 'integer'" in e for e in errs)

    # Strict mode rejects unexpected fields
    errs = validate_typed_payload(
        schema, {"spec_id": "P7-04", "priority": 2, "extra": "nope"}, direction="input"
    )
    assert any("Unexpected" in e for e in errs)

    # Numeric bounds & min_length
    errs = validate_typed_payload(schema, {"spec_id": "P7", "priority": 9}, direction="input")
    assert len(errs) == 2


def test_invalid_agent_output_is_rejected_and_marks_contract_rejected() -> None:
    engine, task_id = _make_engine_and_contract()
    with pytest.raises(
        ContractValidationError, match="Missing required output field|allowed values"
    ):
        engine.complete_task(
            task_id,
            output_payload={
                "summary": "Done",  # too short (<5)
                "files_changed": [],  # too short (<1)
                "tests_passed": "ten",  # wrong type
                "status": "self_approved",  # not in allowed_values
            },
            usage=ExecutionUsage(
                tokens_used=500, cost_usd=0.05, steps_taken=3, elapsed_seconds=10.0
            ),
            evidence_artifacts=["pytest-report"],
        )
    contract = engine.get_contract(task_id)
    assert contract is not None
    assert contract.status == TaskLifecycleStatus.REJECTED


def test_missing_required_evidence_is_rejected() -> None:
    engine, task_id = _make_engine_and_contract(required_evidence=["pytest-report", "ruff-report"])
    with pytest.raises(ContractValidationError, match="missing required evidence"):
        engine.complete_task(
            task_id,
            output_payload={
                "summary": "Implemented contract engine",
                "files_changed": ["packages/agent_orchestration/agent_contracts.py"],
                "tests_passed": 12,
                "status": "ready_for_review",
            },
            usage=ExecutionUsage(
                tokens_used=800, cost_usd=0.05, steps_taken=4, elapsed_seconds=12.0
            ),
            evidence_artifacts=["pytest-report"],
        )


def test_valid_output_marks_completed_unverified_not_verified() -> None:
    engine, task_id = _make_engine_and_contract()
    updated = engine.complete_task(
        task_id,
        output_payload={
            "summary": "Implemented contract engine",
            "files_changed": ["packages/agent_orchestration/agent_contracts.py"],
            "tests_passed": 15,
            "status": "ready_for_review",
        },
        usage=ExecutionUsage(tokens_used=1200, cost_usd=0.08, steps_taken=5, elapsed_seconds=18.0),
        evidence_artifacts=["pytest-report"],
    )
    assert updated.status == TaskLifecycleStatus.COMPLETED_UNVERIFIED


# ---------------------------------------------------------------------------
# Tool permission scopes (Acceptance: agents cannot exceed tool permissions)
# ---------------------------------------------------------------------------


def test_agent_cannot_exceed_tool_permissions() -> None:
    engine, task_id = _make_engine_and_contract()

    # Allowed tool, action, and owned write path succeeds
    assert (
        engine.authorize_tool_call(
            task_id,
            tool="edit_file",
            action="write",
            target_path="packages/agent_orchestration/agent_contracts.py",
            is_write=True,
        )
        is True
    )

    # Explicitly denied tool rejected
    with pytest.raises(ScopeViolationError, match="explicitly denied"):
        engine.authorize_tool_call(task_id, tool="shell_exec", action="read")

    # Tool outside allowed_tools rejected
    with pytest.raises(ScopeViolationError, match="outside allowed tools"):
        engine.authorize_tool_call(task_id, tool="web_search", action="read")

    # Network access rejected for backend_engineer (allow_network=False)
    with pytest.raises(ScopeViolationError, match="network"):
        engine.authorize_tool_call(task_id, tool="read_file", action="read", uses_network=True)

    # Write outside owned paths rejected
    with pytest.raises(ScopeViolationError, match="outside task .* owned paths"):
        engine.authorize_tool_call(
            task_id,
            tool="edit_file",
            action="write",
            target_path="packages/common_models/lifecycle.py",
            is_write=True,
        )

    # Protected path write rejected even if somehow listed in owned paths
    engine2 = AgentContractEngine()
    engine2.create_contract(
        task_id="task-protected",
        agent_id="agent-backend-2",
        role=AgentRole.BACKEND_ENGINEER,
        title="Try protected edit",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 1},
        output_schema=_sample_output_schema(),
        deadline=_future_deadline(),
        owned_paths=["apps/control-plane/app/auth.py"],
    )
    with pytest.raises(PermissionBoundaryError, match="protected path"):
        engine2.authorize_tool_call(
            "task-protected",
            tool="edit_file",
            action="write",
            target_path="apps/control-plane/app/auth.py",
            is_write=True,
        )


def test_read_only_role_cannot_write_and_prohibited_capabilities_blocked() -> None:
    engine = AgentContractEngine()
    engine.create_contract(
        task_id="task-arch-1",
        agent_id="agent-arch-1",
        role=AgentRole.ARCHITECT,
        title="Design contracts",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 1},
        output_schema=_sample_output_schema(),
        deadline=_future_deadline(),
    )
    with pytest.raises(ScopeViolationError, match="explicitly denied|read-only"):
        engine.authorize_tool_call(
            "task-arch-1",
            tool="write_file",
            action="write",
            target_path="packages/agent_orchestration/foo.py",
            is_write=True,
        )

    bad_scope = ToolPermissionScope(
        allowed_tools=["read_file"],
        allowed_actions=["read"],
        allowed_capabilities=[Capability.READ_REPO, Capability.EXECUTE_HOST_SHELL],
    )
    with pytest.raises(PermissionBoundaryError, match="prohibited capability"):
        engine.create_contract(
            task_id="task-bad-cap",
            agent_id="agent-evil",
            role=AgentRole.BACKEND_ENGINEER,
            title="Escalate privileges",
            input_schema=_sample_input_schema(),
            input_payload={"spec_id": "P7-04", "priority": 1},
            output_schema=_sample_output_schema(),
            deadline=_future_deadline(),
            tool_scope=bad_scope,
        )


# ---------------------------------------------------------------------------
# File ownership and conflict policy
# ---------------------------------------------------------------------------


def test_file_ownership_conflict_policies() -> None:
    engine, _ = _make_engine_and_contract(
        task_id="task-own-1",
        owned_paths=["packages/agent_orchestration/"],
    )

    # FAIL_FAST blocks overlapping nested file
    with pytest.raises(FileConflictError) as exc_info:
        engine.create_contract(
            task_id="task-own-2",
            agent_id="agent-backend-2",
            role=AgentRole.BACKEND_ENGINEER,
            title="Conflicting edit",
            input_schema=_sample_input_schema(),
            input_payload={"spec_id": "P7-04", "priority": 2},
            output_schema=_sample_output_schema(),
            deadline=_future_deadline(),
            owned_paths=["packages/agent_orchestration/agent_contracts.py"],
            conflict_policy=ConflictPolicy.FAIL_FAST,
        )
    assert len(exc_info.value.conflicts) == 1
    assert exc_info.value.conflicts[0].owning_task_id == "task-own-1"

    # ESCALATE creates escalated contract with conflict metadata
    esc_contract, esc_conflicts = engine.create_contract(
        task_id="task-own-3",
        agent_id="agent-backend-3",
        role=AgentRole.BACKEND_ENGINEER,
        title="Escalated conflict",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 2},
        output_schema=_sample_output_schema(),
        deadline=_future_deadline(),
        owned_paths=["packages/agent_orchestration/task_assignment.py"],
        conflict_policy=ConflictPolicy.ESCALATE,
    )
    assert esc_contract.status == TaskLifecycleStatus.ESCALATED
    assert esc_conflicts[0].resolution == "escalated"

    # QUEUE queues without raising
    queued_contract, queued_conflicts = engine.create_contract(
        task_id="task-own-4",
        agent_id="agent-backend-4",
        role=AgentRole.BACKEND_ENGINEER,
        title="Queued conflict",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 3},
        output_schema=_sample_output_schema(),
        deadline=_future_deadline(),
        owned_paths=["packages/agent_orchestration/"],
        conflict_policy=ConflictPolicy.QUEUE,
    )
    assert queued_contract.status == TaskLifecycleStatus.ASSIGNED
    assert queued_conflicts[0].resolution == "queued"

    # Release and re-claim succeeds
    assert engine.release_files("task-own-1") is True
    _, no_conflicts = engine.create_contract(
        task_id="task-own-5",
        agent_id="agent-backend-5",
        role=AgentRole.BACKEND_ENGINEER,
        title="Reclaimed after release",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 1},
        output_schema=_sample_output_schema(),
        deadline=_future_deadline(),
        owned_paths=["packages/agent_orchestration/agent_contracts.py"],
    )
    assert no_conflicts == []


# ---------------------------------------------------------------------------
# Budget, deadline, retry, and escalation
# ---------------------------------------------------------------------------


def test_budget_and_deadline_enforcement() -> None:
    engine = AgentContractEngine()
    deadline = _future_deadline(10)
    engine.create_contract(
        task_id="task-budget-1",
        agent_id="agent-be-1",
        role=AgentRole.BACKEND_ENGINEER,
        title="Tight budget task",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 1},
        output_schema=_sample_output_schema(),
        deadline=deadline,
        budget=TaskBudget(
            max_tokens=1000, max_cost_usd=0.10, max_steps=5, max_duration_seconds=60.0
        ),
    )

    with pytest.raises(BudgetExceededError, match="max_tokens"):
        engine.complete_task(
            "task-budget-1",
            output_payload={
                "summary": "Too expensive",
                "files_changed": ["a.py"],
                "tests_passed": 1,
                "status": "ready_for_review",
            },
            usage=ExecutionUsage(
                tokens_used=2500, cost_usd=0.05, steps_taken=2, elapsed_seconds=5.0
            ),
        )

    with pytest.raises(ScopeViolationError, match="after deadline"):
        engine.complete_task(
            "task-budget-1",
            output_payload={
                "summary": "Too late",
                "files_changed": ["a.py"],
                "tests_passed": 1,
                "status": "ready_for_review",
            },
            usage=ExecutionUsage(
                tokens_used=500, cost_usd=0.02, steps_taken=2, elapsed_seconds=5.0
            ),
            now=deadline + timedelta(seconds=1),
        )


def test_retry_and_escalation_policy() -> None:
    engine = AgentContractEngine()
    engine.create_contract(
        task_id="task-retry-1",
        agent_id="agent-be-1",
        role=AgentRole.BACKEND_ENGINEER,
        title="Flaky task",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 1},
        output_schema=_sample_output_schema(),
        deadline=_future_deadline(),
        retry_policy=RetryEscalationPolicy(
            max_retries=2,
            backoff_seconds=4.0,
            backoff_multiplier=2.0,
            escalation_target="architect",
        ),
    )

    d1 = engine.evaluate_failure(
        "task-retry-1", error_category="timeout", error_message="timed out"
    )
    assert d1.outcome == RetryOutcome.RETRY
    assert d1.next_backoff_seconds == 4.0

    d2 = engine.evaluate_failure(
        "task-retry-1", error_category="timeout", error_message="timed out again"
    )
    assert d2.outcome == RetryOutcome.RETRY
    assert d2.next_backoff_seconds == 8.0

    d3 = engine.evaluate_failure(
        "task-retry-1", error_category="timeout", error_message="still failing"
    )
    assert d3.outcome == RetryOutcome.ESCALATE
    assert d3.escalate_to == "architect"
    assert d3.requires_human_approval is True

    # Immediate escalation on permission_violation
    engine.create_contract(
        task_id="task-perm-esc",
        agent_id="agent-be-2",
        role=AgentRole.BACKEND_ENGINEER,
        title="Security escalation",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 1},
        output_schema=_sample_output_schema(),
        deadline=_future_deadline(),
    )
    d_sec = engine.evaluate_failure(
        "task-perm-esc",
        error_category="permission_violation",
        error_message="attempted shell_exec",
    )
    assert d_sec.outcome == RetryOutcome.ESCALATE
    assert d_sec.requires_human_approval is True


# ---------------------------------------------------------------------------
# Handoff validation
# ---------------------------------------------------------------------------


def test_handoff_validation_and_ownership_transfer() -> None:
    engine = AgentContractEngine()
    shared_schema = _sample_output_schema()

    engine.create_contract(
        task_id="task-prod",
        agent_id="agent-be-1",
        role=AgentRole.BACKEND_ENGINEER,
        title="Build feature",
        input_schema=_sample_input_schema(),
        input_payload={"spec_id": "P7-04", "priority": 1},
        output_schema=shared_schema,
        deadline=_future_deadline(),
        owned_paths=["packages/agent_orchestration/agent_contracts.py"],
        required_evidence=["pytest-report"],
    )
    engine.create_contract(
        task_id="task-cons",
        agent_id="agent-test-1",
        role=AgentRole.TEST_ENGINEER,
        title="Write regression tests",
        input_schema=shared_schema,
        input_payload={
            "summary": "Initial handoff seed",
            "files_changed": ["packages/agent_orchestration/agent_contracts.py"],
            "tests_passed": 1,
            "status": "ready_for_review",
        },
        output_schema=shared_schema,
        deadline=_future_deadline(),
        owned_paths=["tests/test_agent_contracts.py"],
    )

    # Invalid handoff (missing evidence and invalid payload) rejected
    bad_result = engine.validate_and_record_handoff(
        AgentHandoff(
            handoff_id="ho-bad",
            from_task_id="task-prod",
            from_agent_id="agent-be-1",
            from_role=AgentRole.BACKEND_ENGINEER,
            to_task_id="task-cons",
            to_agent_id="agent-test-1",
            to_role=AgentRole.TEST_ENGINEER,
            payload={"summary": "ok"},
            evidence_refs=[],
        )
    )
    assert bad_result.valid is False
    assert len(bad_result.errors) >= 2

    # Valid handoff succeeds and transfers file ownership
    good_result = engine.validate_and_record_handoff(
        AgentHandoff(
            handoff_id="ho-good",
            from_task_id="task-prod",
            from_agent_id="agent-be-1",
            from_role=AgentRole.BACKEND_ENGINEER,
            to_task_id="task-cons",
            to_agent_id="agent-test-1",
            to_role=AgentRole.TEST_ENGINEER,
            payload={
                "summary": "Backend engine complete",
                "files_changed": ["packages/agent_orchestration/agent_contracts.py"],
                "tests_passed": 10,
                "status": "ready_for_review",
            },
            evidence_refs=["pytest-report"],
            transfer_file_ownership=True,
        )
    )
    assert good_result.valid is True
    assert good_result.transferred_paths == ["packages/agent_orchestration/agent_contracts.py"]
    cons_contract = engine.get_contract("task-cons")
    assert cons_contract is not None
    assert "packages/agent_orchestration/agent_contracts.py" in cons_contract.owned_paths


# ---------------------------------------------------------------------------
# Independent review role (separation of duties)
# ---------------------------------------------------------------------------


def test_independent_review_blocks_self_review_and_non_verifiers() -> None:
    engine, task_id = _make_engine_and_contract(
        task_id="task-rev-1",
        agent_id="agent-be-1",
        required_evidence=["pytest-report"],
    )
    engine.complete_task(
        task_id,
        output_payload={
            "summary": "Ready for independent verification",
            "files_changed": ["packages/agent_orchestration/agent_contracts.py"],
            "tests_passed": 18,
            "status": "ready_for_review",
        },
        usage=ExecutionUsage(tokens_used=1000, cost_usd=0.05, steps_taken=4, elapsed_seconds=10.0),
        evidence_artifacts=["pytest-report"],
    )

    # Non-verifier role rejected
    with pytest.raises(IndependentReviewError, match="not authorized"):
        engine.submit_independent_review(
            IndependentReviewRequest(
                review_id="rev-bad-role",
                task_id=task_id,
                reviewer_agent_id="agent-be-2",
                reviewer_role=AgentRole.BACKEND_ENGINEER,
                status=ReviewStatus.APPROVED,
                verified_evidence_refs=["pytest-report"],
            )
        )

    # Author attempting self-review even claiming independent_verifier role rejected
    with pytest.raises(IndependentReviewError, match="cannot independently verify its own task"):
        engine.submit_independent_review(
            IndependentReviewRequest(
                review_id="rev-self",
                task_id=task_id,
                reviewer_agent_id="agent-be-1",
                reviewer_role=AgentRole.INDEPENDENT_VERIFIER,
                status=ReviewStatus.APPROVED,
                verified_evidence_refs=["pytest-report"],
            )
        )

    # Approval without verifying required evidence rejected
    with pytest.raises(IndependentReviewError, match="without verifying required evidence"):
        engine.submit_independent_review(
            IndependentReviewRequest(
                review_id="rev-no-ev",
                task_id=task_id,
                reviewer_agent_id="agent-verifier-1",
                reviewer_role=AgentRole.INDEPENDENT_VERIFIER,
                status=ReviewStatus.APPROVED,
                verified_evidence_refs=[],
            )
        )

    # Legitimate independent verifier approves -> VERIFIED and releases ownership
    verdict = engine.submit_independent_review(
        IndependentReviewRequest(
            review_id="rev-ok",
            task_id=task_id,
            reviewer_agent_id="agent-verifier-1",
            reviewer_role=AgentRole.INDEPENDENT_VERIFIER,
            status=ReviewStatus.APPROVED,
            verified_evidence_refs=["pytest-report"],
            notes="All unit tests and permission boundaries verified.",
        )
    )
    assert verdict.status == ReviewStatus.APPROVED
    contract = engine.get_contract(task_id)
    assert contract is not None
    assert contract.status == TaskLifecycleStatus.VERIFIED
    assert engine.list_ownership_claims() == []


# ---------------------------------------------------------------------------
# FastAPI Control Plane API route tests
# ---------------------------------------------------------------------------


def _get_api_client() -> TestClient:
    import importlib.util

    from fastapi import FastAPI

    routes_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "agent_contracts_routes.py"
    )
    spec = importlib.util.spec_from_file_location("agent_contracts_routes", routes_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.reset_agent_contract_engine()

    app = FastAPI()
    app.include_router(mod.router)
    return TestClient(app)


def test_control_plane_agent_contracts_api_end_to_end() -> None:
    client = _get_api_client()

    # L3 capabilities & specialist roles
    resp_caps = client.get("/api/v1/agent-contracts/capabilities/l3")
    assert resp_caps.status_code == 200
    assert "openai-swarm-data-models" in resp_caps.json()

    resp_roles = client.get("/api/v1/agent-contracts/roles")
    assert resp_roles.status_code == 200
    assert len(resp_roles.json()) == 14

    # Create contract
    create_payload = {
        "task_id": "api-task-1",
        "agent_id": "api-agent-be",
        "role": "backend_engineer",
        "title": "API bounded task",
        "input_schema": _sample_input_schema().model_dump(mode="json"),
        "input_payload": {"spec_id": "P7-04", "priority": 1},
        "output_schema": _sample_output_schema().model_dump(mode="json"),
        "deadline": _future_deadline().isoformat(),
        "owned_paths": ["packages/agent_orchestration/"],
        "required_evidence": ["pytest-report"],
    }
    resp_create = client.post("/api/v1/agent-contracts/contracts", json=create_payload)
    assert resp_create.status_code == 201
    assert resp_create.json()["contract"]["status"] == "assigned"

    # Tool permission enforcement (allowed -> 200, denied -> 403)
    resp_ok = client.post(
        "/api/v1/agent-contracts/contracts/api-task-1/authorize-tool",
        json={
            "tool": "edit_file",
            "action": "write",
            "target_path": "packages/agent_orchestration/agent_contracts.py",
            "is_write": True,
        },
    )
    assert resp_ok.status_code == 200
    assert resp_ok.json()["authorized"] is True

    resp_denied = client.post(
        "/api/v1/agent-contracts/contracts/api-task-1/authorize-tool",
        json={"tool": "shell_exec", "action": "read"},
    )
    assert resp_denied.status_code == 403

    # Invalid output -> 422
    resp_bad_out = client.post(
        "/api/v1/agent-contracts/contracts/api-task-1/complete",
        json={
            "output_payload": {"summary": "bad"},
            "usage": {
                "tokens_used": 100,
                "cost_usd": 0.01,
                "steps_taken": 1,
                "elapsed_seconds": 1.0,
            },
            "evidence_artifacts": ["pytest-report"],
        },
    )
    assert resp_bad_out.status_code == 422

    # Valid output -> 200 completed_unverified
    resp_good_out = client.post(
        "/api/v1/agent-contracts/contracts/api-task-1/complete",
        json={
            "output_payload": {
                "summary": "Clean implementation complete",
                "files_changed": ["packages/agent_orchestration/agent_contracts.py"],
                "tests_passed": 20,
                "status": "ready_for_review",
            },
            "usage": {
                "tokens_used": 400,
                "cost_usd": 0.03,
                "steps_taken": 3,
                "elapsed_seconds": 5.0,
            },
            "evidence_artifacts": ["pytest-report"],
        },
    )
    assert resp_good_out.status_code == 200
    assert resp_good_out.json()["status"] == "completed_unverified"

    # Self-review -> 403
    resp_self_rev = client.post(
        "/api/v1/agent-contracts/contracts/api-task-1/independent-review",
        json={
            "review_id": "api-rev-self",
            "task_id": "api-task-1",
            "reviewer_agent_id": "api-agent-be",
            "reviewer_role": "independent_verifier",
            "status": "approved",
            "verified_evidence_refs": ["pytest-report"],
        },
    )
    assert resp_self_rev.status_code == 403

    # Independent review -> 201 and task becomes verified
    resp_rev = client.post(
        "/api/v1/agent-contracts/contracts/api-task-1/independent-review",
        json={
            "review_id": "api-rev-1",
            "task_id": "api-task-1",
            "reviewer_agent_id": "api-agent-verifier",
            "reviewer_role": "independent_verifier",
            "status": "approved",
            "verified_evidence_refs": ["pytest-report"],
        },
    )
    assert resp_rev.status_code == 201
    resp_get = client.get("/api/v1/agent-contracts/contracts/api-task-1")
    assert resp_get.status_code == 200
    assert resp_get.json()["status"] == "verified"
