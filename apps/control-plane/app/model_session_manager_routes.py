"""FastAPI Control Plane API routes for PR IA-08 — Model Session Manager."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.model_session_manager import (
    L3_VERIFIED_CAPABILITIES,
    LoadModelRequest,
    MemoryPressureUpdateRequest,
    QueuedRequestState,
    SessionFailureRequest,
    SessionManagerPolicy,
    SubmitSessionRequest,
)
from workers.intelligence.model_session_manager import (
    MemoryPressureError,
    ModelSessionManager,
    SessionCapacityError,
    SessionManagerError,
    SessionNotFoundError,
)

router = APIRouter(
    prefix="/api/v1/model-sessions",
    tags=["model-session-manager"],
)

_MANAGER: ModelSessionManager = ModelSessionManager()


def get_model_session_manager() -> ModelSessionManager:
    """Return the active in-process ModelSessionManager."""
    return _MANAGER


def reset_model_session_manager(
    instance: ModelSessionManager | None = None,
) -> None:
    """Reset the in-process ModelSessionManager (used in tests)."""
    global _MANAGER
    _MANAGER = instance or ModelSessionManager()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by PR IA-08."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/metrics")
def get_metrics() -> dict[str, Any]:
    """Return aggregate Model Session Manager metrics."""
    return get_model_session_manager().get_metrics().model_dump(mode="json")


@router.get("/policy")
def get_policy() -> dict[str, Any]:
    """Return current session manager policy."""
    return get_model_session_manager().policy.model_dump(mode="json")


@router.put("/policy")
def update_policy(policy: SessionManagerPolicy) -> dict[str, Any]:
    """Update session manager policy."""
    updated = get_model_session_manager().update_policy(policy)
    return updated.model_dump(mode="json")


@router.get("")
def list_sessions(active_only: bool = Query(default=False)) -> list[dict[str, Any]]:
    """List registered model sessions."""
    return [
        s.model_dump(mode="json")
        for s in get_model_session_manager().list_sessions(active_only=active_only)
    ]


@router.post("/load", status_code=status.HTTP_201_CREATED)
def load_model(payload: LoadModelRequest) -> dict[str, Any]:
    """Load a model session or reuse an already-loaded session."""
    try:
        session = get_model_session_manager().load_model(
            payload.model_id,
            runtime=payload.runtime,
            backend=payload.backend,
            device=payload.device,
            estimated_memory_mb=payload.estimated_memory_mb,
            warm_up=payload.warm_up,
            metadata=payload.metadata,
        )
    except MemoryPressureError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except SessionCapacityError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc
    except SessionManagerError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc
    return session.model_dump(mode="json")


@router.delete("/{session_id}")
def unload_model(
    session_id: str, force: bool = Query(default=False)
) -> dict[str, Any]:
    """Unload a model session."""
    try:
        session = get_model_session_manager().unload_model(session_id, force=force)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except SessionCapacityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return session.model_dump(mode="json")


@router.post("/requests", status_code=status.HTTP_201_CREATED)
def submit_request(payload: SubmitSessionRequest) -> dict[str, Any]:
    """Submit an agent inference request to the shared session pool."""
    try:
        req = get_model_session_manager().submit_request(
            payload.agent_id,
            payload.model_id,
            priority=payload.priority,
            timeout_seconds=payload.timeout_seconds,
            metadata=payload.metadata,
        )
    except SessionCapacityError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc
    return req.model_dump(mode="json")


@router.get("/requests")
def list_requests(
    state: QueuedRequestState | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List tracked inference requests."""
    return [
        r.model_dump(mode="json")
        for r in get_model_session_manager().list_requests(state=state)
    ]


@router.post("/requests/{request_id}/complete")
def complete_request(
    request_id: str, error: str | None = Query(default=None)
) -> dict[str, Any]:
    """Mark a running request as completed or failed."""
    try:
        req = get_model_session_manager().complete_request(request_id, error=error)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return req.model_dump(mode="json")


@router.post("/requests/{request_id}/cancel")
def cancel_request(
    request_id: str, reason: str = Query(default="Cancelled via API")
) -> dict[str, Any]:
    """Cancel a queued or running request."""
    try:
        req = get_model_session_manager().cancel_request(request_id, reason=reason)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return req.model_dump(mode="json")


@router.post("/memory-pressure")
def update_memory_pressure(payload: MemoryPressureUpdateRequest) -> dict[str, Any]:
    """Report host memory telemetry and apply safe memory-pressure behavior."""
    snapshot = get_model_session_manager().update_memory_pressure(
        payload.total_ram_gb, payload.available_ram_gb
    )
    return snapshot.model_dump(mode="json")


@router.post("/evict-idle")
def evict_idle_sessions() -> dict[str, Any]:
    """Evict idle sessions past the configured idle timeout."""
    evicted = get_model_session_manager().evict_idle_sessions()
    return {"evicted_session_ids": evicted}


@router.post("/enforce-timeouts")
def enforce_timeouts() -> dict[str, Any]:
    """Expire queued or running requests that exceeded their timeout."""
    timed_out = get_model_session_manager().enforce_timeouts()
    return {"timed_out_request_ids": timed_out}


@router.get("/health")
def check_all_health() -> list[dict[str, Any]]:
    """Run health checks across all active sessions."""
    return [
        h.model_dump(mode="json")
        for h in get_model_session_manager().check_all_health()
    ]


@router.post("/{session_id}/failure")
def record_session_failure(
    session_id: str, payload: SessionFailureRequest
) -> dict[str, Any]:
    """Record a session failure and run recovery policy."""
    try:
        session = get_model_session_manager().record_session_failure(
            session_id, payload.error, auto_recover=payload.auto_recover
        )
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return session.model_dump(mode="json")


@router.get("/queues")
def get_queue_depths() -> dict[str, int]:
    """Return per-model queued request depths."""
    return get_model_session_manager().get_per_model_queue_depth()


@router.post("/{session_id}/warm-up")
def warm_up_session(session_id: str) -> dict[str, Any]:
    """Run warm-up on a loaded model session."""
    try:
        session = get_model_session_manager().warm_up_session(session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except SessionManagerError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return session.model_dump(mode="json")


@router.post("/{session_id}/recover")
def recover_session(session_id: str) -> dict[str, Any]:
    """Manually attempt recovery for a degraded/failed session."""
    try:
        session = get_model_session_manager().recover_session(session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return session.model_dump(mode="json")
