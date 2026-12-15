"""Unit and API tests for PR IA-20 — Autonomy and Approval Manager."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.autonomy_approval import (
    AgentPermissionPolicy,
    ApprovalQueueStatus,
    AuthorizationOutcome,
    AutonomyMode,
    BudgetLimitConfig,
    OperationApprovalRule,
    OperationRequest,
    ProjectAutonomySettings,
    RiskLevel,
    RuleAction,
    ToolPermissionPolicy,
)
from workers.security.approval_gates import (
    ApprovalBypassError,
    ApprovalDeniedError,
    ApprovalRequiredError,
)
from workers.security.autonomy_approval_manager import (
    AutonomyApprovalManager,
    BudgetExceededError,
)


def test_autonomy_modes_guided_supervised_trusted() -> None:
    manager = AutonomyApprovalManager()

    # Guided mode requires approval even for low-risk operations
    manager.set_autonomy_mode("proj-1", AutonomyMode.GUIDED, updated_by="alice")
    dec_guided = manager.evaluate_operation(
        OperationRequest(
            project_id="proj-1",
            agent_id="agent-1",
            operation="read_repo",
            risk_level=RiskLevel.LOW,
        )
    )
    assert dec_guided.outcome == AuthorizationOutcome.REQUIRE_APPROVAL
    assert dec_guided.allowed is False
    assert dec_guided.approval_request_id is not None

    # Supervised autonomous allows low/medium, requires approval for high
    manager.set_autonomy_mode("proj-1", AutonomyMode.SUPERVISED_AUTONOMOUS)
    dec_low = manager.evaluate_operation(
        OperationRequest(
            project_id="proj-1",
            agent_id="agent-1",
            operation="run_tests",
            risk_level=RiskLevel.MEDIUM,
        )
    )
    assert dec_low.allowed is True
    assert dec_low.outcome == AuthorizationOutcome.ALLOW

    dec_high = manager.evaluate_operation(
        OperationRequest(
            project_id="proj-1",
            agent_id="agent-1",
            operation="deploy_staging",
            risk_level=RiskLevel.HIGH,
        )
    )
    assert dec_high.allowed is False
    assert dec_high.outcome == AuthorizationOutcome.REQUIRE_APPROVAL

    # Trusted autonomous allows high, still requires approval for critical
    manager.set_autonomy_mode("proj-1", AutonomyMode.TRUSTED_AUTONOMOUS)
    dec_trusted_high = manager.evaluate_operation(
        OperationRequest(
            project_id="proj-1",
            agent_id="agent-1",
            operation="deploy_staging",
            risk_level=RiskLevel.HIGH,
        )
    )
    assert dec_trusted_high.allowed is True

    dec_trusted_critical = manager.evaluate_operation(
        OperationRequest(
            project_id="proj-1",
            agent_id="agent-1",
            operation="drop_prod_db",
            risk_level=RiskLevel.CRITICAL,
        )
    )
    assert dec_trusted_critical.allowed is False
    assert dec_trusted_critical.outcome == AuthorizationOutcome.REQUIRE_APPROVAL


def test_project_agent_and_tool_permissions() -> None:
    manager = AutonomyApprovalManager()
    manager.set_project_settings(
        ProjectAutonomySettings(
            project_id="proj-sec",
            mode=AutonomyMode.TRUSTED_AUTONOMOUS,
            allowed_agents=["agent-a"],
            blocked_tools=["raw_shell"],
        )
    )
    manager.set_agent_policy(
        AgentPermissionPolicy(
            agent_id="agent-a",
            project_id="proj-sec",
            allowed_operations=["code.*", "test.*"],
            denied_operations=["code.force_push"],
            allowed_tools=["git_tool", "pytest_tool"],
            max_risk_level=RiskLevel.MEDIUM,
        )
    )
    manager.set_tool_policy(
        ToolPermissionPolicy(
            tool_name="git_tool",
            project_id="proj-sec",
            enabled=True,
            risk_level=RiskLevel.MEDIUM,
            requires_approval=True,
            max_calls_per_project=1,
        )
    )

    # Disallowed agent
    assert (
        manager.evaluate_operation(
            OperationRequest(project_id="proj-sec", agent_id="agent-b", operation="code.edit")
        ).outcome
        == AuthorizationOutcome.DENY
    )

    # Blocked project tool
    assert (
        manager.evaluate_operation(
            OperationRequest(
                project_id="proj-sec",
                agent_id="agent-a",
                operation="code.edit",
                tool_name="raw_shell",
            )
        ).outcome
        == AuthorizationOutcome.DENY
    )

    # Denied agent operation
    assert (
        manager.evaluate_operation(
            OperationRequest(
                project_id="proj-sec",
                agent_id="agent-a",
                operation="code.force_push",
                tool_name="git_tool",
            )
        ).outcome
        == AuthorizationOutcome.DENY
    )

    # Exceeds agent max_risk_level
    assert (
        manager.evaluate_operation(
            OperationRequest(
                project_id="proj-sec",
                agent_id="agent-a",
                operation="code.edit",
                tool_name="pytest_tool",
                risk_level=RiskLevel.HIGH,
            )
        ).outcome
        == AuthorizationOutcome.DENY
    )

    # Tool requires_approval
    dec = manager.evaluate_operation(
        OperationRequest(
            project_id="proj-sec",
            agent_id="agent-a",
            operation="code.commit",
            tool_name="git_tool",
            risk_level=RiskLevel.LOW,
        )
    )
    assert dec.outcome == AuthorizationOutcome.REQUIRE_APPROVAL


def test_operation_approval_rules_and_priority() -> None:
    manager = AutonomyApprovalManager()
    manager.set_autonomy_mode("proj-r", AutonomyMode.TRUSTED_AUTONOMOUS)
    manager.add_rule(
        OperationApprovalRule(
            rule_id="rule-deny-prod",
            name="Deny prod delete",
            project_id="proj-r",
            operation_pattern="prod.delete*",
            action=RuleAction.DENY,
            priority=10,
        )
    )
    manager.add_rule(
        OperationApprovalRule(
            rule_id="rule-approve-prod",
            name="Approve prod ops",
            project_id="proj-r",
            operation_pattern="prod.*",
            action=RuleAction.REQUIRE_APPROVAL,
            priority=20,
        )
    )

    d1 = manager.evaluate_operation(
        OperationRequest(project_id="proj-r", agent_id="a1", operation="prod.delete_table")
    )
    assert d1.outcome == AuthorizationOutcome.DENY
    assert d1.matched_rule_id == "rule-deny-prod"

    d2 = manager.evaluate_operation(
        OperationRequest(project_id="proj-r", agent_id="a1", operation="prod.deploy")
    )
    assert d2.outcome == AuthorizationOutcome.REQUIRE_APPROVAL
    assert d2.matched_rule_id == "rule-approve-prod"


def test_budget_limits_enforced_independently_of_prompts() -> None:
    manager = AutonomyApprovalManager()
    manager.set_project_settings(
        ProjectAutonomySettings(
            project_id="proj-b",
            mode=AutonomyMode.TRUSTED_AUTONOMOUS,
            budget_limits=BudgetLimitConfig(
                max_cost_usd=5.0,
                max_tokens=1000,
                max_operations=2,
                approval_threshold_usd=2.0,
            ),
        )
    )

    # Exceeds approval threshold ($2.00) -> requires approval
    dec_thresh = manager.evaluate_operation(
        OperationRequest(
            project_id="proj-b",
            agent_id="a1",
            operation="llm_call",
            estimated_cost_usd=2.5,
            estimated_tokens=100,
        )
    )
    assert dec_thresh.outcome == AuthorizationOutcome.REQUIRE_APPROVAL

    # Within threshold -> executes and records usage
    out = manager.execute_guarded(
        OperationRequest(
            project_id="proj-b",
            agent_id="a1",
            operation="llm_call",
            estimated_cost_usd=1.5,
            estimated_tokens=400,
        ),
        lambda: "ok-1",
    )
    assert out == "ok-1"

    # Exceeds hard token limit (400 + 700 > 1000) -> raises BudgetExceededError
    with pytest.raises(BudgetExceededError):
        manager.execute_guarded(
            OperationRequest(
                project_id="proj-b",
                agent_id="a1",
                operation="llm_call",
                estimated_cost_usd=0.5,
                estimated_tokens=700,
            ),
            lambda: "should-not-run",
        )


def test_approval_queue_history_and_rejection_blocks_execution() -> None:
    manager = AutonomyApprovalManager()
    manager.set_autonomy_mode("proj-q", AutonomyMode.SUPERVISED_AUTONOMOUS)

    req = OperationRequest(
        project_id="proj-q",
        agent_id="agent-x",
        operation="export_secrets",
        sensitive=True,
        risk_level=RiskLevel.MEDIUM,
    )
    dec = manager.evaluate_operation(req)
    assert dec.outcome == AuthorizationOutcome.REQUIRE_APPROVAL
    req_id = dec.approval_request_id
    assert req_id is not None

    # Non-human role cannot approve
    with pytest.raises(ApprovalBypassError):
        manager.approve_request(req_id, approver_id="bot-1", approver_role="agent")

    # Agent cannot self-approve
    with pytest.raises(ApprovalBypassError):
        manager.approve_request(req_id, approver_id="agent-x", approver_role="admin")

    # Reject the request
    rejected = manager.reject_request(
        req_id,
        reviewer_id="sec-lead",
        reviewer_role="security_officer",
        reason="Not authorized for export",
    )
    assert rejected.status == ApprovalQueueStatus.REJECTED

    # Rejected operation CANNOT execute
    executed = False

    def _side_effect() -> str:
        nonlocal executed
        executed = True
        return "ran"

    with pytest.raises(ApprovalDeniedError):
        manager.execute_guarded(
            req.model_copy(update={"approval_request_id": req_id}),
            _side_effect,
        )
    assert executed is False

    # Now queue a fresh request, approve it, and verify execution succeeds
    dec2 = manager.evaluate_operation(req)
    assert dec2.approval_request_id is not None
    manager.approve_request(
        dec2.approval_request_id,
        approver_id="sec-lead",
        approver_role="security_officer",
        note="Verified scope",
    )
    result = manager.execute_guarded(
        req.model_copy(update={"approval_request_id": dec2.approval_request_id}),
        _side_effect,
    )
    assert result == "ran"
    assert executed is True

    # Approval history recorded queued, rejected, approved, allowed, executed
    event_types = {e.event_type for e in manager.get_approval_history(project_id="proj-q")}
    assert {"queued", "rejected", "approved", "allowed", "executed"}.issubset(event_types)


def test_expired_approval_cannot_execute() -> None:
    manager = AutonomyApprovalManager(default_approval_ttl_seconds=60)
    manager.set_autonomy_mode("proj-exp", AutonomyMode.GUIDED)
    req = OperationRequest(project_id="proj-exp", agent_id="a1", operation="write_file")
    dec = manager.evaluate_operation(req)
    assert dec.approval_request_id is not None

    # Force expiration
    item = manager.get_approval_request(dec.approval_request_id)
    assert item is not None
    item.expires_at = datetime.now(UTC) - timedelta(seconds=1)

    dec_after = manager.evaluate_operation(
        req.model_copy(update={"approval_request_id": dec.approval_request_id})
    )
    assert dec_after.outcome == AuthorizationOutcome.DENY
    assert "expired" in dec_after.reason.lower()


def test_execute_guarded_raises_approval_required() -> None:
    manager = AutonomyApprovalManager()
    manager.set_autonomy_mode("proj-g", AutonomyMode.GUIDED)
    with pytest.raises(ApprovalRequiredError):
        manager.execute_guarded(
            OperationRequest(project_id="proj-g", agent_id="a1", operation="edit_code"),
            lambda: "nope",
        )


def test_control_plane_autonomy_routes() -> None:
    import sys
    from pathlib import Path

    cp_dir = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
    if cp_dir not in sys.path:
        sys.path.insert(0, cp_dir)

    from app.autonomy_approval_routes import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    r_mode = client.patch(
        "/api/v1/autonomy/projects/api-proj/mode",
        json={"mode": "guided", "updated_by": "tester"},
    )
    assert r_mode.status_code == 200
    assert r_mode.json()["mode"] == "guided"

    r_eval = client.post(
        "/api/v1/autonomy/evaluate",
        json={
            "project_id": "api-proj",
            "agent_id": "agent-api",
            "operation": "deploy",
            "sensitive": True,
        },
    )
    assert r_eval.status_code == 200
    body = r_eval.json()
    assert body["outcome"] == "require_approval"
    req_id = body["approval_request_id"]

    r_queue = client.get("/api/v1/autonomy/approvals/queue", params={"project_id": "api-proj"})
    assert r_queue.status_code == 200
    assert any(item["request_id"] == req_id for item in r_queue.json())

    r_approve = client.post(
        f"/api/v1/autonomy/approvals/{req_id}/approve",
        json={"actor_id": "human-admin", "actor_role": "admin", "note": "LGTM"},
    )
    assert r_approve.status_code == 200
    assert r_approve.json()["status"] == "approved"

    r_hist = client.get("/api/v1/autonomy/approvals/history", params={"project_id": "api-proj"})
    assert r_hist.status_code == 200
    assert len(r_hist.json()) >= 2
