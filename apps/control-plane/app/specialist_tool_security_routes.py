"""FastAPI Control Plane API routes for LM-13 Specialist Tool Permissions, Isolation, and Approval."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from packages.common_models.specialist_tool_security import (
    ApprovalActionPayload,
    ApprovalDecisionStatus,
    ApprovalRequestRecord,
    QuotaUsageSnapshot,
    SecretRedactionReport,
    SpecialistToolAuditRecord,
    SpecialistToolDecision,
    SpecialistToolExecutionResponse,
    SpecialistToolQuota,
    SpecialistToolRequest,
)
from packages.common_models.tool_broker import CancelInvocationRequest
from workers.intelligence.specialist_tool_security import (
    SpecialistToolSecurityGateway,
    redact_secrets,
)

from .tool_broker_routes import get_tool_broker

router = APIRouter(
    prefix="/api/v1/specialist-tools",
    tags=["specialist-tool-security"],
)

_GATEWAY = SpecialistToolSecurityGateway(broker=get_tool_broker())


def get_specialist_tool_gateway() -> SpecialistToolSecurityGateway:
    """Return the active in-process SpecialistToolSecurityGateway."""
    return _GATEWAY


def reset_specialist_tool_gateway(
    *,
    quota: SpecialistToolQuota | None = None,
) -> SpecialistToolSecurityGateway:
    """Reset the in-process SpecialistToolSecurityGateway (used in tests)."""
    global _GATEWAY
    _GATEWAY = SpecialistToolSecurityGateway(
        broker=get_tool_broker(),
        quota=quota,
    )
    return _GATEWAY


class RedactPreviewRequest(BaseModel):
    payload: Any


class RedactPreviewResponse(BaseModel):
    redacted: Any
    report: SecretRedactionReport


@router.post("/execute", response_model=SpecialistToolExecutionResponse)
def execute_specialist_tool(
    request: SpecialistToolRequest,
) -> SpecialistToolExecutionResponse:
    """Evaluate permissions, isolation, quotas, and approvals, then invoke via Tool Broker."""
    return _GATEWAY.evaluate_and_execute(request)


@router.get("/approvals", response_model=list[ApprovalRequestRecord])
def list_approvals(
    approval_status: ApprovalDecisionStatus | None = Query(default=None, alias="status"),
    project_id: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
) -> list[ApprovalRequestRecord]:
    """List approval requests for sensitive specialist tool actions."""
    return _GATEWAY.list_approvals(
        status=approval_status,
        project_id=project_id,
        agent_id=agent_id,
    )


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalRequestRecord)
def approve_sensitive_action(
    approval_id: str,
    payload: ApprovalActionPayload,
) -> ApprovalRequestRecord:
    """Approve a pending sensitive specialist tool action."""
    record = _GATEWAY.approve_request(
        approval_id,
        decided_by=payload.decided_by,
        note=payload.note,
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Approval '{approval_id}' not found.",
        )
    return record


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalRequestRecord)
def reject_sensitive_action(
    approval_id: str,
    payload: ApprovalActionPayload,
) -> ApprovalRequestRecord:
    """Reject a pending sensitive specialist tool action."""
    record = _GATEWAY.reject_request(
        approval_id,
        decided_by=payload.decided_by,
        note=payload.note,
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Approval '{approval_id}' not found.",
        )
    return record


@router.post("/invocations/{invocation_id}/cancel")
def cancel_specialist_invocation(
    invocation_id: str,
    payload: CancelInvocationRequest,
) -> dict[str, object]:
    """Cancel an active brokered specialist tool invocation."""
    cancelled = _GATEWAY.cancel_invocation(invocation_id, reason=payload.reason)
    return {"invocation_id": invocation_id, "cancelled": cancelled}


@router.get("/audit", response_model=list[SpecialistToolAuditRecord])
def list_audit_records(
    agent_id: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    model_id: str | None = Query(default=None),
    decision: SpecialistToolDecision | None = Query(default=None),
) -> list[SpecialistToolAuditRecord]:
    """Query immutable specialist tool security audit records."""
    return _GATEWAY.list_audit_records(
        agent_id=agent_id,
        task_id=task_id,
        project_id=project_id,
        model_id=model_id,
        decision=decision,
    )


@router.get("/quotas", response_model=QuotaUsageSnapshot)
def get_quota_usage(
    task_id: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
) -> QuotaUsageSnapshot:
    """Inspect current resource and spend quota usage for a task/agent."""
    return _GATEWAY.get_quota_usage(task_id=task_id, agent_id=agent_id)


@router.post("/redact", response_model=RedactPreviewResponse)
def redact_payload_preview(payload: RedactPreviewRequest) -> RedactPreviewResponse:
    """Preview secret redaction on an arbitrary payload."""
    redacted, report = redact_secrets(payload.payload)
    return RedactPreviewResponse(redacted=redacted, report=report)
