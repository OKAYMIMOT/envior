"""FastAPI Query API for the provenance-aware engineering knowledge graph (P2-03)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.common_models.knowledge_graph import (
    EdgeType,
    GraphEdge,
    GraphNode,
    NodeType,
    VerificationStatus,
)
from workers.intelligence.knowledge_graph import EngineeringKnowledgeGraph

router = APIRouter(prefix="/api/v1/knowledge-graph", tags=["knowledge-graph"])

_GRAPH = EngineeringKnowledgeGraph()


def get_knowledge_graph() -> EngineeringKnowledgeGraph:
    """Return the active in-process knowledge graph instance."""
    return _GRAPH


def reset_knowledge_graph() -> None:
    """Reset the in-process knowledge graph (used in tests)."""
    global _GRAPH
    _GRAPH = EngineeringKnowledgeGraph()


class UpstreamInvalidationRequest(BaseModel):
    repository_id: str = Field(min_length=1, max_length=128)
    new_commit_sha: str = Field(min_length=1, max_length=64)
    changed_node_ids: list[str] = Field(default_factory=list)
    invalidate: bool = False


@router.post("/nodes", status_code=status.HTTP_201_CREATED)
def upsert_graph_node(node: GraphNode) -> dict[str, Any]:
    saved = get_knowledge_graph().upsert_node(node)
    return saved.model_dump(mode="json")


@router.get("/nodes")
def list_graph_nodes(
    node_type: NodeType | None = Query(default=None),
    repository_id: str | None = Query(default=None),
    verification_status: VerificationStatus | None = Query(default=None),
    verified_only: bool = Query(default=False),
) -> list[dict[str, Any]]:
    nodes = get_knowledge_graph().query_nodes(
        node_type=node_type,
        repository_id=repository_id,
        verification_status=verification_status,
        verified_only=verified_only,
    )
    return [n.model_dump(mode="json") for n in nodes]


@router.post("/edges", status_code=status.HTTP_201_CREATED)
def add_graph_edge(edge: GraphEdge) -> dict[str, Any]:
    try:
        saved = get_knowledge_graph().add_edge(edge)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return saved.model_dump(mode="json")


@router.get("/edges")
def list_graph_edges(
    source_id: str | None = Query(default=None),
    target_id: str | None = Query(default=None),
    edge_type: EdgeType | None = Query(default=None),
    min_confidence: float = Query(default=0.0, ge=0.0, le=1.0),
    active_only: bool = Query(default=True),
    verified_only: bool = Query(default=False),
) -> list[dict[str, Any]]:
    edges = get_knowledge_graph().query_edges(
        source_id=source_id,
        target_id=target_id,
        edge_type=edge_type,
        min_confidence=min_confidence,
        active_only=active_only,
        verified_only=verified_only,
    )
    return [e.model_dump(mode="json") for e in edges]


@router.get("/provenance/{entity_id}")
def get_entity_provenance(entity_id: str) -> dict[str, Any]:
    try:
        return get_knowledge_graph().trace_provenance(entity_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/impact/{node_id}")
def get_change_impact(
    node_id: str,
    max_depth: int = Query(default=4, ge=1, le=16),
    include_stale: bool = Query(default=False),
    min_confidence: float = Query(default=0.0, ge=0.0, le=1.0),
) -> dict[str, Any]:
    try:
        report = get_knowledge_graph().traverse_impact(
            node_id,
            max_depth=max_depth,
            include_stale=include_stale,
            min_confidence=min_confidence,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.post("/invalidate")
def invalidate_upstream(payload: UpstreamInvalidationRequest) -> dict[str, Any]:
    return get_knowledge_graph().invalidate_upstream_change(
        repository_id=payload.repository_id,
        new_commit_sha=payload.new_commit_sha,
        changed_node_ids=payload.changed_node_ids,
        invalidate=payload.invalidate,
    )


@router.get("/conflicts")
def list_conflicts(node_id: str | None = Query(default=None)) -> list[dict[str, Any]]:
    edges = get_knowledge_graph().get_conflicts(node_id=node_id)
    return [e.model_dump(mode="json") for e in edges]


@router.get("/supersession/{node_id}")
def get_supersession(node_id: str) -> dict[str, Any]:
    try:
        chain = get_knowledge_graph().get_supersession_chain(node_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {"node_id": node_id, "chain": chain}


@router.get("/stats")
def get_graph_stats() -> dict[str, Any]:
    return get_knowledge_graph().stats()
