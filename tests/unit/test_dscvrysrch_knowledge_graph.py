"""Unit tests for DscvrySrch research knowledge graph (PR 1.9)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from packages.dscvrysrch.app import create_app
from packages.dscvrysrch.knowledge_graph import EvidenceRef, KnowledgeGraphStore


def test_knowledge_graph_traversal_returns_evidence_for_every_relationship() -> None:
    store = KnowledgeGraphStore()
    entity = store.upsert_node(node_type="entity", label="CRISPR-Cas9", canonical_key="crispr-cas9")
    concept = store.upsert_node(
        node_type="concept", label="Gene Editing", canonical_key="gene-editing"
    )
    claim = store.upsert_node(
        node_type="claim",
        label="CRISPR-Cas9 enables targeted double-strand breaks",
    )

    e1 = store.add_edge(
        source_node_id=entity.node_id,
        target_node_id=concept.node_id,
        relationship_type="part_of",
        evidence=[EvidenceRef(evidence_id="ev_1", source_id="src_1", confidence=0.95)],
    )
    e2 = store.add_edge(
        source_node_id=concept.node_id,
        target_node_id=claim.node_id,
        relationship_type="supports",
        evidence=[
            EvidenceRef(
                evidence_id="ev_2", artifact_id="art_1", excerpt="Targeted DSBs...", confidence=0.9
            )
        ],
    )

    result = store.traverse(entity.node_id, max_depth=2)
    assert len(result.nodes) == 3
    assert {e.edge_id for e in result.edges} == {e1.edge_id, e2.edge_id}
    assert all(len(edge.evidence) >= 1 for edge in result.edges)
    assert len(result.paths) == 2


def test_knowledge_graph_requires_evidence_and_existing_nodes() -> None:
    store = KnowledgeGraphStore()
    n1 = store.upsert_node(node_type="entity", label="Model A")
    n2 = store.upsert_node(node_type="claim", label="Claim B")

    with pytest.raises(ValueError, match="at least one evidence reference"):
        store.add_edge(
            source_node_id=n1.node_id,
            target_node_id=n2.node_id,
            relationship_type="supports",
            evidence=[],
        )

    with pytest.raises(KeyError):
        store.add_edge(
            source_node_id="missing_node",
            target_node_id=n2.node_id,
            relationship_type="supports",
            evidence=[EvidenceRef(evidence_id="ev_1")],
        )


def test_knowledge_graph_supersession_contradiction_and_temporal_validity() -> None:
    store = KnowledgeGraphStore()
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    t1 = t0 + timedelta(days=10)
    t2 = t0 + timedelta(days=20)

    n1 = store.upsert_node(node_type="concept", label="Hypothesis X")
    n2 = store.upsert_node(node_type="claim", label="Old Claim")
    n3 = store.upsert_node(node_type="claim", label="Updated Claim")

    old_edge = store.add_edge(
        source_node_id=n1.node_id,
        target_node_id=n2.node_id,
        relationship_type="supports",
        evidence=[EvidenceRef(evidence_id="ev_old")],
        valid_from=t0,
    )
    new_edge = store.add_edge(
        source_node_id=n1.node_id,
        target_node_id=n3.node_id,
        relationship_type="supports",
        evidence=[EvidenceRef(evidence_id="ev_new")],
        valid_from=t1,
    )
    store.supersede_edge(old_edge.edge_id, new_edge.edge_id, valid_to=t1)

    contradicting = store.add_edge(
        source_node_id=n1.node_id,
        target_node_id=n3.node_id,
        relationship_type="contradicts",
        evidence=[EvidenceRef(evidence_id="ev_contra")],
        valid_from=t2,
    )
    store.mark_contradiction(new_edge.edge_id, contradicting.edge_id)

    # Default traversal excludes superseded edges
    res_default = store.traverse(n1.node_id, max_depth=1)
    assert old_edge.edge_id not in {e.edge_id for e in res_default.edges}
    assert new_edge.edge_id in {e.edge_id for e in res_default.edges}

    # Excluding contradicted edges filters out new_edge
    res_no_contra = store.traverse(n1.node_id, max_depth=1, include_contradicted=False)
    assert new_edge.edge_id not in {e.edge_id for e in res_no_contra.edges}

    # Temporal query at t0 + 5 days (with include_superseded=True) sees old_edge, not new_edge
    res_t0 = store.traverse(
        n1.node_id,
        max_depth=1,
        at_time=t0 + timedelta(days=5),
        include_superseded=True,
    )
    assert {e.edge_id for e in res_t0.edges} == {old_edge.edge_id}


def test_knowledge_graph_api_routes() -> None:
    app = create_app()
    client = TestClient(app)

    r1 = client.post(
        "/api/v1/knowledge-graph/nodes",
        json={"node_type": "entity", "label": "Envior"},
    )
    assert r1.status_code == 201
    n1_id = r1.json()["node_id"]

    r2 = client.post(
        "/api/v1/knowledge-graph/nodes",
        json={"node_type": "claim", "label": "Reuse reduces token usage"},
    )
    assert r2.status_code == 201
    n2_id = r2.json()["node_id"]

    r_edge = client.post(
        "/api/v1/knowledge-graph/edges",
        json={
            "source_node_id": n1_id,
            "target_node_id": n2_id,
            "relationship_type": "supports",
            "evidence": [{"evidence_id": "ev_api_1", "confidence": 0.99}],
        },
    )
    assert r_edge.status_code == 201

    r_trav = client.get(f"/api/v1/knowledge-graph/traverse/{n1_id}?max_depth=2")
    assert r_trav.status_code == 200
    body = r_trav.json()
    assert len(body["nodes"]) == 2
    assert len(body["edges"]) == 1
    assert body["edges"][0]["evidence"][0]["evidence_id"] == "ev_api_1"
