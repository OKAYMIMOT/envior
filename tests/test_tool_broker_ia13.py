"""Unit and API tests for PR IA-13 — Centralized Tool Broker."""

from __future__ import annotations

import importlib.util
import threading
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.agent_orchestration.tool_broker import (
    L3_VERIFIED_CAPABILITIES,
    CentralizedToolBroker,
)
from packages.common_models.agent_contracts import (
    FieldType,
    ToolPermissionScope,
    TypedContractSchema,
    TypedFieldSpec,
)
from packages.common_models.permission_boundaries import Capability
from packages.common_models.tool_broker import (
    ExecutionIdentity,
    ToolCategory,
    ToolDefinition,
    ToolExecutionStatus,
    ToolFailureCode,
    ToolInvocationRequest,
    ToolStatus,
)


def _load_tool_broker_routes():
    routes_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "tool_broker_routes.py"
    )
    spec = importlib.util.spec_from_file_location("tool_broker_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_identity(
    *,
    agent_id: str = "agent-backend-1",
    task_id: str = "task-100",
    allowed_tools: list[str] | None = None,
    denied_tools: list[str] | None = None,
    allowed_capabilities: list[Capability] | None = None,
    allow_write: bool = False,
    allow_network: bool = False,
    allowed_path_prefixes: list[str] | None = None,
) -> ExecutionIdentity:
    return ExecutionIdentity(
        agent_id=agent_id,
        task_id=task_id,
        run_id="run-001",
        role="backend_engineer",
        permission_scope=ToolPermissionScope(
            allowed_tools=allowed_tools or [],
            denied_tools=denied_tools or [],
            allowed_capabilities=allowed_capabilities or [],
            allow_write=allow_write,
            allow_network=allow_network,
            allowed_path_prefixes=allowed_path_prefixes or [],
        ),
    )


def test_l3_verified_capabilities_catalog() -> None:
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


def test_builtin_tool_integrations_registered_and_invokable(tmp_path: Path) -> None:
    broker = CentralizedToolBroker()
    tool_ids = {t.tool_id for t in broker.list_tools()}
    assert {
        "git.status",
        "file.read",
        "browser.fetch",
        "code.execute",
        "testing.pytest",
        "mcp.call",
    }.issubset(tool_ids)

    sample_file = tmp_path / "hello.txt"
    sample_file.write_text("hello envior", encoding="utf-8")

    identity = _make_identity(
        allowed_capabilities=[
            Capability.READ_REPO,
            Capability.CALL_EXTERNAL_API,
            Capability.EXECUTE_SANDBOX,
        ],
        allow_network=True,
    )

    res_file = broker.invoke(
        ToolInvocationRequest(
            tool_id="file.read",
            arguments={"path": str(sample_file)},
            identity=identity,
        )
    )
    assert res_file.status == ToolExecutionStatus.SUCCEEDED
    assert res_file.output["content"] == "hello envior"
    assert res_file.task_id == "task-100"
    assert res_file.agent_id == "agent-backend-1"

    res_code = broker.invoke(
        ToolInvocationRequest(
            tool_id="code.execute",
            arguments={"language": "python", "code": "print(1)"},
            identity=identity,
        )
    )
    assert res_code.status == ToolExecutionStatus.SUCCEEDED
    assert res_code.output["sandbox"] == "isolated"

    res_pytest = broker.invoke(
        ToolInvocationRequest(
            tool_id="testing.pytest",
            arguments={"target": "tests/test_tool_broker_ia13.py"},
            identity=identity,
        )
    )
    assert res_pytest.status == ToolExecutionStatus.SUCCEEDED

    res_browser = broker.invoke(
        ToolInvocationRequest(
            tool_id="browser.fetch",
            arguments={"url": "https://enviorlab.app", "mode": "read_only"},
            identity=identity,
        )
    )
    assert res_browser.status == ToolExecutionStatus.SUCCEEDED

    res_mcp = broker.invoke(
        ToolInvocationRequest(
            tool_id="mcp.call",
            arguments={"server": "stitch", "tool_name": "stitch_find", "payload": {}},
            identity=identity,
        )
    )
    assert res_mcp.status == ToolExecutionStatus.SUCCEEDED


