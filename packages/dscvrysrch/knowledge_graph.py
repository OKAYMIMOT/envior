"""Research knowledge graph for DscvrySrch (PR 1.9).

Implements a relational-style in-memory representation of entities, concepts,
claims, and evidence-backed relationships with provenance, temporal validity,
contradiction tracking, and supersession.
"""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

NodeType = Literal["entity", "concept", "claim"]
RelationshipType = Literal[
    "supports",
    "contradicts",
    "supersedes",
    "relates_to",
    "derived_from",
    "part_of",
    "causes",
]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EvidenceRef(BaseModel):
    """Provenance reference backing a knowledge graph edge."""

    evidence_id: str = Field(..., min_length=1)
    source_id: str | None = None
    artifact_id: str | None = None
    excerpt: str | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class KnowledgeNode(BaseModel):
    """A node in the research knowledge graph (entity, concept, or claim)."""

    node_id: str = Field(default_factory=lambda: f"node_{uuid4().hex[:12]}")
    node_type: NodeType
    label: str = Field(..., min_length=1)
    canonical_key: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    tenant_id: str = "default"
    created_at: datetime = Field(default_factory=_utc_now)
    updated_at: datetime = Field(default_factory=_utc_now)


class KnowledgeEdge(BaseModel):
    """An evidence-backed directed relationship between two knowledge nodes."""

    edge_id: str = Field(default_factory=lambda: f"edge_{uuid4().hex[:12]}")
    source_node_id: str = Field(..., min_length=1)
    target_node_id: str = Field(..., min_length=1)
    relationship_type: RelationshipType
    evidence: list[EvidenceRef] = Field(..., min_length=1)
    valid_from: datetime = Field(default_factory=_utc_now)
    valid_to: datetime | None = None
    superseded_by_edge_id: str | None = None
    contradicted_by_edge_ids: list[str] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)
    tenant_id: str = "default"
    created_at: datetime = Field(default_factory=_utc_now)


class TraversalPathStep(BaseModel):
    """A single hop in a graph traversal."""

    from_node_id: str
    to_node_id: str
    edge: KnowledgeEdge


class TraversalResult(BaseModel):
    """Result of traversing the knowledge graph from a starting node."""

    start_node_id: str
    nodes: list[KnowledgeNode]
    edges: list[KnowledgeEdge]
    paths: list[list[TraversalPathStep]]


