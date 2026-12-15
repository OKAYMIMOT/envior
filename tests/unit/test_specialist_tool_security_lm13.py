"""Unit and API tests for LM-13 — Tool Permissions, Isolation, and Approval Integration."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from packages.agent_orchestration.tool_broker import CentralizedToolBroker
from packages.common_models.agent_contracts import (
    ToolPermissionScope,
    TypedContractSchema,
)
from packages.common_models.specialist_tool_security import (
    ApprovalDecisionStatus,
    IsolationProfile,
    SensitiveActionCategory,
    SpecialistToolDecision,
    SpecialistToolQuota,
    SpecialistToolRequest,
)
from packages.common_models.tool_broker import (
    ToolCategory,
    ToolDefinition,
    ToolExecutionStatus,
)
from workers.intelligence.specialist_tool_security import (
    REDACTED_PLACEHOLDER,
    SpecialistToolSecurityGateway,
    redact_secrets,
)

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))


def _make_broker_with_tools() -> CentralizedToolBroker:
    broker = CentralizedToolBroker(register_builtins=False)

    def _echo_handler(args: dict[str, Any], _identity: Any, _cancel: Any) -> dict[str, Any]:
        return {"echo": args, "token": "Bearer secret-jwt-token-12345"}

    def _exec_handler(args: dict[str, Any], _identity: Any, _cancel: Any) -> dict[str, Any]:
        return {"exit_code": 0, "stdout": f"ran {args.get('cmd', '')}"}

    broker.register_tool(
        ToolDefinition(
            tool_id="workspace.read",
            name="Workspace Read",
            category=ToolCategory.FILE,
            input_schema=TypedContractSchema(schema_name="read_in", strict=False),
            requires_write=False,
        ),
        handler=_echo_handler,
    )
    broker.register_tool(
        ToolDefinition(
            tool_id="sandbox.exec",
            name="Sandbox Exec",
            category=ToolCategory.CODE_EXECUTION,
            input_schema=TypedContractSchema(schema_name="exec_in", strict=False),
            requires_write=True,
        ),
        handler=_exec_handler,
    )
    return broker


def _base_request(**overrides: Any) -> SpecialistToolRequest:
    data: dict[str, Any] = {
        "agent_id": "agent-coder-1",
        "task_id": "task-lm13-1",
        "project_id": "proj-envior",
        "workspace_path": "/workspaces/proj-envior",
        "specialist_profile_id": "coding_implementation",
        "model_id": "qwen2.5-coder:14b",
        "tool_id": "workspace.read",
        "arguments": {"path": "/workspaces/proj-envior/app.py"},
        "agent_allowed_tools": ["workspace.read", "sandbox.exec"],
        "permission_scope": ToolPermissionScope(
            allowed_tools=["workspace.read", "sandbox.exec"],
            allow_write=True,
        ),
        "isolation_profile": IsolationProfile.SANDBOXED_CONTAINER,
    }
    data.update(overrides)
    return SpecialistToolRequest(**data)


def test_specialist_model_cannot_bypass_agent_allowlist() -> None:
    gateway = SpecialistToolSecurityGateway(broker=_make_broker_with_tools())
    req = _base_request(
        tool_id="sandbox.exec",
        arguments={"cmd": "pytest"},
        agent_allowed_tools=["workspace.read"],
        model_suggested_tools=["sandbox.exec"],
    )
    resp = gateway.evaluate_and_execute(req)
    assert resp.allowed is False
    assert resp.decision == SpecialistToolDecision.DENIED
    assert "cannot bypass agent" in resp.reason
    assert resp.broker_result is None
    assert len(gateway.list_audit_records(decision=SpecialistToolDecision.DENIED)) == 1


def test_workspace_scope_rejects_path_traversal_and_outside_paths() -> None:
    gateway = SpecialistToolSecurityGateway(broker=_make_broker_with_tools())

    traversal_resp = gateway.evaluate_and_execute(
        _base_request(arguments={"path": "/workspaces/proj-envior/../../etc/passwd"})
    )
    assert traversal_resp.allowed is False
    assert traversal_resp.decision == SpecialistToolDecision.DENIED
    assert "Path traversal" in traversal_resp.reason

    outside_resp = gateway.evaluate_and_execute(
        _base_request(arguments={"path": "/etc/shadow"})
    )
    assert outside_resp.allowed is False
    assert outside_resp.decision == SpecialistToolDecision.DENIED
    assert "outside permitted workspace" in outside_resp.reason


def test_untrusted_code_execution_requires_sandbox_isolation() -> None:
    gateway = SpecialistToolSecurityGateway(broker=_make_broker_with_tools())

    unisolated = gateway.evaluate_and_execute(
        _base_request(
            tool_id="sandbox.exec",
            arguments={"cmd": "pytest -q"},
            isolation_profile=IsolationProfile.HOST_UNRESTRICTED,
        )
    )
    assert unisolated.allowed is False
    assert unisolated.decision == SpecialistToolDecision.ISOLATION_VIOLATION

    sandboxed = gateway.evaluate_and_execute(
        _base_request(
            tool_id="sandbox.exec",
            arguments={"cmd": "pytest -q"},
            isolation_profile=IsolationProfile.SANDBOXED_CONTAINER,
        )
    )
    assert sandboxed.allowed is True
    assert sandboxed.decision == SpecialistToolDecision.ALLOWED
    assert sandboxed.broker_result is not None
    assert sandboxed.broker_result.status == ToolExecutionStatus.SUCCEEDED


def test_sensitive_action_requires_approval_then_executes_or_denies() -> None:
    gateway = SpecialistToolSecurityGateway(broker=_make_broker_with_tools())

    # Destructive command triggers approval gate
    pending_resp = gateway.evaluate_and_execute(
        _base_request(
            tool_id="sandbox.exec",
            arguments={"cmd": "rm -rf build/"},
        )
    )
    assert pending_resp.allowed is False
    assert pending_resp.decision == SpecialistToolDecision.APPROVAL_REQUIRED
    assert pending_resp.approval_request is not None
    assert pending_resp.approval_request.category == SensitiveActionCategory.DESTRUCTIVE
    assert pending_resp.approval_request.status == ApprovalDecisionStatus.PENDING

    approval_id = pending_resp.approval_request.approval_id
    approved = gateway.approve_request(approval_id, decided_by="lead-engineer", note="verified safe")
    assert approved is not None
    assert approved.status == ApprovalDecisionStatus.APPROVED

    # Re-executing with approved approval_id succeeds
    exec_resp = gateway.evaluate_and_execute(
        _base_request(
            tool_id="sandbox.exec",
            arguments={"cmd": "rm -rf build/"},
            approval_id=approval_id,
        )
    )
    assert exec_resp.allowed is True
    assert exec_resp.decision == SpecialistToolDecision.ALLOWED
    assert exec_resp.audit_record.approval_id == approval_id

    # Rejected approval blocks execution
    prod_resp = gateway.evaluate_and_execute(
        _base_request(
            tool_id="sandbox.exec",
            arguments={"cmd": "deploy_prod --all"},
        )
    )
    assert prod_resp.approval_request is not None
    prod_appr_id = prod_resp.approval_request.approval_id
    gateway.reject_request(prod_appr_id, decided_by="release-manager", note="freeze window")

    denied_resp = gateway.evaluate_and_execute(
        _base_request(
            tool_id="sandbox.exec",
            arguments={"cmd": "deploy_prod --all"},
            approval_id=prod_appr_id,
        )
    )
    assert denied_resp.allowed is False
    assert denied_resp.decision == SpecialistToolDecision.DENIED


def test_secrets_are_redacted_from_outputs_and_audit() -> None:
    sample = {
        "auth": "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig",
        "openai": "sk-proj1234567890abcdef123456",
        "gh": "ghp_1234567890abcdefghijklmnop",
        "aws": "AKIAIOSFODNN7EXAMPLE",
        "config": "password=supersecretvalue api_key=abc123xyz",
    }
    redacted, report = redact_secrets(sample)
    assert report.redacted_count >= 6
    assert REDACTED_PLACEHOLDER in redacted["auth"]
    assert "sk-proj" not in redacted["openai"]
    assert "ghp_" not in redacted["gh"]
    assert "AKIAIOSFODNN7EXAMPLE" not in redacted["aws"]
    assert "supersecretvalue" not in redacted["config"]

    gateway = SpecialistToolSecurityGateway(broker=_make_broker_with_tools())
    resp = gateway.evaluate_and_execute(_base_request())
    assert resp.allowed is True
    assert resp.redacted_output["token"] == REDACTED_PLACEHOLDER
    assert resp.redaction_report.redacted_count >= 1
    assert resp.audit_record.redaction_report.redacted_count >= 1


def test_resource_quotas_enforced_for_calls_and_spend() -> None:
    gateway = SpecialistToolSecurityGateway(
        broker=_make_broker_with_tools(),
        quota=SpecialistToolQuota(
            max_calls_per_task=2,
            max_calls_per_agent=5,
            max_spend_usd=5.0,
            spend_approval_threshold_usd=10.0,
        ),
    )
    assert gateway.evaluate_and_execute(_base_request(estimated_spend_usd=1.0)).allowed is True
    assert gateway.evaluate_and_execute(_base_request(estimated_spend_usd=1.0)).allowed is True

    over_calls = gateway.evaluate_and_execute(_base_request(estimated_spend_usd=1.0))
    assert over_calls.allowed is False
    assert over_calls.decision == SpecialistToolDecision.QUOTA_EXCEEDED

    over_spend = gateway.evaluate_and_execute(
        _base_request(task_id="task-lm13-spend", estimated_spend_usd=6.0)
    )
    assert over_spend.allowed is False
    assert over_spend.decision == SpecialistToolDecision.QUOTA_EXCEEDED


def test_control_plane_live_routes_end_to_end() -> None:
    from app.specialist_tool_security_routes import reset_specialist_tool_gateway

    from app.main import app

    reset_specialist_tool_gateway()
    client = TestClient(app)

    # 1. Preview redaction endpoint
    redact_res = client.post(
        "/api/v1/specialist-tools/redact",
        json={"payload": {"secret": "Bearer my-live-token-xyz"}},
    )
    assert redact_res.status_code == 200
    assert redact_res.json()["redacted"]["secret"] == REDACTED_PLACEHOLDER

    # 2. Sensitive action triggers approval via live route
    exec_res = client.post(
        "/api/v1/specialist-tools/execute",
        json={
            "agent_id": "agent-1",
            "task_id": "task-api-1",
            "project_id": "proj-1",
            "workspace_path": "/workspaces/proj-1",
            "specialist_profile_id": "coding_implementation",
            "model_id": "qwen2.5-coder:14b",
            "tool_id": "file.read",
            "arguments": {"path": "/workspaces/proj-1/README.md"},
            "agent_allowed_tools": ["file.read"],
            "sensitive_category": "production_change",
        },
    )
    assert exec_res.status_code == 200
    body = exec_res.json()
    assert body["decision"] == "approval_required"
    approval_id = body["approval_request"]["approval_id"]

    # 3. List approvals & approve
    list_res = client.get("/api/v1/specialist-tools/approvals", params={"status": "pending"})
    assert list_res.status_code == 200
    assert any(a["approval_id"] == approval_id for a in list_res.json())

    appr_res = client.post(
        f"/api/v1/specialist-tools/approvals/{approval_id}/approve",
        json={"decided_by": "ops-lead", "note": "approved"},
    )
    assert appr_res.status_code == 200
    assert appr_res.json()["status"] == "approved"

    # 4. Audit & quota endpoints return live records
    audit_res = client.get("/api/v1/specialist-tools/audit", params={"task_id": "task-api-1"})
    assert audit_res.status_code == 200
    assert len(audit_res.json()) >= 1

    quota_res = client.get("/api/v1/specialist-tools/quotas", params={"task_id": "task-api-1"})
    assert quota_res.status_code == 200
    assert "quota" in quota_res.json()
