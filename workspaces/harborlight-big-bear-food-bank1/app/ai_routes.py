"""FastAPI routes for the AI Operations Assistant (PR QA-34)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException, Query

from app.ai_models import (
    AIAuditEntry,
    AIModelConfig,
    AIQueryRequest,
    AIQueryResponse,
    ActionProposal,
    ActionProposalCreate,
    ActionProposalDecision,
    IntakeExtractionRequest,
    IntakeExtractionResult,
    MissingInfoRequest,
    MissingInfoResult,
    ProposalStatus,
    ProviderStatusUpdate,
    UserRole,
)
from app.ai_service import AIAssistantError, ai_assistant_service

router = APIRouter(prefix="/api/v1/ai", tags=["ai-assistant"])


def _handle(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except AIAssistantError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


def _parse_role(role_header: Optional[str], default: UserRole = UserRole.STAFF) -> UserRole:
    if not role_header:
        return default
    try:
        return UserRole(role_header.strip().lower())
    except ValueError as exc:
        raise HTTPException(
            status_code=403,
            detail=f"Unknown or unauthorized role '{role_header}'.",
        ) from exc


# ------------------------------------------------------------------
# Configuration & Provider Outage Control
# ------------------------------------------------------------------


@router.get("/config", response_model=AIModelConfig)
def get_ai_config() -> AIModelConfig:
    return ai_assistant_service.get_config()


@router.post("/provider/status", response_model=AIModelConfig)
def update_provider_status(
    payload: ProviderStatusUpdate,
    x_user_id: str = Header(default="admin-user"),
    x_user_role: str = Header(default="admin"),
) -> AIModelConfig:
    role = _parse_role(x_user_role, default=UserRole.ADMIN)
    return _handle(ai_assistant_service.set_provider_status, payload, x_user_id, role)


# ------------------------------------------------------------------
# Authorized Operational Queries & Intake Assistance
# ------------------------------------------------------------------


@router.post("/query", response_model=AIQueryResponse)
def run_ai_query(
    payload: AIQueryRequest,
    x_user_role: Optional[str] = Header(default=None),
    x_user_id: Optional[str] = Header(default=None),
) -> AIQueryResponse:
    if x_user_role:
        payload = payload.model_copy(update={"actor_role": _parse_role(x_user_role)})
    if x_user_id:
        payload = payload.model_copy(update={"actor_id": x_user_id})
    return _handle(ai_assistant_service.query, payload)


@router.post("/intake/extract", response_model=IntakeExtractionResult)
def extract_intake(
    payload: IntakeExtractionRequest,
    x_user_role: Optional[str] = Header(default=None),
    x_user_id: Optional[str] = Header(default=None),
) -> IntakeExtractionResult:
    if x_user_role:
        payload = payload.model_copy(update={"actor_role": _parse_role(x_user_role)})
    if x_user_id:
        payload = payload.model_copy(update={"actor_id": x_user_id})
    return _handle(ai_assistant_service.extract_intake, payload)


@router.post("/intake/missing-info", response_model=MissingInfoResult)
def check_missing_info(
    payload: MissingInfoRequest,
    x_user_role: Optional[str] = Header(default=None),
    x_user_id: Optional[str] = Header(default=None),
) -> MissingInfoResult:
    if x_user_role:
        payload = payload.model_copy(update={"actor_role": _parse_role(x_user_role)})
    if x_user_id:
        payload = payload.model_copy(update={"actor_id": x_user_id})
    return _handle(ai_assistant_service.identify_missing_info, payload)


# ------------------------------------------------------------------
# Read-Only Operational Summaries & Reports
# ------------------------------------------------------------------


@router.get("/summaries/inventory")
def summary_inventory(
    x_user_id: str = Header(default="staff-user"),
    x_user_role: str = Header(default="staff"),
) -> Dict[str, Any]:
    role = _parse_role(x_user_role)
    return _handle(ai_assistant_service.get_inventory_summary, x_user_id, role)


@router.get("/summaries/distributions")
def summary_distributions(
    x_user_id: str = Header(default="staff-user"),
    x_user_role: str = Header(default="staff"),
) -> Dict[str, Any]:
    role = _parse_role(x_user_role)
    return _handle(ai_assistant_service.get_distribution_summary, x_user_id, role)


@router.get("/summaries/staff-tasks")
def summary_staff_tasks(
    x_user_id: str = Header(default="staff-user"),
    x_user_role: str = Header(default="staff"),
) -> Dict[str, Any]:
    role = _parse_role(x_user_role)
    return _handle(ai_assistant_service.get_staff_task_summary, x_user_id, role)


@router.get("/reports/operational")
def operational_report(
    x_user_id: str = Header(default="staff-user"),
    x_user_role: str = Header(default="staff"),
) -> Dict[str, Any]:
    role = _parse_role(x_user_role)
    return _handle(ai_assistant_service.get_operational_report, x_user_id, role)


# ------------------------------------------------------------------
# Human-in-the-Loop Action Proposals & Audit Log
# ------------------------------------------------------------------


@router.post("/proposals", response_model=ActionProposal, status_code=201)
def create_proposal(payload: ActionProposalCreate) -> ActionProposal:
    return _handle(ai_assistant_service.create_proposal, payload)


@router.get("/proposals", response_model=List[ActionProposal])
def list_proposals(
    status: Optional[ProposalStatus] = Query(default=None),
) -> List[ActionProposal]:
    return ai_assistant_service.list_proposals(status=status)


@router.post("/proposals/{proposal_id}/decision", response_model=ActionProposal)
def decide_proposal(
    proposal_id: str, payload: ActionProposalDecision
) -> ActionProposal:
    return _handle(ai_assistant_service.decide_proposal, proposal_id, payload)


@router.get("/audit", response_model=List[AIAuditEntry])
def list_audit(
    x_user_id: str = Header(default="staff-user"),
    x_user_role: str = Header(default="staff"),
) -> List[AIAuditEntry]:
    role = _parse_role(x_user_role)
    return _handle(ai_assistant_service.list_audit_log, x_user_id, role)
