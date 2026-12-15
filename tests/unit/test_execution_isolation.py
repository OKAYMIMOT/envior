"""Security & unit tests for PR IA-14 — Execution Isolation and Permission Enforcement."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.execution_isolation import (
    L3_VERIFIED_CAPABILITIES,
    ApprovalDecision,
    ApprovalStatus,
    AuditEventType,
    Capability,
    EgressPolicy,
    ResourceQuotaPolicy,
    SensitiveActionType,
    default_agent_execution_policy,
)
from packages.common_models.permission_boundaries import PermissionBoundaryError
from workers.security.execution_isolation import (
    ApprovalRequiredError,
    CancellationToken,
    ExecutionCancelledError,
    ExecutionIsolationEnforcer,
    ExecutionIsolationError,
    NetworkEgressError,
    SecretRedactor,
    WorkspaceBoundaryError,
    sanitize_model_context,
)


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


def test_least_privilege_permissions_enforced() -> None:
    enforcer = ExecutionIsolationEnforcer()
    policy = default_agent_execution_policy("agent-coder-1")

    assert enforcer.check_permission(policy, Capability.READ_REPO) is True
    assert enforcer.check_permission(policy, Capability.EXECUTE_SANDBOX) is True

    # Agents must NOT have host shell, secret management, or platform admin
    for forbidden in (
        Capability.EXECUTE_HOST_SHELL,
        Capability.MANAGE_SECRETS,
        Capability.ADMINISTER_PLATFORM,
        Capability.DEPLOY_ENV,
    ):
        with pytest.raises(PermissionBoundaryError):
            enforcer.check_permission(policy, forbidden)


def test_workspace_boundary_blocks_traversal_and_outside_paths(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    inside_file = ws / "app.py"
    inside_file.write_text("print('ok')\n", encoding="utf-8")

    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("top-secret", encoding="utf-8")

    enforcer = ExecutionIsolationEnforcer()
    policy = default_agent_execution_policy("agent-ws-1", allowed_roots=(str(ws),))

    resolved = enforcer.validate_workspace_path(policy, inside_file)
    assert resolved == inside_file.resolve()

    # Path traversal attempt
    with pytest.raises(WorkspaceBoundaryError):
        enforcer.validate_workspace_path(policy, ws / ".." / "secret.txt")

    # Direct outside path
    with pytest.raises(WorkspaceBoundaryError):
        enforcer.validate_workspace_path(policy, outside_file)


def test_network_egress_restrictions() -> None:
    enforcer = ExecutionIsolationEnforcer()
    base = default_agent_execution_policy("agent-net-1")
    policy = base.model_copy(
        update={
            "egress_policy": EgressPolicy(
                default_deny=True,
                allowed_hosts=("api.github.com",),
                allowed_ports=(443,),
                allow_loopback=False,
                block_private_networks=True,
                block_cloud_metadata=True,
            )
        }
    )

    # Allowed host on 443
    ok = enforcer.evaluate_egress(policy, "api.github.com", 443)
    assert ok.allowed is True

    # Disallowed port
    bad_port = enforcer.evaluate_egress(policy, "api.github.com", 80)
    assert bad_port.allowed is False

    # Cloud metadata blocked
    with pytest.raises(NetworkEgressError):
        enforcer.evaluate_egress(policy, "169.254.169.254", 80, raise_on_deny=True)

    # Private IP blocked
    priv = enforcer.evaluate_egress(policy, "10.0.0.5", 443)
    assert priv.allowed is False

    # Unlisted host blocked by default-deny
    denied = enforcer.evaluate_egress(policy, "evil.example.com", 443)
    assert denied.allowed is False


def test_credential_isolation_strips_secrets() -> None:
    enforcer = ExecutionIsolationEnforcer()
    policy = default_agent_execution_policy("agent-cred-1")

    env = enforcer.build_isolated_env(
        policy,
        extra_env={
            "OPENAI_API_KEY": "sk-proj-1234567890123456789012345",
            "AWS_SECRET_ACCESS_KEY": "supersecretvalue",
            "GITHUB_TOKEN": "ghp_1234567890123456789012345",
            "SAFE_MODE": "enabled",
        },
    )
    assert "OPENAI_API_KEY" not in env
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert "GITHUB_TOKEN" not in env
    assert env["SAFE_MODE"] == "enabled"
    assert env["ENVIOR_ISOLATED_AGENT"] == "agent-cred-1"


def test_secret_redaction_in_text_context_and_audit() -> None:
    redactor = SecretRedactor()
    raw = (
        "Using key AKIAIOSFODNN7EXAMPLE and token ghp_abcdefghijklmnopqrstuvwxyz123456 "
        "and Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdef1234567890 "
        "with password=mySuperSecretPassword1"
    )
    cleaned, count = redactor.redact_text(raw)
    assert count >= 4
    assert "AKIAIOSFODNN7EXAMPLE" not in cleaned
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in cleaned
    assert "mySuperSecretPassword1" not in cleaned
    assert "[REDACTED]" in cleaned

    # Nested model context redaction
    ctx = {"prompt": "sk-abcdefghijklmnopqrstuvwxyz123456", "nested": [{"api_key": "secret123456"}]}
    clean_ctx, n = sanitize_model_context(ctx, redactor=redactor)
    assert n >= 2
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in str(clean_ctx)

    # Audit trail must also redact secrets
    enforcer = ExecutionIsolationEnforcer(redactor=redactor)
    entry = enforcer.audit_trail.record(
        agent_id="agent-sec-1",
        event_type=AuditEventType.PERMISSION_CHECK,
        allowed=False,
        reason="leaked token ghp_abcdefghijklmnopqrstuvwxyz123456",
    )
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in entry.reason
    assert "[REDACTED]" in entry.reason


def test_sensitive_action_approvals_and_spending_limits() -> None:
    enforcer = ExecutionIsolationEnforcer()
    policy = default_agent_execution_policy("agent-ops-1", max_spend_usd=5.0)

    # Destructive op blocked without approval
    with pytest.raises(ApprovalRequiredError):
        enforcer.require_approval(policy, SensitiveActionType.DESTRUCTIVE_OP, resource="db:prod")

    # Request and approve
    req = enforcer.request_approval(
        agent_id="agent-ops-1",
        action_type=SensitiveActionType.DESTRUCTIVE_OP,
        resource="db:prod",
        justification="cleanup old table",
    )
    assert req.status == ApprovalStatus.PENDING

    # Still blocked while pending
    with pytest.raises(ApprovalRequiredError):
        enforcer.require_approval(
            policy,
            SensitiveActionType.DESTRUCTIVE_OP,
            approval_id=req.approval_id,
            resource="db:prod",
        )

    # Approve and verify allowed
    enforcer.decide_approval(
        req.approval_id,
        ApprovalDecision(approver_id="human-admin", approved=True, reason="verified backup"),
    )
    assert (
        enforcer.require_approval(
            policy,
            SensitiveActionType.DESTRUCTIVE_OP,
            approval_id=req.approval_id,
            resource="db:prod",
        )
        is True
    )

    # Spending within limit does not require approval; above limit does
    assert (
        enforcer.require_approval(
            policy,
            SensitiveActionType.SPENDING_LIMIT_EXCEEDED,
            spend_usd=2.5,
        )
        is True
    )
    with pytest.raises(ApprovalRequiredError):
        enforcer.require_approval(
            policy,
            SensitiveActionType.SPENDING_LIMIT_EXCEEDED,
            spend_usd=25.0,
        )


def test_isolated_execution_redacts_output_and_blocks_shell_bypass(tmp_path: Path) -> None:
    enforcer = ExecutionIsolationEnforcer()
    policy = default_agent_execution_policy("agent-exec-1", allowed_roots=(str(tmp_path),))

    # Shell bypass must be rejected
    with pytest.raises(ExecutionIsolationError):
        enforcer.execute_isolated(policy, ["bash", "-c", "echo hi"], tmp_path)

    # Safe python execution with secret in stdout gets redacted
    res = enforcer.execute_isolated(
        policy,
        [sys.executable, "-c", "print('hello AKIAIOSFODNN7EXAMPLE world')"],
        tmp_path,
    )
    assert res.exit_code == 0
    assert res.timed_out is False
    assert res.cancelled is False
    assert "AKIAIOSFODNN7EXAMPLE" not in res.stdout
    assert "[REDACTED]" in res.stdout
    assert res.redactions_applied >= 1


def test_execution_timeout_and_cancellation_enforcement(tmp_path: Path) -> None:
    enforcer = ExecutionIsolationEnforcer()
    base = default_agent_execution_policy("agent-limit-1", allowed_roots=(str(tmp_path),))
    policy = base.model_copy(
        update={"resource_quota": ResourceQuotaPolicy(timeout_seconds=1, max_output_bytes=1024)}
    )

    # Timeout enforcement
    timed_res = enforcer.execute_isolated(
        policy,
        [sys.executable, "-c", "import time; time.sleep(5)"],
        tmp_path,
        timeout_seconds=1,
    )
    assert timed_res.timed_out is True

    # Pre-cancelled token raises immediately
    pre_token = CancellationToken()
    pre_token.cancel("operator_abort")
    with pytest.raises(ExecutionCancelledError):
        enforcer.execute_isolated(
            policy,
            [sys.executable, "-c", "print('never')"],
            tmp_path,
            cancellation_token=pre_token,
        )

    # In-flight cancellation
    live_token = CancellationToken()

    def _cancel_soon() -> None:
        time.sleep(0.15)
        live_token.cancel("mid_run_stop")

    t = threading.Thread(target=_cancel_soon)
    t.start()
    cancel_res = enforcer.execute_isolated(
        policy,
        [sys.executable, "-c", "import time; time.sleep(5)"],
        tmp_path,
        timeout_seconds=5,
        cancellation_token=live_token,
    )
    t.join()
    assert cancel_res.cancelled is True


def test_control_plane_routes_integration(tmp_path: Path) -> None:
    import sys as _sys

    cp_dir = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
    if cp_dir not in _sys.path:
        _sys.path.insert(0, cp_dir)
    from app.execution_isolation_routes import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    # Capabilities endpoint
    caps = client.get("/api/v1/execution-isolation/capabilities")
    assert caps.status_code == 200
    assert "instructor-container-blueprint" in caps.json()

    # Permission check
    r_ok = client.post(
        "/api/v1/execution-isolation/permission/check",
        json={"agent_id": "agent-api-1", "capability": "sandbox:execute"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["allowed"] is True

    r_deny = client.post(
        "/api/v1/execution-isolation/permission/check",
        json={"agent_id": "agent-api-1", "capability": "host:shell"},
    )
    assert r_deny.status_code == 200
    assert r_deny.json()["allowed"] is False

    # Redact endpoint
    r_red = client.post(
        "/api/v1/execution-isolation/redact",
        json={"payload": {"token": "ghp_abcdefghijklmnopqrstuvwxyz123456"}},
    )
    assert r_red.status_code == 200
    assert r_red.json()["redactions_applied"] >= 1
    assert "ghp_" not in str(r_red.json()["redacted"])

    # Approval workflow
    r_apr = client.post(
        "/api/v1/execution-isolation/approvals/request",
        json={
            "agent_id": "agent-api-1",
            "action_type": "publishing",
            "resource": "pypi:envior",
            "justification": "release v1",
        },
    )
    assert r_apr.status_code == 200
    apr_id = r_apr.json()["approval_id"]

    r_dec = client.post(
        f"/api/v1/execution-isolation/approvals/{apr_id}/decide",
        json={"approver_id": "lead-eng", "approved": True, "reason": "lgtm"},
    )
    assert r_dec.status_code == 200
    assert r_dec.json()["status"] == "approved"

    # Audit trail
    r_aud = client.get("/api/v1/execution-isolation/audit", params={"agent_id": "agent-api-1"})
    assert r_aud.status_code == 200
    assert len(r_aud.json()) >= 3
