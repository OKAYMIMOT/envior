"""PR IA-11 — Context Retrieval and Assembly Engine FastAPI routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from packages.common_models.context_assembly_engine import (
    ContextAssemblyPackage,
    ContextAssemblyRequest,
    ContextEvaluationReport,
    ContextEvaluationRequest,
    ContextSourceRecord,
)
from workers.intelligence.context_assembly_engine import ContextAssemblyEngine

router = APIRouter(prefix="/api/v1/context-engine", tags=["context-assembly-engine"])

_engine: ContextAssemblyEngine | None = None


def get_context_assembly_engine() -> ContextAssemblyEngine:
    global _engine
    if _engine is None:
        _engine = ContextAssemblyEngine()
    return _engine


def set_context_assembly_engine(engine: ContextAssemblyEngine | None) -> None:
    global _engine
    _engine = engine


@router.post("/records", response_model=list[ContextSourceRecord])
def register_context_records(records: list[ContextSourceRecord]) -> list[ContextSourceRecord]:
    engine = get_context_assembly_engine()
    return engine.register_records(records)


@router.get("/records/{record_id}", response_model=ContextSourceRecord)
def get_original_context_record(record_id: str) -> ContextSourceRecord:
    engine = get_context_assembly_engine()
    record = engine.get_original_record(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Original record '{record_id}' not found")
    return record


@router.post("/assemble", response_model=ContextAssemblyPackage)
def assemble_context_package(request: ContextAssemblyRequest) -> ContextAssemblyPackage:
    engine = get_context_assembly_engine()
    return engine.assemble(request)


@router.get("/packages", response_model=list[ContextAssemblyPackage])
def list_context_packages(
    task_id: str | None = Query(default=None),
) -> list[ContextAssemblyPackage]:
    engine = get_context_assembly_engine()
    return engine.list_packages(task_id=task_id)


@router.get("/packages/{package_id}", response_model=ContextAssemblyPackage)
def get_context_package(package_id: str) -> ContextAssemblyPackage:
    engine = get_context_assembly_engine()
    pkg = engine.get_package(package_id)
    if pkg is None:
        raise HTTPException(status_code=404, detail=f"Context package '{package_id}' not found")
    return pkg


@router.post("/packages/{package_id}/evaluate", response_model=ContextEvaluationReport)
def evaluate_context_package(
    package_id: str,
    request: ContextEvaluationRequest,
) -> ContextEvaluationReport:
    engine = get_context_assembly_engine()
    pkg = engine.get_package(package_id)
    if pkg is None:
        raise HTTPException(status_code=404, detail=f"Context package '{package_id}' not found")
    return engine.evaluate_package(
        pkg,
        expected_record_ids=request.expected_record_ids,
        forbidden_record_ids=request.forbidden_record_ids,
    )
