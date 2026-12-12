"""Knowledge graph API routes for Discovery Core (PR 1.9)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.discovery_core.knowledge_graph import (
    EvidenceRef,
    KnowledgeEdge,
    KnowledgeGraphStore,
    KnowledgeNode,
    NodeType,
    RelationshipType,
    TraversalResult,
)


class UpsertNodeRequest(BaseModel):
    node_id: str | None = None
    node_type: NodeType
    label: str = Field(..., min_length=1)
    canonical_key: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    tenant_id: str = "default"


class AddEdgeRequest(BaseModel):
    edge_id: str | None = None
    source_node_id: str = Field(..., min_length=1)
    target_node_id: str = Field(..., min_length=1)
    relationship_type: RelationshipType
    evidence: list[EvidenceRef] = Field(..., min_length=1)
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    tenant_id: str = "default"


class SupersedeEdgeRequest(BaseModel):
    new_edge_id: str = Field(..., min_length=1)
    valid_to: datetime | None = None


class ContradictEdgeRequest(BaseModel):
    contradicting_edge_id: str = Field(..., min_length=1)


def build_knowledge_graph_router(store: KnowledgeGraphStore) -> APIRouter:
    """Create the /api/v1/knowledge-graph router."""
    router = APIRouter(prefix="/api/v1/knowledge-graph", tags=["knowledge-graph"])

    @router.post("/nodes", response_model=KnowledgeNode, status_code=status.HTTP_201_CREATED)
    def upsert_node(payload: UpsertNodeRequest) -> KnowledgeNode:
        return store.upsert_node(
            node_id=payload.node_id,
            node_type=payload.node_type,
            label=payload.label,
            canonical_key=payload.canonical_key,
            properties=payload.properties,
            tenant_id=payload.tenant_id,
        )

    @router.get("/nodes", response_model=list[KnowledgeNode])
    def list_nodes(
        node_type: NodeType | None = None,
        tenant_id: str | None = None,
    ) -> list[KnowledgeNode]:
        return store.list_nodes(node_type=node_type, tenant_id=tenant_id)

    @router.get("/nodes/{node_id}", response_model=KnowledgeNode)
    def get_node(node_id: str) -> KnowledgeNode:
        node = store.get_node(node_id)
        if node is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
        return node

    @router.post("/edges", response_model=KnowledgeEdge, status_code=status.HTTP_201_CREATED)
    def add_edge(payload: AddEdgeRequest) -> KnowledgeEdge:
        try:
            return store.add_edge(
                edge_id=payload.edge_id,
                source_node_id=payload.source_node_id,
                target_node_id=payload.target_node_id,
                relationship_type=payload.relationship_type,
                evidence=payload.evidence,
                valid_from=payload.valid_from,
                valid_to=payload.valid_to,
                properties=payload.properties,
                tenant_id=payload.tenant_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @router.post("/edges/{edge_id}/supersede", response_model=KnowledgeEdge)
    def supersede_edge(edge_id: str, payload: SupersedeEdgeRequest) -> KnowledgeEdge:
        try:
            return store.supersede_edge(
                edge_id,
                payload.new_edge_id,
                valid_to=payload.valid_to,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post("/edges/{edge_id}/contradict", response_model=KnowledgeEdge)
    def contradict_edge(edge_id: str, payload: ContradictEdgeRequest) -> KnowledgeEdge:
        try:
            return store.mark_contradiction(edge_id, payload.contradicting_edge_id)
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get("/traverse/{start_node_id}", response_model=TraversalResult)
    def traverse(
        start_node_id: str,
        max_depth: int = Query(default=2, ge=1, le=10),
        include_superseded: bool = False,
        include_contradicted: bool = True,
    ) -> TraversalResult:
        try:
            return store.traverse(
                start_node_id,
                max_depth=max_depth,
                include_superseded=include_superseded,
                include_contradicted=include_contradicted,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return router
