"""FastAPI router for ENVIOR Command Center & Discovery Workspace (PR 5.0)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from packages.command_orchestration.command_center import (
    CommandResolution,
    DiagnosticsReport,
    DiscoveryFindingRecord,
    build_command_center_service,
    get_diagnostics_report,
    resolve_command_input,
)
from packages.command_orchestration.lifecycle import JobState
from packages.command_orchestration.registry import CommandValidationError
from packages.common_models.rbac import Role

router = APIRouter(tags=["command-center", "discovery"])

_registry, _service, _discovery_store = build_command_center_service()


class ResolveRequest(BaseModel):
    input: str
    project_id: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


class ExecuteRequest(BaseModel):
    command: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    project_id: str | None = None
    actor_id: str = "operator-ui"
    role: str = "owner"
    idempotency_key: str | None = None


class JobControlRequest(BaseModel):
    actor_id: str = "operator-ui"
    role: str = "owner"


def _parse_role(role: str) -> Role:
    try:
        return Role(role)
    except ValueError:
        return list(Role)[0]


@router.get("/api/v1/command-center/commands")
def list_commands(category: str | None = None) -> dict[str, Any]:
    cmds = _registry.list_commands(category=category)
    return {
        "commands": [
            {
                "name": c.name,
                "description": c.description,
                "category": c.category,
                "execution_class": c.execution_class.value,
                "requires_approval": c.requires_approval(),
                "input_schema": c.input_schema,
            }
            for c in cmds
        ]
    }


@router.post("/api/v1/command-center/resolve", response_model=CommandResolution)
def resolve_command(req: ResolveRequest) -> CommandResolution:
    return resolve_command_input(
        _registry,
        raw_input=req.input,
        project_id=req.project_id,
        parameters=req.parameters,
    )


@router.post("/api/v1/command-center/execute")
def execute_command(req: ExecuteRequest) -> dict[str, Any]:
    params = dict(req.parameters)
    if req.project_id and "project_id" not in params:
        cmd = _registry.get(req.command)
        if "project_id" in (cmd.input_schema or {}).get("properties", {}):
            params["project_id"] = req.project_id
    try:
        job = _service.submit_command(
            command_name=req.command,
            params=params,
            requester=req.actor_id,
            role=_parse_role(req.role),
            idempotency_key=req.idempotency_key,
        )
    except CommandValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"job": job.model_dump(mode="json")}


@router.get("/api/v1/command-center/jobs")
def list_jobs() -> dict[str, Any]:
    jobs = list(_service._jobs.values())  # noqa: SLF001
    return {"jobs": [j.model_dump(mode="json") for j in jobs]}


@router.post("/api/v1/command-center/jobs/{job_id}/approve")
def approve_job(job_id: str, req: JobControlRequest) -> dict[str, Any]:
    try:
        job = _service.approve_job(
            job_id, approver=req.actor_id, approver_role=_parse_role(req.role), approved=True
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job": job.model_dump(mode="json")}


@router.post("/api/v1/command-center/jobs/{job_id}/pause")
def pause_job(job_id: str, req: JobControlRequest) -> dict[str, Any]:
    try:
        job = _service.transition_job(job_id, JobState.PAUSED, actor=req.actor_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job": job.model_dump(mode="json")}


@router.post("/api/v1/command-center/jobs/{job_id}/resume")
def resume_job(job_id: str, req: JobControlRequest) -> dict[str, Any]:
    try:
        job = _service.transition_job(job_id, JobState.RUNNING, actor=req.actor_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job": job.model_dump(mode="json")}


@router.post("/api/v1/command-center/jobs/{job_id}/cancel")
def cancel_job(job_id: str, req: JobControlRequest) -> dict[str, Any]:
    try:
        job = _service.transition_job(job_id, JobState.CANCELLED, actor=req.actor_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job": job.model_dump(mode="json")}


@router.get("/api/v1/command-center/diagnostics", response_model=DiagnosticsReport)
def diagnostics() -> DiagnosticsReport:
    return get_diagnostics_report()


@router.get("/api/v1/discovery/workspace")
def get_discovery_workspace(project_id: str | None = None) -> dict[str, Any]:
    findings = _discovery_store.list_findings(project_id=project_id)
    return {
        "findings": [f.model_dump(mode="json") for f in findings],
        "count": len(findings),
    }


@router.post("/api/v1/discovery/findings")
def create_discovery_finding(record: DiscoveryFindingRecord) -> dict[str, Any]:
    saved = _discovery_store.add_finding(record)
    return {"finding": saved.model_dump(mode="json")}
