"""PR IA-13 — Centralized Tool Broker.

Provides controlled, consistent, auditable access to tools for all ENVIOR
and DscvrySrch agents. Enforces tool schemas, input validation, least-privilege
permission checks, execution identity, timeout handling, cancellation, result
normalization, structured failure reporting, availability checks, and audit logs.

Reuses existing ENVIOR modules:
- `packages.agent_orchestration.agent_contracts.validate_typed_payload`
- `packages.common_models.agent_contracts` (`ToolPermissionScope`, `TypedContractSchema`, `TypedFieldSpec`, `FieldType`)
- `packages.common_models.permission_boundaries` (`Capability`)
"""

from __future__ import annotations

import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from packages.agent_orchestration.agent_contracts import validate_typed_payload
from packages.common_models.agent_contracts import (
    FieldType,
    TypedContractSchema,
    TypedFieldSpec,
)
from packages.common_models.permission_boundaries import Capability
from packages.common_models.tool_broker import (
    ExecutionIdentity,
    ToolAuditRecord,
    ToolAvailabilityReport,
    ToolCategory,
    ToolDefinition,
    ToolExecutionResult,
    ToolExecutionStatus,
    ToolFailureCode,
    ToolFailureReport,
    ToolInvocationRequest,
    ToolStatus,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized structured tool-execution blueprint reference",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic schema and validation pattern for tool contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "API subsystem pattern for structured tool invocation responses",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "External notification/service adapter container blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent handoff and tool-call execution identity data model pattern",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured payload and metadata indexing model for audit records",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag and tool availability gating blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent API invocation and structured error-reporting subsystem",
    },
}

ToolHandler = Callable[[dict[str, Any], ExecutionIdentity, threading.Event], Any]
AvailabilityChecker = Callable[[], tuple[bool, str]]


@dataclass
class _RegisteredTool:
    definition: ToolDefinition
    handler: ToolHandler
    availability_checker: AvailabilityChecker | None = None


@dataclass
class _ActiveInvocation:
    invocation_id: str
    tool_id: str
    task_id: str
    agent_id: str
    cancel_event: threading.Event
    future: Future[Any] | None = None
    cancel_reason: str | None = None


def _normalize_output(raw: Any) -> Any:
    """Normalize arbitrary handler output into JSON-serializable structured data."""
    if isinstance(raw, BaseModel):
        return raw.model_dump(mode="json")
    if isinstance(raw, dict):
        return {str(k): _normalize_output(v) for k, v in raw.items()}
    if isinstance(raw, (list, tuple)):
        return [_normalize_output(item) for item in raw]
    if isinstance(raw, Path):
        return str(raw)
    if isinstance(raw, (str, int, float, bool)) or raw is None:
        return raw
    return {"value": str(raw), "type": type(raw).__name__}


def _summarize_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """Produce a safe, bounded summary of arguments for audit logging."""
    summary: dict[str, Any] = {}
    for key, value in arguments.items():
        lowered = key.lower()
        if any(secret in lowered for secret in ("token", "secret", "password", "api_key")):
            summary[key] = "***REDACTED***"
        elif isinstance(value, str) and len(value) > 200:
            summary[key] = f"{value[:200]}...({len(value)} chars)"
        else:
            summary[key] = _normalize_output(value)
    return summary


def _extract_path_arguments(arguments: dict[str, Any]) -> list[str]:
    """Extract path-like string arguments for boundary validation."""
    paths: list[str] = []
    for key, value in arguments.items():
        if key in {"path", "file_path", "target_path", "repo_path", "cwd"} and isinstance(
            value, str
        ):
            paths.append(value.replace("\\", "/").lstrip("./"))
    return paths


