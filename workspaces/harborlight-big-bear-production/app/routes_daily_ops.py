"""FastAPI routes for Daily Operations Brief and Exception Queue (PR 1.15 / Roadmap 7.3)."""

from __future__ import annotations

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.daily_ops import (
    DailyOperationsBrief,
    DailyOpsError,
    ExceptionAuditEntry,
    ExceptionCategory,
    ExceptionItem,
    ExceptionSeverity,
    ExceptionUpdateRequest,
    FailedCommunicationCreateRequest,
    FailedCommunicationRecord,
    daily_ops_service,
)

router = APIRouter(prefix="/api/v1/daily-ops", tags=["daily-ops"])


@router.get("/brief", response_model=DailyOperationsBrief)
def get_daily_brief(
    brief_date: Optional[date] = Query(default=None),
    include_resolved: bool = Query(default=False),
    include_ai_summary: bool = Query(default=False),
    category: Optional[ExceptionCategory] = Query(default=None),
    severity: Optional[ExceptionSeverity] = Query(default=None),
    owner: Optional[str] = Query(default=None),
) -> DailyOperationsBrief:
    """Return the deterministic daily operations brief and exception queue."""
    return daily_ops_service.build_daily_brief(
        brief_date=brief_date,
        include_resolved=include_resolved,
        include_ai_summary=include_ai_summary,
        category=category,
        severity=severity,
        owner=owner,
    )


@router.get("/exceptions", response_model=List[ExceptionItem])
def list_exceptions(
    brief_date: Optional[date] = Query(default=None),
    include_resolved: bool = Query(default=False),
    category: Optional[ExceptionCategory] = Query(default=None),
    severity: Optional[ExceptionSeverity] = Query(default=None),
    owner: Optional[str] = Query(default=None),
) -> List[ExceptionItem]:
    """Return the active exception queue with owner, age, severity, status, and source links."""
    brief = daily_ops_service.build_daily_brief(
        brief_date=brief_date,
        include_resolved=include_resolved,
        category=category,
        severity=severity,
        owner=owner,
    )
    return brief.exceptions


@router.patch("/exceptions/{exception_id}", response_model=ExceptionItem)
def update_exception(
    exception_id: str,
    payload: ExceptionUpdateRequest,
    brief_date: Optional[date] = Query(default=None),
) -> ExceptionItem:
    """Assign an exception owner, update status/next action, and record an audit entry."""
    try:
        return daily_ops_service.update_exception(
            exception_id,
            payload,
            brief_date=brief_date,
        )
    except DailyOpsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/failed-communications",
    response_model=FailedCommunicationRecord,
    status_code=201,
)
def log_failed_communication(
    payload: FailedCommunicationCreateRequest,
) -> FailedCommunicationRecord:
    """Record a failed outbound communication to surface in the exception queue."""
    try:
        return daily_ops_service.log_failed_communication(payload)
    except DailyOpsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get(
    "/failed-communications/{comm_id}",
    response_model=FailedCommunicationRecord,
)
def get_failed_communication(comm_id: str) -> FailedCommunicationRecord:
    """Retrieve a recorded failed communication by ID (authorized source link target)."""
    for rec in daily_ops_service.list_failed_communications():
        if rec.comm_id == comm_id:
            return rec
    raise HTTPException(status_code=404, detail=f"Failed communication '{comm_id}' not found.")


@router.get("/audit", response_model=List[ExceptionAuditEntry])
def list_daily_ops_audit(
    exception_id: Optional[str] = Query(default=None),
) -> List[ExceptionAuditEntry]:
    """Return the immutable audit trail for exception assignments and updates."""
    return daily_ops_service.list_audit(exception_id=exception_id)
