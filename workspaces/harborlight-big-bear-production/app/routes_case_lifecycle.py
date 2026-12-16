"""FastAPI routes for Assessment and Case Lifecycle (PR 1.5 / Roadmap 6.2)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.case_lifecycle import (
    AIAdvisoryNote,
    AIAdvisoryRequest,
    AIAdvisoryReviewRequest,
    AuditEntry,
    CaseAssignRequest,
    CaseCreateRequest,
    CaseLifecycleError,
    CaseRecord,
    CaseStatus,
    CaseTransitionRequest,
    PriorityLevel,
    QueueType,
    case_service,
)

router = APIRouter(prefix="/api/v1/cases", tags=["case-lifecycle"])


@router.get("/state-machine")
def get_state_machine() -> Dict[str, Any]:
    """Return the documented case lifecycle state machine and role policy."""
    return case_service.get_state_machine_spec()


@router.post("", response_model=CaseRecord, status_code=201)
def create_case(payload: CaseCreateRequest) -> CaseRecord:
    """Create a new pantry case in the initial 'received' state."""
    try:
        return case_service.create_case(payload)
    except CaseLifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("", response_model=List[CaseRecord])
def list_cases(
    status: Optional[CaseStatus] = Query(default=None),
    assigned_to: Optional[str] = Query(default=None),
    priority: Optional[PriorityLevel] = Query(default=None),
) -> List[CaseRecord]:
    """List cases with optional status, assignee, and priority filters."""
    return case_service.list_cases(status=status, assigned_to=assigned_to, priority=priority)


@router.get("/queues/summary")
def get_queue_summary() -> Dict[str, int]:
    """Return operational queue counts (active_total, unassigned, urgent, overdue, waiting)."""
    return case_service.get_queue_summary()


@router.get("/queues/{queue_type}", response_model=List[CaseRecord])
def get_queue(queue_type: QueueType) -> List[CaseRecord]:
    """Return operational queue views: unassigned, urgent, overdue, or waiting."""
    return case_service.get_queue(queue_type)


@router.get("/{case_id}", response_model=CaseRecord)
def get_case(case_id: str) -> CaseRecord:
    """Retrieve a single case including its audit history and AI advisory notes."""
    try:
        return case_service.get_case(case_id)
    except CaseLifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{case_id}/transition", response_model=CaseRecord)
def transition_case(case_id: str, payload: CaseTransitionRequest) -> CaseRecord:
    """Validate and apply a role-authorized state transition with audit logging."""
    try:
        return case_service.transition_case(case_id, payload)
    except CaseLifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{case_id}/assign", response_model=CaseRecord)
def assign_case(case_id: str, payload: CaseAssignRequest) -> CaseRecord:
    """Assign or reassign a case with role enforcement and audit logging."""
    try:
        return case_service.assign_case(case_id, payload)
    except CaseLifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{case_id}/ai-advisory", response_model=AIAdvisoryNote, status_code=201)
def add_ai_advisory(case_id: str, payload: AIAdvisoryRequest) -> AIAdvisoryNote:
    """Attach an advisory-only AI note. Does not alter case state or eligibility."""
    try:
        return case_service.add_ai_advisory(case_id, payload)
    except CaseLifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{case_id}/ai-advisory/{advisory_id}/review", response_model=AIAdvisoryNote)
def review_ai_advisory(
    case_id: str, advisory_id: str, payload: AIAdvisoryReviewRequest
) -> AIAdvisoryNote:
    """Record human staff review of an AI advisory note without mutating case state."""
    try:
        return case_service.review_ai_advisory(case_id, advisory_id, payload)
    except CaseLifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/{case_id}/history", response_model=List[AuditEntry])
def get_case_history(case_id: str) -> List[AuditEntry]:
    """Return the complete immutable audit trail for a case."""
    try:
        return case_service.get_case(case_id).history
    except CaseLifecycleError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
