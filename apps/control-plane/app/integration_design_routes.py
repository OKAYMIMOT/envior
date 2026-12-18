"""PR 1.15 — Integration Design Live Control-Plane API Routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.integration_design_engine import get_integration_design_engine

router = APIRouter(prefix="/api/v1/integration-design", tags=["integration-design"])


class SignEventRequest(BaseModel):
    source_system: str = Field(default="movingon", min_length=1)
    target_system: str = Field(default="harborlight", min_length=1)
    organization_id: str = Field(default="org-harborlight-pilot", min_length=1)
    event_type: str = Field(default="donation.submitted", min_length=1)
    schema_version: str = Field(default="1.0")
    sequence_number: int = Field(default=1, ge=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    event_id: str | None = None
    idempotency_key: str | None = None
    occurred_at: str | None = None


class IngestEventRequest(BaseModel):
    event_id: str = Field(..., min_length=1)
    event_type: str = Field(..., min_length=1)
    schema_version: str = Field(..., min_length=1)
    source_system: str = Field(..., min_length=1)
    target_system: str = Field(..., min_length=1)
    organization_id: str = Field(..., min_length=1)
    sequence_number: int = Field(default=1, ge=1)
    occurred_at: str = Field(..., min_length=1)
    idempotency_key: str = Field(..., min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    signature: str = Field(..., min_length=1)
    simulate_failure: bool = False
    failure_reason: str | None = None


class ReconcileRequest(BaseModel):
    operator: str = Field(..., min_length=1)
    action: str = Field(..., pattern="^(replay|mark_resolved|discard)$")
    notes: str = ""


class BoundaryVerifyRequest(BaseModel):
    source_system: str = Field(default="movingon", min_length=1)
    target_system: str = Field(default="harborlight", min_length=1)
    source_db_credential_id: str = Field(..., min_length=1)
    target_db_credential_id: str = Field(..., min_length=1)
    direct_db_mutation_attempted: bool = False
    transport_mode: str = Field(default="signed_http_event")


@router.get("/summary")
def get_integration_summary() -> dict[str, Any]:
    """Return live PR 1.15 integration design metrics, DLQ, and boundary checks."""
    return get_integration_design_engine().get_summary()


@router.post("/sign")
def sign_integration_event(body: SignEventRequest) -> dict[str, Any]:
    """Sign an integration event envelope with HMAC-SHA256 for a registered source system."""
    try:
        return get_integration_design_engine().sign_event(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/events/ingest")
def ingest_integration_event(body: IngestEventRequest) -> dict[str, Any]:
    """Verify signature, schema version, replay window, idempotency, and process/retry/DLQ."""
    try:
        return get_integration_design_engine().ingest_event(**body.model_dump())
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/events")
def list_integration_events(
    status: str | None = Query(default=None),
    organization_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List ingested integration events with optional status or organization filter."""
    return get_integration_design_engine().list_events(
        status=status,
        organization_id=organization_id,
    )


@router.get("/dlq")
def list_dead_letter_events() -> list[dict[str, Any]]:
    """List dead-letter events awaiting manual reconciliation."""
    return get_integration_design_engine().list_dlq()


@router.post("/dlq/{event_id}/reconcile")
def reconcile_dead_letter_event(event_id: str, body: ReconcileRequest) -> dict[str, Any]:
    """Manually reconcile a dead-letter event (replay, mark_resolved, or discard)."""
    try:
        return get_integration_design_engine().reconcile_dead_letter(
            event_id=event_id,
            operator=body.operator,
            action=body.action,
            notes=body.notes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/boundary/verify")
def verify_system_boundary(body: BoundaryVerifyRequest) -> dict[str, Any]:
    """Verify MovingOn <-> Harborlight credential & data-store isolation."""
    return get_integration_design_engine().verify_boundary_isolation(**body.model_dump())
