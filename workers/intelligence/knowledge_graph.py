"""Provenance-aware engineering knowledge graph engine (P2-03)."""

from __future__ import annotations

import json
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.knowledge_graph import (
    EdgeType,
    GraphEdge,
    GraphNode,
    ImpactPath,
    ImpactReport,
    NodeType,
    VerificationStatus,
)

# When node X changes:
# - Reverse edges (Y --edge--> X) mean Y is impacted by X changing.
REVERSE_IMPACT_EDGES: frozenset[EdgeType] = frozenset(
    {
        EdgeType.DEPENDS_ON,
        EdgeType.USES,
        EdgeType.DERIVED_FROM,
        EdgeType.VERIFIES,
    }
)

# - Forward edges (X --edge--> Y) mean Y is impacted by X changing.
FORWARD_IMPACT_EDGES: frozenset[EdgeType] = frozenset(
    {
        EdgeType.CONTAINS,
        EdgeType.PROVIDES,
        EdgeType.PRODUCES,
    }
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class EngineeringKnowledgeGraph:
    """In-memory provenance-aware engineering knowledge graph with JSON persistence."""

    def __init__(self) -> None:
        self._nodes: dict[str, GraphNode] = {}
        self._edges: dict[str, GraphEdge] = {}

    def upsert_node(self, node: GraphNode) -> GraphNode:
        """Insert or update a canonical node."""
        now = _utcnow()
        existing = self._nodes.get(node.node_id)
        if existing is not None:
            node = node.model_copy(
                update={"created_at": existing.created_at, "updated_at": now}
            )
        self._nodes[node.node_id] = node
        return node

    def get_node(self, node_id: str) -> GraphNode | None:
        return self._nodes.get(node_id)

    def add_edge(self, edge: GraphEdge) -> GraphEdge:
        """Add a validated directed edge between two existing nodes."""
        if edge.source_id not in self._nodes:
            raise KeyError(f"Source node '{edge.source_id}' not found in knowledge graph")
        if edge.target_id not in self._nodes:
            raise KeyError(f"Target node '{edge.target_id}' not found in knowledge graph")
        if edge.source_id == edge.target_id:
            raise ValueError("Self-referential edges are not permitted")

        self._edges[edge.edge_id] = edge

        # If this edge supersedes target_id, mark target_id metadata with superseded_by
        if edge.edge_type == EdgeType.SUPERSEDES:
            target = self._nodes[edge.target_id]
            updated_meta = dict(target.metadata)
            updated_meta["superseded_by"] = edge.source_id
            self._nodes[edge.target_id] = target.model_copy(
                update={"metadata": updated_meta, "updated_at": _utcnow()}
            )
        return edge

    def get_edge(self, edge_id: str) -> GraphEdge | None:
        return self._edges.get(edge_id)

    def query_nodes(
        self,
        *,
        node_type: NodeType | None = None,
        repository_id: str | None = None,
        verification_status: VerificationStatus | None = None,
        verified_only: bool = False,
    ) -> list[GraphNode]:
        results: list[GraphNode] = []
        for node in self._nodes.values():
            if node_type is not None and node.node_type != node_type:
                continue
            if repository_id is not None and node.repository_id != repository_id:
                continue
            if verification_status is not None and node.verification_status != verification_status:
                continue
            if verified_only and node.verification_status != VerificationStatus.VERIFIED:
                continue
            results.append(node)
        return results

    def query_edges(
        self,
        *,
        source_id: str | None = None,
        target_id: str | None = None,
        edge_type: EdgeType | None = None,
        min_confidence: float = 0.0,
        active_only: bool = True,
        verified_only: bool = False,
        at: datetime | None = None,
    ) -> list[GraphEdge]:
        results: list[GraphEdge] = []
        for edge in self._edges.values():
            if source_id is not None and edge.source_id != source_id:
                continue
            if target_id is not None and edge.target_id != target_id:
                continue
            if edge_type is not None and edge.edge_type != edge_type:
                continue
            if edge.confidence < min_confidence:
                continue
            if active_only:
                if edge.verification_status in {
                    VerificationStatus.STALE,
                    VerificationStatus.INVALIDATED,
                }:
                    continue
                if not edge.validity.is_active(at=at):
                    continue
            if verified_only and edge.verification_status != VerificationStatus.VERIFIED:
                continue
            results.append(edge)
        return results

    def trace_provenance(self, entity_id: str) -> dict[str, Any]:
        """Trace a node or edge back to its source and commit provenance."""
        entity: GraphNode | GraphEdge | None = self._nodes.get(entity_id)
        entity_kind = "node"
        if entity is None:
            entity = self._edges.get(entity_id)
            entity_kind = "edge"
        if entity is None:
            raise KeyError(f"Entity '{entity_id}' not found in knowledge graph")

        deterministic_count = sum(1 for p in entity.provenance if p.is_deterministic)
        inferred_count = len(entity.provenance) - deterministic_count
        return {
            "entity_id": entity_id,
            "entity_kind": entity_kind,
            "verification_status": entity.verification_status.value,
            "has_deterministic_evidence": deterministic_count > 0,
            "deterministic_evidence_count": deterministic_count,
            "model_inferred_count": inferred_count,
            "provenance": [p.model_dump(mode="json") for p in entity.provenance],
        }

    def invalidate_upstream_change(
        self,
        repository_id: str,
        new_commit_sha: str,
        *,
        changed_node_ids: list[str] | None = None,
        invalidate: bool = False,
    ) -> dict[str, Any]:
        """Mark stale or invalidate nodes and relationships affected by an upstream commit change."""
        now = _utcnow()
        target_status = (
            VerificationStatus.INVALIDATED if invalidate else VerificationStatus.STALE
        )
        changed_set = set(changed_node_ids or [])
        affected_node_ids: set[str] = set()
        affected_edge_ids: set[str] = set()

        for node_id, node in list(self._nodes.items()):
            is_stale_repo_node = (
                node.repository_id == repository_id
                and bool(node.commit_sha)
                and node.commit_sha != new_commit_sha
            )
            if is_stale_repo_node or node_id in changed_set:
                affected_node_ids.add(node_id)
                self._nodes[node_id] = node.model_copy(
                    update={"verification_status": target_status, "updated_at": now}
                )

        for edge_id, edge in list(self._edges.items()):
            touches_affected_node = (
                edge.source_id in affected_node_ids or edge.target_id in affected_node_ids
            )
            has_stale_provenance = any(
                p.repository_id == repository_id
                and bool(p.commit_sha)
                and p.commit_sha != new_commit_sha
                for p in edge.provenance
            )
            if touches_affected_node or has_stale_provenance:
                affected_edge_ids.add(edge_id)
                updated_validity = (
                    edge.validity.model_copy(update={"valid_until": now})
                    if invalidate
                    else edge.validity
                )
                self._edges[edge_id] = edge.model_copy(
                    update={
                        "verification_status": target_status,
                        "validity": updated_validity,
                        "updated_at": now,
                    }
                )

        return {
            "repository_id": repository_id,
            "new_commit_sha": new_commit_sha,
            "applied_status": target_status.value,
            "affected_node_ids": sorted(affected_node_ids),
            "affected_edge_ids": sorted(affected_edge_ids),
        }

    def traverse_impact(
        self,
        start_node_id: str,
        *,
        max_depth: int = 4,
        include_stale: bool = False,
        min_confidence: float = 0.0,
    ) -> ImpactReport:
        """Traverse downstream change impact across repositories, capabilities, tests, and outcomes."""
        if start_node_id not in self._nodes:
            raise KeyError(f"Start node '{start_node_id}' not found in knowledge graph")

        visited: set[str] = {start_node_id}
        queue: deque[tuple[str, int, float, list[str]]] = deque([(start_node_id, 0, 1.0, [])])
        impacted: list[ImpactPath] = []
        impacted_repos: set[str] = set()

        while queue:
            current_id, depth, path_conf, via_edges = queue.popleft()
            if depth >= max_depth:
                continue

            for edge in self._edges.values():
                if edge.confidence < min_confidence:
                    continue
                if not include_stale:
                    if edge.verification_status in {
                        VerificationStatus.STALE,
                        VerificationStatus.INVALIDATED,
                    }:
                        continue
                    if not edge.validity.is_active():
                        continue

                next_id: str | None = None
                if edge.target_id == current_id and edge.edge_type in REVERSE_IMPACT_EDGES:
                    next_id = edge.source_id
                elif edge.source_id == current_id and edge.edge_type in FORWARD_IMPACT_EDGES:
                    next_id = edge.target_id

                if next_id is None or next_id in visited:
                    continue

                visited.add(next_id)
                next_node = self._nodes[next_id]
                next_conf = min(path_conf, edge.confidence)
                next_via = [*via_edges, edge.edge_id]

                impacted.append(
                    ImpactPath(
                        node_id=next_node.node_id,
                        node_type=next_node.node_type,
                        name=next_node.name,
                        repository_id=next_node.repository_id,
                        depth=depth + 1,
                        min_confidence=next_conf,
                        via_edges=next_via,
                    )
                )
                if next_node.repository_id:
                    impacted_repos.add(next_node.repository_id)

                queue.append((next_id, depth + 1, next_conf, next_via))

        return ImpactReport(
            start_node_id=start_node_id,
            max_depth=max_depth,
            impacted_nodes=impacted,
            impacted_repositories=sorted(impacted_repos),
            total_impacted=len(impacted),
        )

    def get_conflicts(self, node_id: str | None = None) -> list[GraphEdge]:
        """Return active conflict edges globally or for a specific node."""
        conflicts = self.query_edges(edge_type=EdgeType.CONFLICTS_WITH, active_only=True)
        if node_id is None:
            return conflicts
        return [e for e in conflicts if e.source_id == node_id or e.target_id == node_id]

    def get_supersession_chain(self, node_id: str) -> list[str]:
        """Return the ordered chain of node_ids from oldest to newest superseding node."""
        if node_id not in self._nodes:
            raise KeyError(f"Node '{node_id}' not found in knowledge graph")

        # Walk backwards to find what this node supersedes
        predecessors: list[str] = []
        cursor = node_id
        seen = {node_id}
        while True:
            prev_edges = [
                e
                for e in self._edges.values()
                if e.edge_type == EdgeType.SUPERSEDES and e.source_id == cursor
            ]
            if not prev_edges or prev_edges[0].target_id in seen:
                break
            cursor = prev_edges[0].target_id
            seen.add(cursor)
            predecessors.append(cursor)

        # Walk forwards to find what supersedes this node
        successors: list[str] = []
        cursor = node_id
        while True:
            next_edges = [
                e
                for e in self._edges.values()
                if e.edge_type == EdgeType.SUPERSEDES and e.target_id == cursor
            ]
            if not next_edges or next_edges[0].source_id in seen:
                break
            cursor = next_edges[0].source_id
            seen.add(cursor)
            successors.append(cursor)

        return [*reversed(predecessors), node_id, *successors]

    def stats(self) -> dict[str, Any]:
        node_status_counts: dict[str, int] = {}
        for node in self._nodes.values():
            key = node.verification_status.value
            node_status_counts[key] = node_status_counts.get(key, 0) + 1

        edge_status_counts: dict[str, int] = {}
        for edge in self._edges.values():
            key = edge.verification_status.value
            edge_status_counts[key] = edge_status_counts.get(key, 0) + 1

        return {
            "total_nodes": len(self._nodes),
            "total_edges": len(self._edges),
            "nodes_by_status": node_status_counts,
            "edges_by_status": edge_status_counts,
        }

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "nodes": [n.model_dump(mode="json") for n in self._nodes.values()],
            "edges": [e.model_dump(mode="json") for e in self._edges.values()],
        }
        target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: str | Path) -> EngineeringKnowledgeGraph:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        graph = cls()
        for raw_node in data.get("nodes", []):
            graph.upsert_node(GraphNode.model_validate(raw_node))
        for raw_edge in data.get("edges", []):
            graph.add_edge(GraphEdge.model_validate(raw_edge))
        return graph
