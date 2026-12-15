"""Control-plane FastAPI routes for PR IA-14 Execution Isolation & Permission Enforcement."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from packages.common_models.execution_isolation import (
    L3_VERIFIED_CAPABILITIES,
    ApprovalDecision,
    ApprovalRequest,
    AuditEventType,
    Capability,
    EgressDecision,
    ExecutionAuditEntry,
    SensitiveActionType,
    default_agent_execution_policy,
)
from workers.security.execution_isolation import (
    ExecutionIsolationEnforcer,
    sanitize_model_context,
)

router = APIRouter(prefix="/api/v1/execution-isolation", tags=["execution-isolation"])

_enforcer = ExecutionIsolationEnforcer()


class PermissionCheckRequest(BaseModel):
    agent_id: str
    capability: Capability
    resource: str | None = None


class PermissionCheckResponse(BaseModel):
    agent_id: str
    capability: Capability
    allowed: bool


class WorkspaceValidateRequest(BaseModel):
    agent_id: str
    allowed_roots: list[str] = Field(default_factory=list)
    target_path: str


class WorkspaceValidateResponse(BaseModel):
    agent_id: str
    target_path: str
    allowed: bool
    reason: str = ""


class EgressEvaluateRequest(BaseModel):
    agent_id: str
    host: str
    port: int = 443
    allowed_hosts: list[str] = Field(default_factory=list)


class RedactRequest(BaseModel):
    payload: Any


class RedactResponse(BaseModel):
    redacted: Any
    redactions_applied: int


class ApprovalCreateRequest(BaseModel):
    agent_id: str
    action_type: SensitiveActionType
    resource: str = ""
    justification: str = ""
    estimated_spend_usd: float = Field(default=0.0, ge=0.0)


@router.get("/capabilities")
def get_verified_capabilities() -> dict[str, dict[str, str]]:
    """Return L3-verified ENVIOR capabilities reused by execution isolation."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/permission/check", response_model=PermissionCheckResponse)
def check_agent_permission(req: PermissionCheckRequest) -> PermissionCheckResponse:
    """Evaluate least-privilege capability for an autonomous agent."""
    policy = default_agent_execution_policy(req.agent_id)
    allowed = _enforcer.check_permission(
        policy,
        req.capability,
        resource=req.resource,
        raise_on_deny=False,
    )
    return PermissionCheckResponse(
        agent_id=req.agent_id,
        capability=req.capability,
        allowed=allowed,
    )


@router.post("/workspace/validate", response_model=WorkspaceValidateResponse)
def validate_workspace(req: WorkspaceValidateRequest) -> WorkspaceValidateResponse:
    """Validate whether a target path stays within allowed workspace roots."""
    policy = default_agent_execution_policy(
        req.agent_id,
        allowed_roots=tuple(req.allowed_roots),
    )
    try:
        _enforcer.validate_workspace_path(policy, req.target_path, raise_on_deny=True)
        return WorkspaceValidateResponse(
            agent_id=req.agent_id,
            target_path=req.target_path,
            allowed=True,
            reason="within workspace boundary",
        )
    except Exception as exc:
        return WorkspaceValidateResponse(
            agent_id=req.agent_id,
            target_path=req.target_path,
            allowed=False,
            reason=str(exc),
        )


@router.post("/egress/evaluate", response_model=EgressDecision)
def evaluate_egress(req: EgressEvaluateRequest) -> EgressDecision:
    """Evaluate outbound network egress against default-deny policy."""
    base = default_agent_execution_policy(req.agent_id)
    policy = base.model_copy(
        update={
            "egress_policy": base.egress_policy.model_copy(
                update={"allowed_hosts": tuple(req.allowed_hosts)}
            )
        }
    )
    return _enforcer.evaluate_egress(policy, req.host, req.port, raise_on_deny=False)


@router.post("/redact", response_model=RedactResponse)
def redact_payload(req: RedactRequest) -> RedactResponse:
    """Redact secrets from arbitrary text or structured model context."""
    cleaned, count = sanitize_model_context(req.payload, redactor=_enforcer.redactor)
    return RedactResponse(redacted=cleaned, redactions_applied=count)


@router.post("/approvals/request", response_model=ApprovalRequest)
def create_approval_request(req: ApprovalCreateRequest) -> ApprovalRequest:
    """Create a pending sensitive-action approval request."""
    return _enforcer.request_approval(
        agent_id=req.agent_id,
        action_type=req.action_type,
        resource=req.resource,
        justification=req.justification,
        estimated_spend_usd=req.estimated_spend_usd,
    )


@router.post("/approvals/{approval_id}/decide", response_model=ApprovalRequest)
def decide_approval_request(approval_id: str, decision: ApprovalDecision) -> ApprovalRequest:
    """Approve or deny a pending sensitive-action approval request."""
    try:
        return _enforcer.decide_approval(approval_id, decision)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/audit", response_model=list[ExecutionAuditEntry])
def list_audit_entries(
    agent_id: str | None = None,
    event_type: AuditEventType | None = None,
    allowed: bool | None = None,
    limit: int = 100,
) -> list[ExecutionAuditEntry]:
    """Query the secret-redacted execution isolation audit trail."""
    return _enforcer.audit_trail.query(
        agent_id=agent_id,
        event_type=event_type,
        allowed=allowed,
        limit=limit,
    )