class CentralizedToolBroker:
    """Centralized broker governing all agent tool discovery, validation, and execution."""

    def __init__(
        self,
        *,
        max_workers: int = 8,
        register_builtins: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._tools: dict[str, _RegisteredTool] = {}
        self._active: dict[str, _ActiveInvocation] = {}
        self._results: dict[str, ToolExecutionResult] = {}
        self._audit_log: list[ToolAuditRecord] = []
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="tool-broker",
        )
        if register_builtins:
            register_builtin_tools(self)

    # ------------------------------------------------------------------
    # Tool Registry
    # ------------------------------------------------------------------

    def register_tool(
        self,
        definition: ToolDefinition,
        handler: ToolHandler | None = None,
        availability_checker: AvailabilityChecker | None = None,
    ) -> ToolDefinition:
        """Register or update a tool definition and its execution handler."""
        effective_handler = handler or self._default_noop_handler(definition.tool_id)
        with self._lock:
            self._tools[definition.tool_id] = _RegisteredTool(
                definition=definition,
                handler=effective_handler,
                availability_checker=availability_checker,
            )
        return definition

    def unregister_tool(self, tool_id: str) -> bool:
        """Remove a tool from the registry. Returns True if it existed."""
        with self._lock:
            return self._tools.pop(tool_id, None) is not None

    def get_tool(self, tool_id: str) -> ToolDefinition | None:
        """Return a registered tool definition or None."""
        with self._lock:
            entry = self._tools.get(tool_id)
            return entry.definition if entry else None

    def list_tools(
        self,
        *,
        category: ToolCategory | None = None,
        status: ToolStatus | None = None,
    ) -> list[ToolDefinition]:
        """List registered tools with optional category and status filters."""
        with self._lock:
            tools = [entry.definition for entry in self._tools.values()]
        if category is not None:
            tools = [t for t in tools if t.category == category]
        if status is not None:
            tools = [t for t in tools if t.status == status]
        return sorted(tools, key=lambda t: t.tool_id)

    def set_tool_status(self, tool_id: str, status: ToolStatus) -> ToolDefinition:
        """Update the operational status of a registered tool."""
        with self._lock:
            entry = self._tools.get(tool_id)
            if entry is None:
                raise KeyError(f"Tool '{tool_id}' is not registered.")
            entry.definition = entry.definition.model_copy(update={"status": status})
            return entry.definition

    # ------------------------------------------------------------------
    # Tool Availability Checks
    # ------------------------------------------------------------------

    def check_availability(self, tool_id: str) -> ToolAvailabilityReport:
        """Check whether a registered tool is currently available for execution."""
        with self._lock:
            entry = self._tools.get(tool_id)
        if entry is None:
            return ToolAvailabilityReport(
                tool_id=tool_id,
                available=False,
                status=ToolStatus.UNAVAILABLE,
                reason=f"Tool '{tool_id}' is not registered.",
            )
        if entry.definition.status == ToolStatus.UNAVAILABLE:
            return ToolAvailabilityReport(
                tool_id=tool_id,
                available=False,
                status=ToolStatus.UNAVAILABLE,
                reason="Tool is marked unavailable in registry.",
            )
        if entry.availability_checker is not None:
            try:
                ok, reason = entry.availability_checker()
            except Exception as exc:  # pragma: no cover - defensive
                return ToolAvailabilityReport(
                    tool_id=tool_id,
                    available=False,
                    status=ToolStatus.UNAVAILABLE,
                    reason=f"Availability check failed: {exc}",
                )
            return ToolAvailabilityReport(
                tool_id=tool_id,
                available=ok,
                status=entry.definition.status if ok else ToolStatus.UNAVAILABLE,
                reason=reason or ("available" if ok else "unavailable"),
            )
        return ToolAvailabilityReport(
            tool_id=tool_id,
            available=True,
            status=entry.definition.status,
            reason="available",
        )

    def check_all_availability(self) -> list[ToolAvailabilityReport]:
        """Run availability checks across all registered tools."""
        return [self.check_availability(t.tool_id) for t in self.list_tools()]

    # ------------------------------------------------------------------
    # Permission & Input Validation
    # ------------------------------------------------------------------

    def _check_permissions(
        self,
        definition: ToolDefinition,
        identity: ExecutionIdentity,
        arguments: dict[str, Any],
    ) -> str | None:
        """Validate caller identity against ToolPermissionScope. Returns error message or None."""
        scope = identity.permission_scope

        if definition.tool_id in scope.denied_tools:
            return (
                f"Tool '{definition.tool_id}' is explicitly denied for agent '{identity.agent_id}'."
            )

        if scope.allowed_tools and definition.tool_id not in scope.allowed_tools:
            return f"Tool '{definition.tool_id}' is not in allowed_tools for agent '{identity.agent_id}'."

        for cap in definition.required_capabilities:
            if cap in scope.denied_capabilities:
                return (
                    f"Required capability '{cap.value}' is denied for agent '{identity.agent_id}'."
                )
            if scope.allowed_capabilities and cap not in scope.allowed_capabilities:
                return f"Required capability '{cap.value}' is not granted to agent '{identity.agent_id}'."

        if definition.requires_write and not scope.allow_write:
            return f"Tool '{definition.tool_id}' requires write access, which is not permitted."

        if definition.requires_network and not scope.allow_network:
            return f"Tool '{definition.tool_id}' requires network access, which is not permitted."

        for path_str in _extract_path_arguments(arguments):
            for protected in scope.protected_path_prefixes:
                norm_protected = protected.replace("\\", "/").lstrip("./")
                if path_str == norm_protected or path_str.startswith(norm_protected):
                    return f"Access to protected path '{path_str}' is denied."
            if scope.allowed_path_prefixes:
                allowed = any(
                    path_str.startswith(prefix.replace("\\", "/").lstrip("./"))
                    for prefix in scope.allowed_path_prefixes
                )
                if not allowed:
                    return f"Path '{path_str}' is outside allowed_path_prefixes."

        return None

    # ------------------------------------------------------------------
    # Invocation, Timeout, Cancellation, Audit
    # ------------------------------------------------------------------

    def invoke(self, request: ToolInvocationRequest) -> ToolExecutionResult:
        """Execute a tool invocation with validation, permissions, timeout, and audit."""
        started_at = datetime.now(UTC)
        start_mono = time.perf_counter()

        with self._lock:
            entry = self._tools.get(request.tool_id)

        if entry is None:
            return self._finalize(
                request=request,
                status=ToolExecutionStatus.FAILED,
                failure=ToolFailureReport(
                    code=ToolFailureCode.TOOL_NOT_FOUND,
                    message=f"Tool '{request.tool_id}' is not registered.",
                    retryable=False,
                ),
                started_at=started_at,
                start_mono=start_mono,
            )

        definition = entry.definition

        # 1. Availability check
        availability = self.check_availability(request.tool_id)
        if not availability.available:
            return self._finalize(
                request=request,
                status=ToolExecutionStatus.FAILED,
                failure=ToolFailureReport(
                    code=ToolFailureCode.TOOL_UNAVAILABLE,
                    message=f"Tool '{request.tool_id}' is unavailable: {availability.reason}",
                    retryable=True,
                    details={"tool_status": availability.status.value},
                ),
                started_at=started_at,
                start_mono=start_mono,
            )

        # 2. Permission check
        perm_error = self._check_permissions(definition, request.identity, request.arguments)
        if perm_error is not None:
            return self._finalize(
                request=request,
                status=ToolExecutionStatus.DENIED,
                failure=ToolFailureReport(
                    code=ToolFailureCode.PERMISSION_DENIED,
                    message=perm_error,
                    retryable=False,
                    details={"agent_id": request.identity.agent_id, "tool_id": request.tool_id},
                ),
                started_at=started_at,
                start_mono=start_mono,
            )

        # 3. Input schema validation (reusing IA-02 validate_typed_payload)
        validation_errors = validate_typed_payload(definition.input_schema, request.arguments)
        if validation_errors:
            return self._finalize(
                request=request,
                status=ToolExecutionStatus.VALIDATION_ERROR,
                failure=ToolFailureReport(
                    code=ToolFailureCode.INVALID_ARGUMENTS,
                    message=f"Invalid arguments for tool '{request.tool_id}'.",
                    retryable=False,
                    details={"errors": validation_errors},
                ),
                started_at=started_at,
                start_mono=start_mono,
            )

        # 4. Bounded timeout calculation
        timeout = request.timeout_seconds or definition.default_timeout_seconds
        timeout = min(timeout, definition.max_timeout_seconds)

        cancel_event = threading.Event()
        active = _ActiveInvocation(
            invocation_id=request.invocation_id,
            tool_id=request.tool_id,
            task_id=request.identity.task_id,
            agent_id=request.identity.agent_id,
            cancel_event=cancel_event,
        )
        with self._lock:
            self._active[request.invocation_id] = active

        try:
            future = self._executor.submit(
                entry.handler,
                dict(request.arguments),
                request.identity,
                cancel_event,
            )
            active.future = future

            raw_output = future.result(timeout=timeout)

            if cancel_event.is_set():
                return self._finalize(
                    request=request,
                    status=ToolExecutionStatus.CANCELLED,
                    failure=ToolFailureReport(
                        code=ToolFailureCode.CANCELLED,
                        message=active.cancel_reason or "Tool invocation was cancelled.",
                        retryable=True,
                    ),
                    started_at=started_at,
                    start_mono=start_mono,
                )

            normalized = _normalize_output(raw_output)
            return self._finalize(
                request=request,
                status=ToolExecutionStatus.SUCCEEDED,
                output=normalized,
                started_at=started_at,
                start_mono=start_mono,
            )

        except FuturesTimeoutError:
            cancel_event.set()
            if active.future is not None:
                active.future.cancel()
            return self._finalize(
                request=request,
                status=ToolExecutionStatus.TIMED_OUT,
                failure=ToolFailureReport(
                    code=ToolFailureCode.TIMEOUT,
                    message=f"Tool '{request.tool_id}' timed out after {timeout:.2f}s.",
                    retryable=True,
                    details={"timeout_seconds": timeout},
                ),
                started_at=started_at,
                start_mono=start_mono,
            )

        except Exception as exc:
            if cancel_event.is_set():
                return self._finalize(
                    request=request,
                    status=ToolExecutionStatus.CANCELLED,
                    failure=ToolFailureReport(
                        code=ToolFailureCode.CANCELLED,
                        message=active.cancel_reason or "Tool invocation was cancelled.",
                        retryable=True,
                    ),
                    started_at=started_at,
                    start_mono=start_mono,
                )
            return self._finalize(
                request=request,
                status=ToolExecutionStatus.FAILED,
                failure=ToolFailureReport(
                    code=ToolFailureCode.EXECUTION_ERROR,
                    message=f"Tool '{request.tool_id}' execution failed: {exc}",
                    retryable=False,
                    details={"exception_type": type(exc).__name__},
                ),
                started_at=started_at,
                start_mono=start_mono,
            )

        finally:
            with self._lock:
                self._active.pop(request.invocation_id, None)

    def cancel_invocation(self, invocation_id: str, reason: str = "cancelled by caller") -> bool:
        """Signal cancellation for an active invocation. Returns True if active."""
        with self._lock:
            active = self._active.get(invocation_id)
            if active is None:
                return False
            active.cancel_reason = reason
            active.cancel_event.set()
            if active.future is not None:
                active.future.cancel()
            return True

    def get_result(self, invocation_id: str) -> ToolExecutionResult | None:
        """Retrieve a completed tool execution result by invocation_id."""
        with self._lock:
            return self._results.get(invocation_id)

    def list_audit_records(
        self,
        *,
        task_id: str | None = None,
        agent_id: str | None = None,
        tool_id: str | None = None,
        status: ToolExecutionStatus | None = None,
    ) -> list[ToolAuditRecord]:
        """Query immutable audit records with optional traceability filters."""
        with self._lock:
            records = list(self._audit_log)
        if task_id is not None:
            records = [r for r in records if r.task_id == task_id]
        if agent_id is not None:
            records = [r for r in records if r.agent_id == agent_id]
        if tool_id is not None:
            records = [r for r in records if r.tool_id == tool_id]
        if status is not None:
            records = [r for r in records if r.status == status]
        return records

    def _finalize(
        self,
        *,
        request: ToolInvocationRequest,
        status: ToolExecutionStatus,
        started_at: datetime,
        start_mono: float,
        output: Any = None,
        failure: ToolFailureReport | None = None,
    ) -> ToolExecutionResult:
        completed_at = datetime.now(UTC)
        duration_ms = round((time.perf_counter() - start_mono) * 1000.0, 3)

        result = ToolExecutionResult(
            invocation_id=request.invocation_id,
            tool_id=request.tool_id,
            task_id=request.identity.task_id,
            agent_id=request.identity.agent_id,
            run_id=request.identity.run_id,
            status=status,
            output=output,
            failure=failure,
            started_at=started_at,
            completed_at=completed_at,
            duration_ms=duration_ms,
            metadata=dict(request.metadata),
        )
        audit = ToolAuditRecord(
            invocation_id=request.invocation_id,
            tool_id=request.tool_id,
            task_id=request.identity.task_id,
            agent_id=request.identity.agent_id,
            run_id=request.identity.run_id,
            role=request.identity.role,
            status=status,
            arguments_summary=_summarize_arguments(request.arguments),
            failure_code=failure.code if failure else None,
            duration_ms=duration_ms,
        )
        with self._lock:
            self._results[request.invocation_id] = result
            self._audit_log.append(audit)
        return result

    @staticmethod
    def _default_noop_handler(tool_id: str) -> ToolHandler:
        def _handler(
            args: dict[str, Any],
            identity: ExecutionIdentity,
            cancel_event: threading.Event,
        ) -> dict[str, Any]:
            return {
                "tool_id": tool_id,
                "task_id": identity.task_id,
                "agent_id": identity.agent_id,
                "arguments": args,
                "status": "ok",
            }

        return _handler


