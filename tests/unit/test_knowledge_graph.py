"""Unit tests for PR 1.5 — Knowledge graph."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.discovery_contracts.knowledge_graph import (
    EdgeProvenance,
    EdgeScope,
    EntityKind,
    GraphEdge,
    GraphNode,
    KnowledgeGraph,
    RelationType,
)


def _prov(source_id: str = "src-1") -> EdgeProvenance:
    return EdgeProvenance(source_id=source_id, recorded_by="test-agent", confidence=0.9)


def test_all_entity_kinds_supported() -> None:
    expected = {
        "source",
        "claim",
        "problem",
        "workflow",
        "mechanism",
        "resource",
        "opportunity",
        "intervention",
    }
    assert {k.value for k in EntityKind} == expected


def test_edge_requires_provenance_and_valid_endpoints() -> None:
    with pytest.raises(ValidationError):
        GraphEdge(
            source_node_id="n1",
            target_node_id="n2",
            relation=RelationType.SUPPORTS,
        )  # type: ignore[call-arg]

    kg = KnowledgeGraph()
    n1 = kg.add_node(GraphNode(id="n1", kind=EntityKind.SOURCE, entity_id="s1", label="Source 1"))
    with pytest.raises(KeyError):
        kg.add_edge(
            GraphEdge(
                source_node_id=n1.id,
                target_node_id="missing",
                relation=RelationType.SUPPORTS,
                provenance=_prov(),
            )
        )


def test_deterministic_queries_and_neighbors() -> None:
    kg = KnowledgeGraph()
    src = kg.add_node(
        GraphNode(id="n-src", kind=EntityKind.SOURCE, entity_id="s1", label="Paper A")
    )
    clm = kg.add_node(GraphNode(id="n-clm", kind=EntityKind.CLAIM, entity_id="c1", label="Claim 1"))
    prb = kg.add_node(
        GraphNode(id="n-prb", kind=EntityKind.PROBLEM, entity_id="p1", label="Problem 1")
    )
    itv = kg.add_node(
        GraphNode(id="n-itv", kind=EntityKind.INTERVENTION, entity_id="i1", label="Intervention 1")
    )

    kg.add_edge(
        GraphEdge(
            id="e2",
            source_node_id=src.id,
            target_node_id=clm.id,
            relation=RelationType.SUPPORTS,
            provenance=_prov("s1"),
            scope=EdgeScope(domain="healthcare", jurisdiction="US"),
        )
    )
    kg.add_edge(
        GraphEdge(
            id="e1",
            source_node_id=itv.id,
            target_node_id=prb.id,
            relation=RelationType.MITIGATES,
            provenance=_prov("s1"),
            scope=EdgeScope(domain="climate"),
        )
    )

    # Deterministic node ordering by (kind, entity_id, id)
    nodes = kg.query_nodes()
    assert [n.kind for n in nodes] == [
        EntityKind.CLAIM,
        EntityKind.INTERVENTION,
        EntityKind.PROBLEM,
        EntityKind.SOURCE,
    ]

    # Filter edges by domain and relation
    hc_edges = kg.query_edges(domain="healthcare")
    assert len(hc_edges) == 1
    assert hc_edges[0].id == "e2"
    assert hc_edges[0].provenance.source_id == "s1"

    # Neighbors
    assert [n.id for n in kg.neighbors(src.id, direction="outgoing")] == [clm.id]
    assert [n.id for n in kg.neighbors(clm.id, direction="incoming")] == [src.id]
    assert [
        n.id for n in kg.neighbors(prb.id, direction="both", relation=RelationType.MITIGATES)
    ] == [itv.id]
