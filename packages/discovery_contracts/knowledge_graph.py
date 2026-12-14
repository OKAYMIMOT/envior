"""Knowledge graph contracts and deterministic query engine (PR 1.5)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.discovery_contracts.models import VersionedResearchModel, _new_id, _utcnow


class EntityKind(StrEnum):
    """Canonical entity kinds represented in the Discovery knowledge graph."""

    SOURCE = "source"
    CLAIM = "claim"
    PROBLEM = "problem"
    WORKFLOW = "workflow"
    MECHANISM = "mechanism"
    RESOURCE = "resource"
    OPPORTUNITY = "opportunity"
    INTERVENTION = "intervention"


class RelationType(StrEnum):
    """Canonical directed relationship types between knowledge graph entities."""

    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    DERIVED_FROM = "derived_from"
    CAUSES = "causes"
    MITIGATES = "mitigates"
    REQUIRES = "requires"
    ENABLES = "enables"
    ADDRESSES = "addresses"
    PART_OF = "part_of"
    RELATED_TO = "related_to"


class EdgeProvenance(BaseModel):
    """Provenance metadata required on every knowledge graph edge."""

    source_id: str = Field(min_length=1)
    evidence_id: str | None = None
    recorded_by: str = Field(min_length=1)
    recorded_at: datetime = Field(default_factory=_utcnow)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class EdgeScope(BaseModel):
    """Applicability scope for a knowledge graph edge."""

    domain: str = Field(default="global", min_length=1)
    jurisdiction: str | None = None
    timeframe: str | None = None
    conditions: list[str] = Field(default_factory=list)


class GraphNode(VersionedResearchModel):
    """A node representing a canonical research entity."""

    id: str = Field(default_factory=_new_id)
    kind: EntityKind
    entity_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(VersionedResearchModel):
    """A directed, provenance-backed, scoped relationship between two nodes."""

    id: str = Field(default_factory=_new_id)
    source_node_id: str = Field(min_length=1)
    target_node_id: str = Field(min_length=1)
    relation: RelationType
    provenance: EdgeProvenance
    scope: EdgeScope = Field(default_factory=EdgeScope)


class KnowledgeGraph:
    """In-memory deterministic knowledge graph with provenance and scope enforcement."""

    def __init__(self) -> None:
        self._nodes: dict[str, GraphNode] = {}
        self._edges: dict[str, GraphEdge] = {}

    def add_node(self, node: GraphNode) -> GraphNode:
        """Add a node to the graph; raises ValueError if node.id already exists."""
        if node.id in self._nodes:
            raise ValueError(f"Duplicate node id: {node.id!r}")
        self._nodes[node.id] = node
        return node

    def get_node(self, node_id: str) -> GraphNode | None:
        """Return a node by id, or None if not found."""
        return self._nodes.get(node_id)

    def add_edge(self, edge: GraphEdge) -> GraphEdge:
        """Add a directed edge; requires both endpoint nodes to exist."""
        if edge.source_node_id not in self._nodes:
            raise KeyError(f"Unknown source_node_id: {edge.source_node_id!r}")
        if edge.target_node_id not in self._nodes:
            raise KeyError(f"Unknown target_node_id: {edge.target_node_id!r}")
        if edge.id in self._edges:
            raise ValueError(f"Duplicate edge id: {edge.id!r}")
        self._edges[edge.id] = edge
        return edge

    def query_nodes(self, kind: EntityKind | None = None) -> list[GraphNode]:
        """Return nodes deterministically sorted by (kind, entity_id, id)."""
        nodes = [n for n in self._nodes.values() if kind is None or n.kind == kind]
        return sorted(nodes, key=lambda n: (n.kind.value, n.entity_id, n.id))

    def query_edges(
        self,
        source_node_id: str | None = None,
        target_node_id: str | None = None,
        relation: RelationType | None = None,
        domain: str | None = None,
    ) -> list[GraphEdge]:
        """Return edges matching filters, deterministically sorted."""
        edges = [
            e
            for e in self._edges.values()
            if (source_node_id is None or e.source_node_id == source_node_id)
            and (target_node_id is None or e.target_node_id == target_node_id)
            and (relation is None or e.relation == relation)
            and (domain is None or e.scope.domain == domain)
        ]
        return sorted(
            edges,
            key=lambda e: (e.source_node_id, e.target_node_id, e.relation.value, e.id),
        )

    def neighbors(
        self,
        node_id: str,
        direction: str = "outgoing",
        relation: RelationType | None = None,
    ) -> list[GraphNode]:
        """Return deterministic sorted neighbor nodes for node_id."""
        if direction not in {"outgoing", "incoming", "both"}:
            raise ValueError(
                f"Invalid direction {direction!r}; expected outgoing, incoming, or both"
            )
        if node_id not in self._nodes:
            raise KeyError(f"Unknown node_id: {node_id!r}")

        neighbor_ids: set[str] = set()
        for edge in self._edges.values():
            if relation is not None and edge.relation != relation:
                continue
            if direction in {"outgoing", "both"} and edge.source_node_id == node_id:
                neighbor_ids.add(edge.target_node_id)
            if direction in {"incoming", "both"} and edge.target_node_id == node_id:
                neighbor_ids.add(edge.source_node_id)

        nodes = [self._nodes[nid] for nid in neighbor_ids]
        return sorted(nodes, key=lambda n: (n.kind.value, n.entity_id, n.id))
