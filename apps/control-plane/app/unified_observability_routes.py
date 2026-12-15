"""FastAPI Control Plane API routes for PR IA-21 — Unified Intelligence Observability."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from packages.common_models.unified_observability import (
    L3_VERIFIED_CAPABILITIES,
    AgentExecutionStatus,
    ApprovalRecord,
    ExecutionFailureRecord,
    ModelRequestRecord,
    ToolActivityRecord,
    VerificationStatus,
)
from workers.intelligence.unified_observability import UnifiedIntelligenceObservability

router = APIRouter(
    prefix="/api/v1/observability/unified",
    tags=["unified-intelligence-observability"],
)

_DEFAULT_PERSIST_DIR = Path("data") / "observability" / "unified"
_OBSERVABILITY: UnifiedIntelligenceObservability = UnifiedIntelligenceObservability(
    persist_dir=_DEFAULT_PERSIST_DIR,
)


def get_unified_observability() -> UnifiedIntelligenceObservability:
    """Return the active in-process UnifiedIntelligenceObservability engine."""
    return _OBSERVABILITY


def reset_unified_observability(
    instance: UnifiedIntelligenceObservability | None = None,
) -> None:
    """Reset the in-process UnifiedIntelligenceObservability engine (used in tests)."""
    global _OBSERVABILITY
    _OBSERVABILITY = instance or UnifiedIntelligenceObservability(
        persist_dir=_DEFAULT_PERSIST_DIR
    )


class WorkflowStartRequest(BaseModel):
    workflow_id: str
    name: str = "workflow"
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentRegisterRequest(BaseModel):
    agent_id: str
    role: str
    task_id: str | None = None
    parent_agent_id: str | None = None
    status: AgentExecutionStatus = AgentExecutionStatus.RUNNING
    metadata: dict[str, Any] = Field(default_factory=dict)


class VerificationRecordRequest(BaseModel):
    verification_id: str
    name: str
    status: VerificationStatus
    target_node_id: str | None = None
    task_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by PR IA-21."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/workflows")
def list_workflows() -> list[dict[str, Any]]:
    """List all traced workflows."""
    return get_unified_observability().list_workflows()


@router.post("/workflows", status_code=status.HTTP_201_CREATED)
def start_workflow(req: WorkflowStartRequest) -> dict[str, Any]:
    """Start tracking a new workflow trace."""
    node = get_unified_observability().start_workflow(
        workflow_id=req.workflow_id,
        name=req.name,
        metadata=req.metadata,
    )
    return node.model_dump(mode="json")


@router.post("/workflows/{workflow_id}/agents", status_code=status.HTTP_201_CREATED)
def register_agent(workflow_id: str, req: AgentRegisterRequest) -> dict[str, Any]:
    """Register a parent agent or subagent in a workflow trace."""
    record = get_unified_observability().record_agent(
        workflow_id=workflow_id,
        agent_id=req.agent_id,
        role=req.role,
        task_id=req.task_id,
        parent_agent_id=req.parent_agent_id,
        status=req.status,
        metadata=req.metadata,
    )
    return record.model_dump(mode="json")


@router.post("/model-requests", status_code=status.HTTP_201_CREATED)
def record_model_request(record: ModelRequestRecord) -> dict[str, Any]:
    """Record an attributable model inference request."""
    saved = get_unified_observability().record_model_request(record)
    return saved.model_dump(mode="json")


@router.post("/tool-calls", status_code=status.HTTP_201_CREATED)
def record_tool_call(record: ToolActivityRecord) -> dict[str, Any]:
    """Record an attributable tool call."""
    saved = get_unified_observability().record_tool_call(record)
    return saved.model_dump(mode="json")


@router.post("/approvals", status_code=status.HTTP_201_CREATED)
def record_approval(record: ApprovalRecord) -> dict[str, Any]:
    """Record an approval gate event."""
    saved = get_unified_observability().record_approval(record)
    return saved.model_dump(mode="json")


@router.post("/failures", status_code=status.HTTP_201_CREATED)
def record_failure(record: ExecutionFailureRecord) -> dict[str, Any]:
    """Record an execution failure."""
    saved = get_unified_observability().record_failure(record)
    return saved.model_dump(mode="json")


@router.post(
    "/workflows/{workflow_id}/verification", status_code=status.HTTP_201_CREATED
)
def record_verification(
    workflow_id: str, req: VerificationRecordRequest
) -> dict[str, Any]:
    """Record final or intermediate verification status for a workflow."""
    node = get_unified_observability().record_verification(
        workflow_id=workflow_id,
        verification_id=req.verification_id,
        name=req.name,
        status=req.status,
        target_node_id=req.target_node_id,
        task_id=req.task_id,
        metadata=req.metadata,
    )
    return node.model_dump(mode="json")


@router.get("/workflows/{workflow_id}/trace")
def get_workflow_trace(workflow_id: str) -> dict[str, Any]:
    """Retrieve the complete, sanitized end-to-end trace for a workflow."""
    try:
        summary = get_unified_observability().get_workflow_trace(workflow_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return summary.model_dump(mode="json")


@router.get("/workflows/{workflow_id}/attribution")
def get_workflow_attribution(workflow_id: str) -> dict[str, Any]:
    """Retrieve per-agent and per-model attribution breakdown."""
    try:
        return get_unified_observability().get_attribution_breakdown(workflow_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/workflows/{workflow_id}/diagnostics")
def diagnose_workflow_failures(workflow_id: str) -> dict[str, Any]:
    """Retrieve structured failure diagnostics for a workflow."""
    try:
        return get_unified_observability().diagnose_failures(workflow_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
