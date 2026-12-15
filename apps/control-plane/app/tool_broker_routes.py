"""FastAPI Control Plane API routes for PR IA-13 Centralized Tool Broker."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from packages.agent_orchestration.tool_broker import (
    L3_VERIFIED_CAPABILITIES,
    CentralizedToolBroker,
)
from packages.common_models.tool_broker import (
    CancelInvocationRequest,
    RegisterToolRequest,
    ToolAuditRecord,
    ToolAvailabilityReport,
    ToolCategory,
    ToolDefinition,
    ToolExecutionResult,
    ToolExecutionStatus,
    ToolInvocationRequest,
    ToolStatus,
)

router = APIRouter(
    prefix="/api/v1/tool-broker",
    tags=["tool-broker"],
)

_BROKER = CentralizedToolBroker()


def get_tool_broker() -> CentralizedToolBroker:
    """Return the active in-process CentralizedToolBroker."""
    return _BROKER


def reset_tool_broker(*, register_builtins: bool = True) -> CentralizedToolBroker:
    """Reset the in-process CentralizedToolBroker (used in tests)."""
    global _BROKER
    _BROKER = CentralizedToolBroker(register_builtins=register_builtins)
    return _BROKER


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by PR IA-13."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/tools", response_model=list[ToolDefinition])
def list_tools(
    category: ToolCategory | None = Query(default=None),
    tool_status: ToolStatus | None = Query(default=None, alias="status"),
) -> list[ToolDefinition]:
    """List registered tools in the Centralized Tool Broker."""
    return _BROKER.list_tools(category=category, status=tool_status)


@router.post("/tools", response_model=ToolDefinition, status_code=status.HTTP_201_CREATED)
def register_tool(payload: RegisterToolRequest) -> ToolDefinition:
    """Register or update a tool definition in the Centralized Tool Broker."""
    return _BROKER.register_tool(payload.definition)


@router.get("/tools/{tool_id}", response_model=ToolDefinition)
def get_tool(tool_id: str) -> ToolDefinition:
    """Get a single registered tool definition by ID."""
    definition = _BROKER.get_tool(tool_id)
    if definition is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool '{tool_id}' not found.",
        )
    return definition


@router.get("/tools/{tool_id}/availability", response_model=ToolAvailabilityReport)
def check_tool_availability(tool_id: str) -> ToolAvailabilityReport:
    """Check operational availability of a registered tool."""
    return _BROKER.check_availability(tool_id)


@router.post("/invoke", response_model=ToolExecutionResult)
def invoke_tool(request: ToolInvocationRequest) -> ToolExecutionResult:
    """Invoke a registered tool through the Centralized Tool Broker."""
    return _BROKER.invoke(request)


@router.get("/invocations/{invocation_id}", response_model=ToolExecutionResult)
def get_invocation_result(invocation_id: str) -> ToolExecutionResult:
    """Retrieve a completed tool execution result by invocation_id."""
    result = _BROKER.get_result(invocation_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Invocation '{invocation_id}' not found.",
        )
    return result


@router.post("/invocations/{invocation_id}/cancel")
def cancel_invocation(
    invocation_id: str,
    payload: CancelInvocationRequest,
) -> dict[str, object]:
    """Cancel an active tool invocation."""
    cancelled = _BROKER.cancel_invocation(invocation_id, reason=payload.reason)
    return {"invocation_id": invocation_id, "cancelled": cancelled}


@router.get("/audit", response_model=list[ToolAuditRecord])
def list_audit_records(
    task_id: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
    tool_id: str | None = Query(default=None),
    execution_status: ToolExecutionStatus | None = Query(default=None, alias="status"),
) -> list[ToolAuditRecord]:
    """Query immutable tool broker audit records."""
    return _BROKER.list_audit_records(
        task_id=task_id,
        agent_id=agent_id,
        tool_id=tool_id,
        status=execution_status,
    )