def test_invalid_tool_arguments_are_rejected() -> None:
    broker = CentralizedToolBroker()
    identity = _make_identity(allowed_capabilities=[Capability.EXECUTE_SANDBOX])

    # Missing required field `code` and invalid enum value for `language`
    result = broker.invoke(
        ToolInvocationRequest(
            tool_id="code.execute",
            arguments={"language": "ruby"},
            identity=identity,
        )
    )
    assert result.status == ToolExecutionStatus.VALIDATION_ERROR
    assert result.failure is not None
    assert result.failure.code == ToolFailureCode.INVALID_ARGUMENTS
    assert len(result.failure.details["errors"]) >= 1


def test_unauthorized_tool_calls_fail() -> None:
    broker = CentralizedToolBroker()

    # 1. Explicitly denied tool
    denied_identity = _make_identity(
        denied_tools=["testing.pytest"],
        allowed_capabilities=[Capability.EXECUTE_SANDBOX],
    )
    res_denied = broker.invoke(
        ToolInvocationRequest(
            tool_id="testing.pytest",
            arguments={"target": "tests/"},
            identity=denied_identity,
        )
    )
    assert res_denied.status == ToolExecutionStatus.DENIED
    assert res_denied.failure is not None
    assert res_denied.failure.code == ToolFailureCode.PERMISSION_DENIED

    # 2. Network required but allow_network=False
    no_net_identity = _make_identity(
        allowed_capabilities=[Capability.CALL_EXTERNAL_API],
        allow_network=False,
    )
    res_net = broker.invoke(
        ToolInvocationRequest(
            tool_id="browser.fetch",
            arguments={"url": "https://example.com"},
            identity=no_net_identity,
        )
    )
    assert res_net.status == ToolExecutionStatus.DENIED
    assert res_net.failure is not None
    assert res_net.failure.code == ToolFailureCode.PERMISSION_DENIED

    # 3. Protected path access denied
    path_identity = _make_identity(allowed_capabilities=[Capability.READ_REPO])
    res_protected = broker.invoke(
        ToolInvocationRequest(
            tool_id="file.read",
            arguments={"path": ".env"},
            identity=path_identity,
        )
    )
    assert res_protected.status == ToolExecutionStatus.DENIED
    assert res_protected.failure is not None
    assert res_protected.failure.code == ToolFailureCode.PERMISSION_DENIED


def test_timeout_handling_and_structured_failure() -> None:
    broker = CentralizedToolBroker(register_builtins=False)

    def slow_handler(args, identity, cancel_event):
        time.sleep(0.5)
        return {"done": True}

    broker.register_tool(
        ToolDefinition(
            tool_id="custom.slow",
            name="Slow Tool",
            category=ToolCategory.CUSTOM,
            input_schema=TypedContractSchema(schema_name="custom.slow.in", fields=[]),
            default_timeout_seconds=0.05,
        ),
        handler=slow_handler,
    )

    result = broker.invoke(
        ToolInvocationRequest(
            tool_id="custom.slow",
            arguments={},
            identity=_make_identity(task_id="task-timeout"),
            timeout_seconds=0.05,
        )
    )
    assert result.status == ToolExecutionStatus.TIMED_OUT
    assert result.failure is not None
    assert result.failure.code == ToolFailureCode.TIMEOUT
    assert result.failure.retryable is True