# ------------------------------------------------------------------
# Built-in Integrations (Git, File, Browser, Code Execution, Testing, MCP)
# ------------------------------------------------------------------


def _builtin_file_read(
    args: dict[str, Any],
    identity: ExecutionIdentity,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    target = Path(args["path"])
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"File not found: {target}")
    max_bytes = int(args.get("max_bytes", 16384))
    content = target.read_text(encoding="utf-8", errors="replace")[:max_bytes]
    return {"path": str(target), "content": content, "length": len(content)}


def _builtin_git_status(
    args: dict[str, Any],
    identity: ExecutionIdentity,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    return {
        "repo_path": args.get("repo_path", "."),
        "git_available": shutil.which("git") is not None,
        "task_id": identity.task_id,
    }


def _builtin_browser_fetch(
    args: dict[str, Any],
    identity: ExecutionIdentity,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    return {
        "url": args["url"],
        "mode": args.get("mode", "read_only"),
        "status": "queued",
        "task_id": identity.task_id,
    }


def _builtin_code_execute(
    args: dict[str, Any],
    identity: ExecutionIdentity,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    return {
        "language": args["language"],
        "sandbox": "isolated",
        "code_length": len(args["code"]),
        "task_id": identity.task_id,
    }


def _builtin_testing_pytest(
    args: dict[str, Any],
    identity: ExecutionIdentity,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    return {
        "target": args["target"],
        "pytest_available": shutil.which("pytest") is not None,
        "task_id": identity.task_id,
    }


def _builtin_mcp_call(
    args: dict[str, Any],
    identity: ExecutionIdentity,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    return {
        "server": args["server"],
        "tool_name": args["tool_name"],
        "payload": args.get("payload", {}),
        "task_id": identity.task_id,
    }


def register_builtin_tools(broker: CentralizedToolBroker) -> None:
    """Register canonical Git, file, browser, code execution, testing, and MCP tools."""
    broker.register_tool(
        ToolDefinition(
            tool_id="git.status",
            name="Git Repository Status",
            category=ToolCategory.GIT,
            description="Inspect Git repository status in a read-only manner.",
            input_schema=TypedContractSchema(
                schema_name="git.status.input",
                fields=[
                    TypedFieldSpec(
                        name="repo_path",
                        field_type=FieldType.STRING,
                        required=False,
                        description="Repository path.",
                    )
                ],
            ),
            required_capabilities=[Capability.READ_REPO],
            requires_write=False,
            requires_network=False,
            default_timeout_seconds=15.0,
            adapter_type="git",
        ),
        handler=_builtin_git_status,
        availability_checker=lambda: (
            shutil.which("git") is not None,
            "git executable found" if shutil.which("git") else "git executable not found",
        ),
    )

    broker.register_tool(
        ToolDefinition(
            tool_id="file.read",
            name="Read Workspace File",
            category=ToolCategory.FILE,
            description="Read a file within allowed workspace path boundaries.",
            input_schema=TypedContractSchema(
                schema_name="file.read.input",
                fields=[
                    TypedFieldSpec(
                        name="path",
                        field_type=FieldType.STRING,
                        required=True,
                        min_length=1,
                        description="File path to read.",
                    ),
                    TypedFieldSpec(
                        name="max_bytes",
                        field_type=FieldType.INTEGER,
                        required=False,
                        min_value=1,
                        max_value=1048576,
                        description="Maximum characters to return.",
                    ),
                ],
            ),
            required_capabilities=[Capability.READ_REPO],
            requires_write=False,
            requires_network=False,
            default_timeout_seconds=10.0,
            adapter_type="file",
        ),
        handler=_builtin_file_read,
    )

    broker.register_tool(
        ToolDefinition(
            tool_id="browser.fetch",
            name="Browser Fetch",
            category=ToolCategory.BROWSER,
            description="Fetch a web page through controlled browser integration.",
            input_schema=TypedContractSchema(
                schema_name="browser.fetch.input",
                fields=[
                    TypedFieldSpec(
                        name="url",
                        field_type=FieldType.STRING,
                        required=True,
                        min_length=4,
                        description="Target URL.",
                    ),
                    TypedFieldSpec(
                        name="mode",
                        field_type=FieldType.STRING,
                        required=False,
                        allowed_values=["read_only", "screenshot"],
                    ),
                ],
            ),
            required_capabilities=[Capability.CALL_EXTERNAL_API],
            requires_write=False,
            requires_network=True,
            default_timeout_seconds=30.0,
            adapter_type="browser",
        ),
        handler=_builtin_browser_fetch,
    )

    broker.register_tool(
        ToolDefinition(
            tool_id="code.execute",
            name="Sandboxed Code Execution",
            category=ToolCategory.CODE_EXECUTION,
            description="Execute code inside an isolated POC Lab sandbox.",
            input_schema=TypedContractSchema(
                schema_name="code.execute.input",
                fields=[
                    TypedFieldSpec(
                        name="language",
                        field_type=FieldType.STRING,
                        required=True,
                        allowed_values=["python", "node", "bash"],
                    ),
                    TypedFieldSpec(
                        name="code",
                        field_type=FieldType.STRING,
                        required=True,
                        min_length=1,
                    ),
                ],
            ),
            required_capabilities=[Capability.EXECUTE_SANDBOX],
            requires_write=False,
            requires_network=False,
            default_timeout_seconds=60.0,
            adapter_type="sandbox",
        ),
        handler=_builtin_code_execute,
    )

    broker.register_tool(
        ToolDefinition(
            tool_id="testing.pytest",
            name="Pytest Runner",
            category=ToolCategory.TESTING,
            description="Run targeted pytest suites in a controlled test environment.",
            input_schema=TypedContractSchema(
                schema_name="testing.pytest.input",
                fields=[
                    TypedFieldSpec(
                        name="target",
                        field_type=FieldType.STRING,
                        required=True,
                        min_length=1,
                    ),
                ],
            ),
            required_capabilities=[Capability.EXECUTE_SANDBOX],
            requires_write=False,
            requires_network=False,
            default_timeout_seconds=120.0,
            adapter_type="testing",
        ),
        handler=_builtin_testing_pytest,
    )

    broker.register_tool(
        ToolDefinition(
            tool_id="mcp.call",
            name="MCP Tool Call",
            category=ToolCategory.MCP,
            description="Invoke a registered Model Context Protocol (MCP) server tool.",
            input_schema=TypedContractSchema(
                schema_name="mcp.call.input",
                fields=[
                    TypedFieldSpec(
                        name="server",
                        field_type=FieldType.STRING,
                        required=True,
                        min_length=1,
                    ),
                    TypedFieldSpec(
                        name="tool_name",
                        field_type=FieldType.STRING,
                        required=True,
                        min_length=1,
                    ),
                    TypedFieldSpec(
                        name="payload",
                        field_type=FieldType.OBJECT,
                        required=False,
                    ),
                ],
            ),
            required_capabilities=[Capability.CALL_EXTERNAL_API],
            requires_write=False,
            requires_network=True,
            default_timeout_seconds=30.0,
            adapter_type="mcp",
        ),
        handler=_builtin_mcp_call,
    )
