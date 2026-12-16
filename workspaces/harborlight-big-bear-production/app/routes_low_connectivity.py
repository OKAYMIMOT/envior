"""FastAPI routes for Low-Connectivity Behavior & Safe Retries (PR 1.17 — 8.2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.low_connectivity import (
    IdempotencyConflictError,
    OfflineQueueRejectedError,
    SubmissionState,
    low_connectivity_service,
)

router = APIRouter(prefix="/api/v1/connectivity", tags=["low-connectivity"])


class SafeDraftRequest(BaseModel):
    form_type: str = Field(..., min_length=1, max_length=64)
    actor_id: str = Field(..., min_length=1, max_length=64)
    tenant_id: str = Field(default="big-bear", max_length=64)
    draft_id: str | None = Field(default=None, max_length=64)
    fields: dict[str, Any] = Field(default_factory=dict)


class IdempotentSubmissionRequest(BaseModel):
    idempotency_key: str | None = Field(default=None, max_length=128)
    operation_type: str = Field(..., min_length=1, max_length=64)
    actor_id: str = Field(..., min_length=1, max_length=64)
    tenant_id: str = Field(default="big-bear", max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
    simulate_failure: str | None = Field(default=None, max_length=32)
    offline_queued: bool = False


@router.get("/health")
def connectivity_health() -> dict[str, Any]:
    return low_connectivity_service.connectivity_probe()


@router.get("/policy")
def connectivity_policy() -> dict[str, Any]:
    return low_connectivity_service.get_policy().model_dump()


@router.post("/drafts", status_code=status.HTTP_201_CREATED)
def save_safe_draft(req: SafeDraftRequest) -> dict[str, Any]:
    record = low_connectivity_service.save_draft(
        form_type=req.form_type,
        actor_id=req.actor_id,
        fields=req.fields,
        tenant_id=req.tenant_id,
        draft_id=req.draft_id,
    )
    return record.model_dump(mode="json")


@router.get("/drafts")
def list_safe_drafts(
    actor_id: str | None = Query(default=None),
    form_type: str | None = Query(default=None),
) -> dict[str, Any]:
    drafts = low_connectivity_service.list_drafts(
        actor_id=actor_id,
        form_type=form_type,
    )
    return {"drafts": [d.model_dump(mode="json") for d in drafts], "count": len(drafts)}


@router.get("/drafts/{draft_id}")
def get_safe_draft(draft_id: str) -> dict[str, Any]:
    record = low_connectivity_service.get_draft(draft_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Draft not found or expired.")
    return record.model_dump(mode="json")


@router.delete("/drafts/{draft_id}")
def delete_safe_draft(draft_id: str) -> dict[str, Any]:
    deleted = low_connectivity_service.delete_draft(draft_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Draft not found.")
    return {"deleted": True, "draft_id": draft_id}


@router.post("/submissions")
def create_idempotent_submission(
    req: IdempotentSubmissionRequest,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JSONResponse:
    resolved_key = (idempotency_key_header or req.idempotency_key or "").strip()
    if not resolved_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An Idempotency-Key header or idempotency_key field is required.",
        )

    try:
        outcome = low_connectivity_service.submit_idempotent(
            idempotency_key=resolved_key,
            operation_type=req.operation_type,
            payload=req.payload,
            actor_id=req.actor_id,
            tenant_id=req.tenant_id,
            simulate_failure=req.simulate_failure,
            offline_queued=req.offline_queued,
        )
    except OfflineQueueRejectedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    body = outcome.model_dump(mode="json")
    if outcome.record.state == SubmissionState.FAILED:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=body,
        )
    http_status = status.HTTP_200_OK if outcome.replayed else status.HTTP_201_CREATED
    return JSONResponse(status_code=http_status, content=body)


@router.get("/submissions")
def list_submissions(
    state: SubmissionState | None = Query(default=None),
    operation_type: str | None = Query(default=None),
) -> dict[str, Any]:
    items = low_connectivity_service.list_submissions(
        state=state,
        operation_type=operation_type,
    )
    return {
        "submissions": [s.model_dump(mode="json") for s in items],
        "count": len(items),
    }


@router.get("/submissions/{idempotency_key}")
def get_submission(idempotency_key: str) -> dict[str, Any]:
    record = low_connectivity_service.get_submission(idempotency_key)
    if record is None:
        raise HTTPException(status_code=404, detail="Submission not found.")
    return record.model_dump(mode="json")