def test_cancellation_of_active_invocation() -> None:
    broker = CentralizedToolBroker(register_builtins=False)
    started = threading.Event()

    def cancellable_handler(args, identity, cancel_event):
        started.set()
        cancel_event.wait(timeout=2.0)
        return {"cancelled": cancel_event.is_set()}

    broker.register_tool(
        ToolDefinition(
            tool_id="custom.wait",
            name="Cancellable Wait Tool",
            category=ToolCategory.CUSTOM,
            input_schema=TypedContractSchema(schema_name="custom.wait.in", fields=[]),
            default_timeout_seconds=5.0,
        ),
        handler=cancellable_handler,
    )

    req = ToolInvocationRequest(
        invocation_id="inv-cancel-1",
        tool_id="custom.wait",
        arguments={},
        identity=_make_identity(task_id="task-cancel"),
    )

    holder: dict[str, object] = {}

    def _run():
        holder["result"] = broker.invoke(req)

    t = threading.Thread(target=_run)
    t.start()
    assert started.wait(timeout=2.0)
    assert broker.cancel_invocation("inv-cancel-1", reason="user aborted") is True
    t.join(timeout=3.0)

    result = holder["result"]
    assert result.status == ToolExecutionStatus.CANCELLED
    assert result.failure is not None
    assert result.failure.code == ToolFailureCode.CANCELLED


def test_availability_checks_and_audit_traceability() -> None:
    broker = CentralizedToolBroker(register_builtins=False)
    broker.register_tool(
        ToolDefinition(
            tool_id="custom.echo",
            name="Echo",
            input_schema=TypedContractSchema(
                schema_name="custom.echo.in",
                fields=[TypedFieldSpec(name="msg", field_type=FieldType.STRING, required=True)],
            ),
        ),
        handler=lambda args, identity, cancel_event: {"echo": args["msg"]},
    )

    avail = broker.check_availability("custom.echo")
    assert avail.available is True

    broker.set_tool_status("custom.echo", ToolStatus.UNAVAILABLE)
    avail_down = broker.check_availability("custom.echo")
    assert avail_down.available is False

    res_unavail = broker.invoke(
        ToolInvocationRequest(
            tool_id="custom.echo",
            arguments={"msg": "hi", "api_key": "secret-123"},
            identity=_make_identity(task_id="task-audit-1"),
        )
    )
    assert res_unavail.status == ToolExecutionStatus.FAILED
    assert res_unavail.failure is not None
    assert res_unavail.failure.code == ToolFailureCode.TOOL_UNAVAILABLE

    audit = broker.list_audit_records(task_id="task-audit-1")
    assert len(audit) == 1
    assert audit[0].tool_id == "custom.echo"
    assert audit[0].failure_code == ToolFailureCode.TOOL_UNAVAILABLE
    assert audit[0].arguments_summary["api_key"] == "***REDACTED***"


def test_control_plane_tool_broker_api_routes() -> None:
    routes = _load_tool_broker_routes()
    routes.reset_tool_broker()

    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)

    l3_resp = client.get("/api/v1/tool-broker/capabilities/l3")
    assert l3_resp.status_code == 200
    assert "instructor-data-models" in l3_resp.json()

    tools_resp = client.get("/api/v1/tool-broker/tools")
    assert tools_resp.status_code == 200
    assert len(tools_resp.json()) >= 6

    avail_resp = client.get("/api/v1/tool-broker/tools/code.execute/availability")
    assert avail_resp.status_code == 200
    assert avail_resp.json()["available"] is True

    invoke_resp = client.post(
        "/api/v1/tool-broker/invoke",
        json={
            "tool_id": "code.execute",
            "arguments": {"language": "python", "code": "print('ok')"},
            "identity": {
                "agent_id": "agent-api-1",
                "task_id": "task-api-1",
                "permission_scope": {
                    "allowed_capabilities": ["sandbox:execute"],
                },
            },
        },
    )
    assert invoke_resp.status_code == 200
    body = invoke_resp.json()
    assert body["status"] == "succeeded"
    assert body["task_id"] == "task-api-1"

    inv_id = body["invocation_id"]
    get_resp = client.get(f"/api/v1/tool-broker/invocations/{inv_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["invocation_id"] == inv_id

    audit_resp = client.get("/api/v1/tool-broker/audit", params={"task_id": "task-api-1"})
    assert audit_resp.status_code == 200
    assert len(audit_resp.json()) == 1
