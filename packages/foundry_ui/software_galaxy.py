"""Software Galaxy graph models and query service for ENVIOR Foundry UI (PR 18.2)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class NodeKind(StrEnum):
    """Kinds of entities represented in the Software Galaxy graph."""

    REPOSITORY = "repository"
    SUBSYSTEM = "subsystem"
    COMPONENT = "component"
    CAPABILITY = "capability"
    DEPENDENCY = "dependency"


class EdgeKind(StrEnum):
    """Relationship types between Software Galaxy nodes."""

    CONTAINS = "contains"
    DEPENDS_ON = "depends_on"
    IMPLEMENTS = "implements"
    COMPATIBLE_WITH = "compatible_with"
    INTEGRATES_WITH = "integrates_with"


class GalaxyNode(BaseModel):
    """A node in the Software Galaxy interactive graph."""

    node_id: str
    label: str
    kind: NodeKind
    repository_id: str | None = None
    maturity: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GalaxyEdge(BaseModel):
    """A directed relationship edge between two Software Galaxy nodes."""

    edge_id: str
    source_id: str
    target_id: str
    kind: EdgeKind
    weight: float = 1.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class GalaxyGraph(BaseModel):
    """Serializable Software Galaxy graph snapshot with summary counts."""

    nodes: list[GalaxyNode] = Field(default_factory=list)
    edges: list[GalaxyEdge] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)


class SoftwareGalaxyService:
    """In-memory graph service for repositories, subsystems, components, and dependencies."""

    def __init__(self) -> None:
        self._nodes: dict[str, GalaxyNode] = {}
        self._edges: dict[str, GalaxyEdge] = {}

    def add_node(self, node: GalaxyNode) -> GalaxyNode:
        """Register or update a node in the Software Galaxy."""
        self._nodes[node.node_id] = node
        return node

    def add_edge(self, edge: GalaxyEdge) -> GalaxyEdge:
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
        kind: NodeKind | None = None,
        repository_id: str | None = None,
    ) -> GalaxyGraph:
        """Return a filtered Software Galaxy graph snapshot."""
        nodes = [
            node
            for node in self._nodes.values()
            if (kind is None or node.kind == kind)
            and (repository_id is None or node.repository_id == repository_id)
        ]
        node_ids = {node.node_id for node in nodes}
        edges = [
            edge
            for edge in self._edges.values()
            if edge.source_id in node_ids and edge.target_id in node_ids
        ]
        summary: dict[str, int] = {
            "total_nodes": len(nodes),
            "total_edges": len(edges),
        }
        for node_kind in NodeKind:
            summary[f"{node_kind.value}_count"] = sum(
                1 for node in nodes if node.kind == node_kind
            )
        return GalaxyGraph(nodes=nodes, edges=edges, summary=summary)

    def neighbors(
        self,
        node_id: str,
        *,
        edge_kind: EdgeKind | None = None,
    ) -> list[GalaxyNode]:
        """Return all adjacent nodes connected to node_id."""
        if node_id not in self._nodes:
            raise ValueError(f"Unknown node_id: {node_id}")
        neighbor_ids: set[str] = set()
        for edge in self._edges.values():
            if edge_kind is not None and edge.kind != edge_kind:
                continue
            if edge.source_id == node_id:
                neighbor_ids.add(edge.target_id)
            elif edge.target_id == node_id:
                neighbor_ids.add(edge.source_id)
        return [self._nodes[nid] for nid in sorted(neighbor_ids)]

    def find_dependencies(self, node_id: str) -> list[GalaxyNode]:
        """Return nodes that node_id directly depends on."""
        if node_id not in self._nodes:
            raise ValueError(f"Unknown node_id: {node_id}")
        target_ids = sorted(
            {
                edge.target_id
                for edge in self._edges.values()
                if edge.source_id == node_id and edge.kind == EdgeKind.DEPENDS_ON
            }
        )
        return [self._nodes[nid] for nid in target_ids]

    def find_dependents(self, node_id: str) -> list[GalaxyNode]:
        """Return nodes that directly depend on node_id."""
        if node_id not in self._nodes:
            raise ValueError(f"Unknown node_id: {node_id}")
        source_ids = sorted(
            {
                edge.source_id
                for edge in self._edges.values()
                if edge.target_id == node_id and edge.kind == EdgeKind.DEPENDS_ON
            }
        )
        return [self._nodes[nid] for nid in source_ids]
