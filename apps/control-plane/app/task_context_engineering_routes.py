"""LM-09 — Task-Specific Context Engineering FastAPI routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from packages.common_models.task_context_engineering import (
    AuthorizedContextSource,
    ContextEvaluationSummary,
    ContextOutcomeRequest,
    ContextQualityMetrics,
    TaskContextPackage,
    TaskContextRequest,
)
from workers.intelligence.task_context_engineering import TaskContextEngineeringService

router = APIRouter(prefix="/api/v1/task-context", tags=["task-context-engineering"])

_service: TaskContextEngineeringService | None = None


def get_task_context_service() -> TaskContextEngineeringService:
    global _service
    if _service is None:
        _service = TaskContextEngineeringService()
    return _service


def set_task_context_service(service: TaskContextEngineeringService | None) -> None:
    global _service
    _service = service


@router.post("/sources", response_model=list[AuthorizedContextSource])
def register_task_context_sources(
    sources: list[AuthorizedContextSource],
) -> list[AuthorizedContextSource]:
    return get_task_context_service().register_sources(sources)


@router.get("/sources/{source_id}", response_model=AuthorizedContextSource)
def get_original_task_context_source(source_id: str) -> AuthorizedContextSource:
    source = get_task_context_service().get_original_source(source_id)
    if source is None:
        raise HTTPException(
            status_code=404, detail=f"Authoritative source '{source_id}' not found"
        )
    return source


@router.post("/assemble", response_model=TaskContextPackage)
def assemble_task_context(request: TaskContextRequest) -> TaskContextPackage:
    return get_task_context_service().assemble(request)


@router.get("/packages", response_model=list[TaskContextPackage])
def list_task_context_packages(
    task_id: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
) -> list[TaskContextPackage]:
    return get_task_context_service().list_packages(
        task_id=task_id, project_id=project_id
    )


@router.get("/packages/{package_id}", response_model=TaskContextPackage)
def get_task_context_package(package_id: str) -> TaskContextPackage:
    pkg = get_task_context_service().get_package(package_id)
    if pkg is None:
        raise HTTPException(
            status_code=404, detail=f"Context package '{package_id}' not found"
        )
    return pkg


@router.post("/packages/{package_id}/evaluate", response_model=ContextEvaluationSummary)
def evaluate_task_context_package(
    package_id: str,
    outcome: ContextOutcomeRequest,
) -> ContextEvaluationSummary:
    try:
        return get_task_context_service().evaluate_package(package_id, outcome)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/metrics", response_model=ContextQualityMetrics)
def get_task_context_metrics() -> ContextQualityMetrics:
    return get_task_context_service().get_metrics()
