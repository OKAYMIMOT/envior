"""Discovery Map graph models and query service for ENVIOR Discovery UI (PR 19.2)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class DiscoveryNodeKind(StrEnum):
    """Kinds of entities represented in the Discovery Map graph."""

    PROBLEM = "problem"
    CLAIM = "claim"
    WORKFLOW = "workflow"
    MECHANISM = "mechanism"
    RESOURCE = "resource"
    INTERVENTION = "intervention"
    SYSTEM = "system"
    CAUSE = "cause"


class DiscoveryEdgeKind(StrEnum):
    """Relationship types between Discovery Map nodes."""

    CAUSES = "causes"
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    APPLIES_TO = "applies_to"
    MITIGATES = "mitigates"
    USES_RESOURCE = "uses_resource"
    PART_OF = "part_of"
    TRANSFERS_TO = "transfers_to"


class DiscoveryNode(BaseModel):
    """A node in the Discovery Map interactive graph."""

    node_id: str
    label: str
    kind: DiscoveryNodeKind
    domain: str | None = None
    confidence: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DiscoveryEdge(BaseModel):
    """A directed relationship edge between two Discovery Map nodes."""

    edge_id: str
    source_id: str
    target_id: str
    kind: DiscoveryEdgeKind
    weight: float = 1.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class DiscoveryMapGraph(BaseModel):
    """Serializable Discovery Map graph snapshot with summary counts."""

    nodes: list[DiscoveryNode] = Field(default_factory=list)
    edges: list[DiscoveryEdge] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)


class DiscoveryMapService:
    """In-memory graph service for Discovery Map entities and relationships."""

    def __init__(self) -> None:
        self._nodes: dict[str, DiscoveryNode] = {}
        self._edges: dict[str, DiscoveryEdge] = {}

    def add_node(self, node: DiscoveryNode) -> DiscoveryNode:
        """Register or update a node in the Discovery Map."""
        self._nodes[node.node_id] = node
        return node

    def add_edge(self, edge: DiscoveryEdge) -> DiscoveryEdge:
        """Register a directed relationship between two existing nodes."""
        if edge.source_id not in self._nodes:
            raise ValueError(f"Unknown source_id: {edge.source_id}")
        if edge.target_id not in self._nodes:
            raise ValueError(f"Unknown target_id: {edge.target_id}")
        self._edges[edge.edge_id] = edge
        return edge

    def get_graph(
        self,
        *,
        kind: DiscoveryNodeKind | None = None,
        domain: str | None = None,
    ) -> DiscoveryMapGraph:
        """Return a filtered Discovery Map graph snapshot."""
        nodes = [
            node
            for node in self._nodes.values()
            if (kind is None or node.kind == kind)
            and (domain is None or node.domain == domain)
        ]
        node_ids = {node.node_id for node in nodes}
        edges = [
            edge
            for edge in self._edges.values()
            if edge.source_id in node_ids and edge.target_id in node_ids
        ]
        return DiscoveryMapGraph(
            nodes=nodes,
            edges=edges,
            summary=self._build_summary(nodes, edges),
        )

    def get_neighbors(
        self,
        node_id: str,
        *,
        edge_kind: DiscoveryEdgeKind | None = None,
    ) -> DiscoveryMapGraph:
        """Return the ego subgraph for a node and its directly connected neighbors."""
        if node_id not in self._nodes:
            raise ValueError(f"Unknown node_id: {node_id}")

        edges = [
            edge
            for edge in self._edges.values()
            if (edge.source_id == node_id or edge.target_id == node_id)
            and (edge_kind is None or edge.kind == edge_kind)
        ]
        neighbor_ids = {node_id}
        for edge in edges:
            neighbor_ids.add(edge.source_id)
            neighbor_ids.add(edge.target_id)

        nodes = [self._nodes[nid] for nid in neighbor_ids if nid in self._nodes]
        return DiscoveryMapGraph(
            nodes=nodes,
            edges=edges,
            summary=self._build_summary(nodes, edges),
        )

    @staticmethod
    def _build_summary(
        nodes: list[DiscoveryNode],
        edges: list[DiscoveryEdge],
    ) -> dict[str, int]:
        summary: dict[str, int] = {
            "total_nodes": len(nodes),
            "total_edges": len(edges),
        }
        for kind in DiscoveryNodeKind:
            summary[kind.value] = sum(1 for node in nodes if node.kind == kind)
        return summary
