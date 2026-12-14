"""Unified Command & Job Orchestration API routes (PR 4.0)."""

from __future__ import annotations

from typing import Annotated, Any

from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.command_orchestration import (
    CommandOrchestrator,
    CommandValidationError,
    InvalidStateTransitionError,
)
from packages.common_models.rbac import Permission, Role

router = APIRouter(prefix="/api/v1/commands", tags=["commands"])

_orchestrator = CommandOrchestrator()


def get_orchestrator() -> CommandOrchestrator:
    return _orchestrator


class CommandExecuteRequest(BaseModel):
    command_name: str = Field(min_length=2, max_length=128)
    command_version: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    requester: str = Field(default="anonymous", max_length=128)
    client_source: str = Field(default="api", max_length=32)
    idempotency_key: str | None = Field(default=None, max_length=128)
    correlation_id: str | None = Field(default=None, max_length=128)
    trace_id: str | None = Field(default=None, max_length=128)
    input_refs: list[str] = Field(default_factory=list)


class JobApprovalRequest(BaseModel):
    approver: str = Field(min_length=1, max_length=128)
    approved: bool
    reason: str = Field(default="", max_length=512)


ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
DeployRole = Annotated[Role, Depends(require_permission(Permission.ENV_DEPLOY))]


@router.get("")
def list_commands(
    _role: ReadRole,
    category: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List all registered commands in the authoritative registry."""
    return [
        c.model_dump(mode="json") for c in _orchestrator.registry.list_commands(category=category)
    ]


@router.post("/execute", status_code=status.HTTP_201_CREATED)
def execute_command(
    payload: CommandExecuteRequest,
    role: ReadRole,
) -> dict[str, Any]:
    """Submit a typed command to the unified job orchestrator."""
    try:
        job = _orchestrator.submit_command(
            command_name=payload.command_name,
            command_version=payload.command_version,
            params=payload.params,
            requester=payload.requester,
            role=role,
            client_source=payload.client_source,
            idempotency_key=payload.idempotency_key,
            correlation_id=payload.correlation_id,
            trace_id=payload.trace_id,
            input_refs=payload.input_refs,
        )
        return job.model_dump(mode="json")
    except CommandValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.get("/jobs/{job_id}")
def get_orchestrated_job(job_id: str, _role: ReadRole) -> dict[str, Any]:
    try:
        return _orchestrator.get_job(job_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/jobs/{job_id}/approve")
def approve_orchestrated_job(
    job_id: str,
    payload: JobApprovalRequest,
    role: DeployRole,
) -> dict[str, Any]:
    try:
        job = _orchestrator.approve_job(
            job_id=job_id,
            approver=payload.approver,
            approver_role=role,
            approved=payload.approved,
            reason=payload.reason,
        )
        return job.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/jobs/{job_id}/cancel")
def cancel_orchestrated_job(
    job_id: str,
    _role: ReadRole,
    actor: str = Query(default="api-user"),
) -> dict[str, Any]:
    try:
        job = _orchestrator.cancel_job(job_id=job_id, actor=actor)
        return job.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/jobs/{job_id}/events")
def list_job_events(
    job_id: str,
    _role: ReadRole,
    after_seq: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    try:
        return [
            e.model_dump(mode="json")
            for e in _orchestrator.list_events(job_id, after_seq=after_seq)
        ]
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
