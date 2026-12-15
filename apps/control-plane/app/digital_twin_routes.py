"""FastAPI Control Plane API routes for P10-01 Engineering Digital Twin."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.digital_twin import (
    L3_VERIFIED_CAPABILITIES,
    ChangeImpactRequest,
    CreateTwinRequest,
    MigrationPathRequest,
    RecordRuntimeObservationRequest,
    SyncArchitectureRequest,
    UpsertEdgeRequest,
    UpsertNodeRequest,
)
from workers.intelligence.digital_twin import (
    EngineeringDigitalTwinEngine,
    TwinConflictError,
    TwinNotFoundError,
    TwinValidationError,
)

router = APIRouter(
    prefix="/api/v1/digital-twin",
    tags=["digital-twin"],
)

_ENGINE = EngineeringDigitalTwinEngine()


def get_digital_twin_engine() -> EngineeringDigitalTwinEngine:
    """Return the active in-process EngineeringDigitalTwinEngine."""
    return _ENGINE


def reset_digital_twin_engine() -> EngineeringDigitalTwinEngine:
    """Reset the in-process EngineeringDigitalTwinEngine (used in tests)."""
    global _ENGINE
    _ENGINE = EngineeringDigitalTwinEngine()
    return _ENGINE


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P10-01."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_digital_twin(request: CreateTwinRequest) -> dict[str, Any]:
    """Create a live engineering digital twin for a project."""
    try:
        snapshot = get_digital_twin_engine().create_twin(request)
    except TwinConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return snapshot.model_dump(mode="json")


@router.get("/projects")
def list_digital_twins() -> list[dict[str, Any]]:
    """List all registered project digital twins."""
    return [t.model_dump(mode="json") for t in get_digital_twin_engine().list_twins()]


@router.get("/projects/{project_id}")
def get_digital_twin(
    project_id: str,
    as_of: datetime | None = Query(default=None),
) -> dict[str, Any]:
    """Retrieve the current snapshot of a project's engineering digital twin."""
    try:
        snapshot = get_digital_twin_engine().get_twin(project_id, as_of=as_of)
    except TwinNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return snapshot.model_dump(mode="json")


@router.post("/projects/{project_id}/nodes")
def upsert_twin_node(project_id: str, request: UpsertNodeRequest) -> dict[str, Any]:
    """Insert or continuously update a node in a project's digital twin."""
    try:
        node = get_digital_twin_engine().upsert_node(project_id, request)
    except TwinNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return node.model_dump(mode="json")


@router.post("/projects/{project_id}/edges")
def upsert_twin_edge(project_id: str, request: UpsertEdgeRequest) -> dict[str, Any]:
    """Insert or continuously update a directed relationship in a project's digital twin."""
    try:
        edge = get_digital_twin_engine().upsert_edge(project_id, request)
    except TwinNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except TwinValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return edge.model_dump(mode="json")


@router.post("/projects/{project_id}/sync-architecture")
def sync_twin_architecture(
    project_id: str, request: SyncArchitectureRequest
) -> dict[str, Any]:
    """Synchronize the digital twin from an architecture specification and evidence."""
    try:
        snapshot = get_digital_twin_engine().sync_from_architecture(project_id, request)
    except TwinNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return snapshot.model_dump(mode="json")


@router.post("/projects/{project_id}/observations")
def record_runtime_observation(
    project_id: str, request: RecordRuntimeObservationRequest
) -> dict[str, Any]:
    """Record live operational telemetry and refresh runtime evidence for a twin node."""
    try:
        node = get_digital_twin_engine().record_runtime_observation(project_id, request)
    except TwinNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return node.model_dump(mode="json")


@router.get("/projects/{project_id}/stale")
def get_stale_relationships(
    project_id: str,
    as_of: datetime | None = Query(default=None),
) -> dict[str, Any]:
    """Report all stale, expired, or unverified nodes and edges in the twin."""
    try:
        report = get_digital_twin_engine().get_stale_relationships(project_id, as_of=as_of)
    except TwinNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.post("/projects/{project_id}/impact")
def analyze_change_impact(
    project_id: str, request: ChangeImpactRequest
) -> dict[str, Any]:
    """Run a change-impact query identifying affected components, tests, and stale facts."""
    try:
        result = get_digital_twin_engine().analyze_change_impact(
            project_id,
            target_node_id=request.target_node_id,
            max_depth=request.max_depth,
            as_of=request.as_of,
        )
    except TwinNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.get("/projects/{project_id}/bottlenecks")
def identify_bottlenecks(
    project_id: str,
    top_n: int = Query(default=5, ge=1, le=50),
) -> dict[str, Any]:
    """Rank services and components by operational bottleneck pressure."""
    try:
        result = get_digital_twin_engine().identify_bottlenecks(project_id, top_n=top_n)
    except TwinNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.post("/projects/{project_id}/migration-path")
def plan_safest_migration(
    project_id: str, request: MigrationPathRequest
) -> dict[str, Any]:
    """Compute a dependency-ordered safe migration path with test gates and rollback checkpoints."""
    try:
        result = get_digital_twin_engine().plan_safest_migration(
            project_id,
            target_node_ids=request.target_node_ids,
            as_of=request.as_of,
        )
    except TwinNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return result.model_dump(mode="json")