class KnowledgeGraphStore:
    """Relational-style store for research knowledge graph nodes and edges."""

    def __init__(self) -> None:
        self._nodes: dict[str, KnowledgeNode] = {}
        self._edges: dict[str, KnowledgeEdge] = {}
        self._outgoing: dict[str, list[str]] = {}
        self._incoming: dict[str, list[str]] = {}

    def upsert_node(
        self,
        *,
        node_type: NodeType,
        label: str,
        canonical_key: str | None = None,
        properties: dict[str, Any] | None = None,
        tenant_id: str = "default",
        node_id: str | None = None,
    ) -> KnowledgeNode:
        """Create or update a knowledge node."""
        now = _utc_now()
        if node_id and node_id in self._nodes:
            existing = self._nodes[node_id]
            updated = existing.model_copy(
                update={
                    "node_type": node_type,
                    "label": label,
                    "canonical_key": canonical_key or existing.canonical_key,
                    "properties": {**existing.properties, **(properties or {})},
                    "updated_at": now,
                }
            )
            self._nodes[node_id] = updated
            return updated

        node = KnowledgeNode(
            node_id=node_id or f"node_{uuid4().hex[:12]}",
            node_type=node_type,
            label=label,
            canonical_key=canonical_key,
            properties=properties or {},
            tenant_id=tenant_id,
            created_at=now,
            updated_at=now,
        )
        self._nodes[node.node_id] = node
        self._outgoing.setdefault(node.node_id, [])
        self._incoming.setdefault(node.node_id, [])
        return node

    def get_node(self, node_id: str) -> KnowledgeNode | None:
        return self._nodes.get(node_id)

    def list_nodes(
        self,
        *,
        node_type: NodeType | None = None,
        tenant_id: str | None = None,
    ) -> list[KnowledgeNode]:
        results = list(self._nodes.values())
        if node_type is not None:
            results = [n for n in results if n.node_type == node_type]
        if tenant_id is not None:
            results = [n for n in results if n.tenant_id == tenant_id]
        return results

    def add_edge(
        self,
        *,
        source_node_id: str,
        target_node_id: str,
        relationship_type: RelationshipType,
        evidence: list[EvidenceRef],
        valid_from: datetime | None = None,
        valid_to: datetime | None = None,
        properties: dict[str, Any] | None = None,
        tenant_id: str = "default",
        edge_id: str | None = None,
    ) -> KnowledgeEdge:
        """Add an evidence-backed edge between two existing nodes."""
        if source_node_id not in self._nodes:
            raise KeyError(f"Source node not found: {source_node_id}")
        if target_node_id not in self._nodes:
            raise KeyError(f"Target node not found: {target_node_id}")
        if not evidence:
            raise ValueError(
                "Every knowledge graph edge must include at least one evidence reference."
            )

        edge = KnowledgeEdge(
            edge_id=edge_id or f"edge_{uuid4().hex[:12]}",
            source_node_id=source_node_id,
            target_node_id=target_node_id,
            relationship_type=relationship_type,
            evidence=evidence,
            valid_from=valid_from or _utc_now(),
            valid_to=valid_to,
            properties=properties or {},
            tenant_id=tenant_id,
        )
        self._edges[edge.edge_id] = edge
        self._outgoing.setdefault(source_node_id, []).append(edge.edge_id)
        self._incoming.setdefault(target_node_id, []).append(edge.edge_id)
        return edge

    def get_edge(self, edge_id: str) -> KnowledgeEdge | None:
        return self._edges.get(edge_id)

    def supersede_edge(
        self,
        old_edge_id: str,
        new_edge_id: str,
        *,
        valid_to: datetime | None = None,
    ) -> KnowledgeEdge:
        """Mark an existing edge as superseded by a newer edge."""
        old_edge = self._edges.get(old_edge_id)
        if old_edge is None:
            raise KeyError(f"Edge not found: {old_edge_id}")
        if new_edge_id not in self._edges:
            raise KeyError(f"Superseding edge not found: {new_edge_id}")

        updated = old_edge.model_copy(
            update={
                "superseded_by_edge_id": new_edge_id,
                "valid_to": valid_to or old_edge.valid_to or _utc_now(),
            }
        )
        self._edges[old_edge_id] = updated
        return updated

    def mark_contradiction(self, edge_id: str, contradicting_edge_id: str) -> KnowledgeEdge:
        """Record that an edge is contradicted by another edge."""
        edge = self._edges.get(edge_id)
        if edge is None:
            raise KeyError(f"Edge not found: {edge_id}")
        if contradicting_edge_id not in self._edges:
            raise KeyError(f"Contradicting edge not found: {contradicting_edge_id}")

        if contradicting_edge_id not in edge.contradicted_by_edge_ids:
            updated = edge.model_copy(
                update={
                    "contradicted_by_edge_ids": [
                        *edge.contradicted_by_edge_ids,
                        contradicting_edge_id,
                    ]
                }
            )
            self._edges[edge_id] = updated
            return updated
        return edge

    @staticmethod
    def _is_temporally_valid(edge: KnowledgeEdge, at_time: datetime | None) -> bool:
        if at_time is None:
            return True
        if edge.valid_from > at_time:
            return False
        return not (edge.valid_to is not None and edge.valid_to <= at_time)

    def traverse(
        self,
        start_node_id: str,
        *,
        max_depth: int = 2,
        relationship_types: set[RelationshipType] | None = None,
        at_time: datetime | None = None,
        include_superseded: bool = False,
        include_contradicted: bool = True,
    ) -> TraversalResult:
        """Traverse outgoing relationships from start_node_id up to max_depth."""
        start_node = self._nodes.get(start_node_id)
        if start_node is None:
            raise KeyError(f"Start node not found: {start_node_id}")

        visited_nodes: dict[str, KnowledgeNode] = {start_node_id: start_node}
        collected_edges: dict[str, KnowledgeEdge] = {}
        paths: list[list[TraversalPathStep]] = []

        queue: deque[tuple[str, int, list[TraversalPathStep]]] = deque([(start_node_id, 0, [])])

        while queue:
            current_id, depth, current_path = queue.popleft()
            if depth >= max_depth:
                continue

            for edge_id in self._outgoing.get(current_id, []):
                edge = self._edges[edge_id]
                if relationship_types and edge.relationship_type not in relationship_types:
                    continue
                if not include_superseded and edge.superseded_by_edge_id is not None:
                    continue
                if not include_contradicted and edge.contradicted_by_edge_ids:
                    continue
                if not self._is_temporally_valid(edge, at_time):
                    continue

                collected_edges[edge.edge_id] = edge
                target_node = self._nodes[edge.target_node_id]
                step = TraversalPathStep(
                    from_node_id=current_id,
                    to_node_id=edge.target_node_id,
                    edge=edge,
                )
                new_path = [*current_path, step]
                paths.append(new_path)

                if edge.target_node_id not in visited_nodes:
                    visited_nodes[edge.target_node_id] = target_node
                    queue.append((edge.target_node_id, depth + 1, new_path))

        return TraversalResult(
            start_node_id=start_node_id,
            nodes=list(visited_nodes.values()),
            edges=list(collected_edges.values()),
            paths=paths,
        )
