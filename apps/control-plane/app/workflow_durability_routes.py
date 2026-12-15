"""FastAPI Control Plane routes for P9-02 Workflow Durability & Recovery Consistency."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.lifecycle import InvalidStateTransitionError
from packages.common_models.workflow_durability import (
    DEFAULT_STATE_OWNERSHIP_RULES,
    P9_02_REUSED_L3_CAPABILITIES,
    DurableJobContract,
    ExecutionMode,
    PauseCancelRequest,
    ReconcileRequest,
    RecoverRequest,
    RetryPolicy,
    SubmitWorkflowRequest,
    WorkflowStatus,
)
from workers.jobs.workflow_durability import (
    DurableWorkflowEngine,
    LocalQueueAdapter,
    WorkflowReconciler,
    WorkflowStore,
)

router = APIRouter(prefix="/api/v1/workflow-durability", tags=["workflow-durability"])

_ENGINE: DurableWorkflowEngine | None = None
_RECONCILER = WorkflowReconciler()


def get_workflow_durability_engine() -> DurableWorkflowEngine:
    """Return the singleton durable workflow engine for the Control Plane."""
    global _ENGINE
    if _ENGINE is None:
        db_url = os.environ.get("ENVIOR_WORKFLOW_DURABILITY_DB_URL", "").strip()
        if not db_url:
            db_path = Path(tempfile.gettempdir()) / "envior_workflow_durability.sqlite3"
            db_url = f"sqlite:///{db_path.as_posix()}"
        store = WorkflowStore(db_url, mode=ExecutionMode.LOCAL)
        queue = LocalQueueAdapter(store)
        _ENGINE = DurableWorkflowEngine(store, queue)
    return _ENGINE


def reset_workflow_durability_engine(database_url: str | None = None) -> DurableWorkflowEngine:
    """Reset the Control Plane durable workflow engine (used in unit/API tests)."""
    global _ENGINE
    if _ENGINE is not None:
        _ENGINE.store.dispose()
    if database_url:
        store = WorkflowStore(database_url, mode=ExecutionMode.LOCAL)
        queue = LocalQueueAdapter(store)
        _ENGINE = DurableWorkflowEngine(store, queue)
        return _ENGINE
    _ENGINE = None
    return get_workflow_durability_engine()


@router.get("/ownership-rules")
def get_ownership_rules() -> dict[str, Any]:
    """Return canonical SQLite/RDS/SQS state ownership rules and reused L3 capabilities."""
    return {
        "reused_l3_capabilities": list(P9_02_REUSED_L3_CAPABILITIES),
        "ownership_rules": [rule.model_dump() for rule in DEFAULT_STATE_OWNERSHIP_RULES],
    }


@router.post("/workflows", status_code=status.HTTP_201_CREATED)
def submit_workflow(payload: SubmitWorkflowRequest) -> dict[str, Any]:
    """Idempotently submit a durable workflow contract."""
    engine = get_workflow_durability_engine()
    contract = DurableJobContract(
        name=payload.name,
        job_type=payload.job_type,
        target=payload.target,
        idempotency_key=payload.idempotency_key,
        steps=payload.steps,
        payload=payload.payload,
        retry_policy=RetryPolicy(max_attempts=payload.max_attempts),
    )
    record = engine.submit_workflow(contract)
    return record.model_dump(mode="json")


@router.get("/workflows")
def list_workflows(
    status_filter: WorkflowStatus | None = Query(default=None, alias="status"),
    mode: ExecutionMode | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    """List durable workflows with optional status and execution-mode filters."""
    engine = get_workflow_durability_engine()
    rows = engine.store.list_workflows(status=status_filter, mode=mode, limit=limit)
    return [r.model_dump(mode="json") for r in rows]


@router.get("/workflows/{workflow_id}")
def get_workflow(workflow_id: str) -> dict[str, Any]:
    """Inspect a durable workflow, its checkpoint, and hash-chained event history."""
    engine = get_workflow_durability_engine()
    record = engine.store.get_workflow(workflow_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    events = engine.store.get_events(workflow_id)
    return {
        "workflow": record.model_dump(mode="json"),
        "events": [e.model_dump(mode="json") for e in events],
        "event_chain_valid": engine.store.verify_event_chain(workflow_id),
    }


@router.post("/workflows/{workflow_id}/pause")
def pause_workflow(workflow_id: str, payload: PauseCancelRequest) -> dict[str, Any]:
    """Pause a QUEUED or RUNNING durable workflow."""
    engine = get_workflow_durability_engine()
    try:
        record = engine.pause_workflow(workflow_id, reason=payload.reason)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/workflows/{workflow_id}/resume")
def resume_workflow(workflow_id: str) -> dict[str, Any]:
    """Resume a PAUSED or retryable FAILED durable workflow."""
    engine = get_workflow_durability_engine()
    try:
        record = engine.resume_workflow(workflow_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/workflows/{workflow_id}/cancel")
def cancel_workflow(workflow_id: str, payload: PauseCancelRequest) -> dict[str, Any]:
    """Cancel a non-terminal durable workflow."""
    engine = get_workflow_durability_engine()
    try:
        record = engine.cancel_workflow(workflow_id, reason=payload.reason)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/recover")
def recover_workflows(payload: RecoverRequest) -> dict[str, Any]:
    """Recover RUNNING workflows interrupted by a worker restart."""
    engine = get_workflow_durability_engine()
    recovered = engine.recover_after_worker_restart(
        worker_id=payload.worker_id,
        force_expired_only=payload.force_expired_only,
    )
    return {
        "recovered_count": len(recovered),
        "workflows": [w.model_dump(mode="json") for w in recovered],
    }


@router.post("/reconcile")
def reconcile_state(payload: ReconcileRequest) -> dict[str, Any]:
    """Detect and explicitly resolve conflicts across SQLite, RDS, and SQS snapshots."""
    report = _RECONCILER.reconcile(
        sqlite_snapshots=payload.sqlite_snapshots,
        rds_snapshots=payload.rds_snapshots,
        sqs_snapshots=payload.sqs_snapshots,
        strategy=payload.strategy,
        dry_run=payload.dry_run,
    )
    return report.model_dump(mode="json")
