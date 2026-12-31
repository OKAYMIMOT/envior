"""Unit and API tests for P2-03 Provenance-aware engineering knowledge graph."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.knowledge_graph import (
    EdgeType,
    GraphEdge,
    GraphNode,
    NodeType,
    ProvenanceRecord,
    ProvenanceSourceType,
    ValidityInterval,
    VerificationStatus,
)
from workers.intelligence.knowledge_graph import EngineeringKnowledgeGraph


def _load_kg_routes_module():
    routes_path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "knowledge_graph_routes.py"
    )
    spec = importlib.util.spec_from_file_location("knowledge_graph_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _repo_prov(
    repo_id: str, commit_sha: str, file_path: str = "pyproject.toml"
) -> ProvenanceRecord:
    return ProvenanceRecord(
        source_type=ProvenanceSourceType.REPO_ANALYSIS,
        repository_id=repo_id,
        source_uri=f"https://github.com/org/{repo_id}",
        commit_sha=commit_sha,
        file_path=file_path,
        line_range="1-20",
        evidence_hash=f"sha256:{repo_id}:{commit_sha}",
    )


def _build_multi_repo_graph() -> EngineeringKnowledgeGraph:
    """Build a multi-repo graph connecting repos, capabilities, components, deps, project, tests, outcomes."""
    graph = EngineeringKnowledgeGraph()

    # Repo 1: instructor
    graph.upsert_node(
        GraphNode(
            node_id="repo:instructor",
            node_type=NodeType.REPOSITORY,
            name="instructor",
            repository_id="instructor",
            commit_sha="aaa111",
            provenance=[_repo_prov("instructor", "aaa111")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.upsert_node(
        GraphNode(
            node_id="cap:instructor-data-models",
            node_type=NodeType.CAPABILITY,
            name="instructor-data-models",
            repository_id="instructor",
            commit_sha="aaa111",
            provenance=[_repo_prov("instructor", "aaa111", "instructor/models.py")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )

    # Repo 2: qdrant-client
    graph.upsert_node(
        GraphNode(
            node_id="repo:qdrant-client",
            node_type=NodeType.REPOSITORY,
            name="qdrant-client",
            repository_id="qdrant-client",
            commit_sha="bbb222",
            provenance=[_repo_prov("qdrant-client", "bbb222")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.upsert_node(
        GraphNode(
            node_id="comp:qdrant-vector-store",
            node_type=NodeType.COMPONENT,
            name="qdrant-vector-store",
            repository_id="qdrant-client",
            commit_sha="bbb222",
            provenance=[_repo_prov("qdrant-client", "bbb222", "qdrant_client/client.py")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )

    # Repo 3: downstream project
    graph.upsert_node(
        GraphNode(
            node_id="proj:rag-foundry",
            node_type=NodeType.PROJECT,
            name="rag-foundry",
            repository_id="rag-foundry",
            commit_sha="ccc333",
            provenance=[_repo_prov("rag-foundry", "ccc333")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.upsert_node(
        GraphNode(
            node_id="test:rag-integration",
            node_type=NodeType.TEST,
            name="test_rag_integration",
            repository_id="rag-foundry",
            commit_sha="ccc333",
            provenance=[
                ProvenanceRecord(
                    source_type=ProvenanceSourceType.TEST_EXECUTION,
                    repository_id="rag-foundry",
                    commit_sha="ccc333",
                    file_path="tests/test_rag.py",
                )
            ],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.upsert_node(
        GraphNode(
            node_id="outcome:rag-pass-001",
            node_type=NodeType.OUTCOME,
            name="rag-integration-passed",
            repository_id="rag-foundry",
            commit_sha="ccc333",
            provenance=[
                ProvenanceRecord(
                    source_type=ProvenanceSourceType.TEST_EXECUTION,
                    repository_id="rag-foundry",
                    commit_sha="ccc333",
                )
            ],
            verification_status=VerificationStatus.VERIFIED,
        )
    )

    # Edges
    graph.add_edge(
        GraphEdge(
            edge_id="e1",
            source_id="repo:instructor",
            target_id="cap:instructor-data-models",
            edge_type=EdgeType.PROVIDES,
            confidence=1.0,
            provenance=[_repo_prov("instructor", "aaa111")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.add_edge(
        GraphEdge(
            edge_id="e2",
            source_id="comp:qdrant-vector-store",
            target_id="cap:instructor-data-models",
            edge_type=EdgeType.DEPENDS_ON,
            confidence=0.95,
            provenance=[_repo_prov("qdrant-client", "bbb222")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.add_edge(
        GraphEdge(
            edge_id="e3",
            source_id="proj:rag-foundry",
            target_id="comp:qdrant-vector-store",
            edge_type=EdgeType.USES,
            confidence=0.9,
            provenance=[_repo_prov("rag-foundry", "ccc333")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.add_edge(
        GraphEdge(
            edge_id="e4",
            source_id="test:rag-integration",
            target_id="proj:rag-foundry",
            edge_type=EdgeType.VERIFIES,
            confidence=1.0,
            provenance=[_repo_prov("rag-foundry", "ccc333")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.add_edge(
        GraphEdge(
            edge_id="e5",
            source_id="test:rag-integration",
            target_id="outcome:rag-pass-001",
            edge_type=EdgeType.PRODUCES,
            confidence=1.0,
            provenance=[_repo_prov("rag-foundry", "ccc333")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    return graph


def test_model_inferred_fact_cannot_be_marked_verified() -> None:
    model_prov = ProvenanceRecord(
        source_type=ProvenanceSourceType.MODEL_INFERENCE,
        repository_id="instructor",
        commit_sha="aaa111",
    )

    with pytest.raises(ValidationError, match="model_inference"):
        GraphNode(
            node_id="n-inferred",
            node_type=NodeType.CAPABILITY,
            name="guessed-capability",
            provenance=[model_prov],
            verification_status=VerificationStatus.VERIFIED,
        )

    with pytest.raises(ValidationError, match="model_inference"):
        GraphEdge(
            source_id="a",
            target_id="b",
            edge_type=EdgeType.DEPENDS_ON,
            provenance=[model_prov],
            verification_status=VerificationStatus.VERIFIED,
        )

    # Without explicit VERIFIED, model-only provenance is automatically tagged MODEL_INFERRED
    node = GraphNode(
        node_id="n-inferred-ok",
        node_type=NodeType.CAPABILITY,
        name="guessed-capability",
        provenance=[model_prov],
    )
    assert node.verification_status == VerificationStatus.MODEL_INFERRED


def test_provenance_tracing_and_multi_repo_impact_traversal() -> None:
    graph = _build_multi_repo_graph()

    trace = graph.trace_provenance("e2")
    assert trace["entity_kind"] == "edge"
    assert trace["has_deterministic_evidence"] is True
    assert trace["provenance"][0]["commit_sha"] == "bbb222"

    # Changing instructor repo impacts instructor capability -> qdrant component -> rag-foundry project -> test -> outcome
    report = graph.traverse_impact("repo:instructor", max_depth=6)
    impacted_ids = {item.node_id for item in report.impacted_nodes}
    assert impacted_ids == {
        "cap:instructor-data-models",
        "comp:qdrant-vector-store",
        "proj:rag-foundry",
        "test:rag-integration",
        "outcome:rag-pass-001",
    }
    assert report.impacted_repositories == ["instructor", "qdrant-client", "rag-foundry"]
    assert report.total_impacted == 5


def test_upstream_change_invalidates_stale_relationships() -> None:
    graph = _build_multi_repo_graph()

    # Upstream commit changes on instructor
    result = graph.invalidate_upstream_change(
        repository_id="instructor",
        new_commit_sha="zzz999",
        invalidate=True,
    )
    assert "repo:instructor" in result["affected_node_ids"]
    assert "cap:instructor-data-models" in result["affected_node_ids"]
    assert "e1" in result["affected_edge_ids"]
    assert "e2" in result["affected_edge_ids"]

    # Active edge query excludes invalidated edges
    active_edges = graph.query_edges(active_only=True)
    active_ids = {e.edge_id for e in active_edges}
    assert "e1" not in active_ids
    assert "e2" not in active_ids
    assert "e3" in active_ids

    # Impact traversal with include_stale=False stops at invalidated edges
    report = graph.traverse_impact("repo:instructor", include_stale=False)
    assert report.total_impacted == 0


def test_conflicts_supersession_validity_and_persistence(tmp_path: Path) -> None:
    graph = _build_multi_repo_graph()

    graph.upsert_node(
        GraphNode(
            node_id="cap:instructor-data-models-v2",
            node_type=NodeType.CAPABILITY,
            name="instructor-data-models-v2",
            repository_id="instructor",
            commit_sha="ddd444",
            provenance=[_repo_prov("instructor", "ddd444")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.add_edge(
        GraphEdge(
            edge_id="e-supersede",
            source_id="cap:instructor-data-models-v2",
            target_id="cap:instructor-data-models",
            edge_type=EdgeType.SUPERSEDES,
            provenance=[_repo_prov("instructor", "ddd444")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )
    graph.add_edge(
        GraphEdge(
            edge_id="e-conflict",
            source_id="cap:instructor-data-models-v2",
            target_id="comp:qdrant-vector-store",
            edge_type=EdgeType.CONFLICTS_WITH,
            confidence=0.85,
            provenance=[_repo_prov("instructor", "ddd444")],
            verification_status=VerificationStatus.VERIFIED,
        )
    )

    chain = graph.get_supersession_chain("cap:instructor-data-models")
    assert chain == ["cap:instructor-data-models", "cap:instructor-data-models-v2"]

    conflicts = graph.get_conflicts("comp:qdrant-vector-store")
    assert len(conflicts) == 1
    assert conflicts[0].edge_id == "e-conflict"

    # Expired validity interval is excluded by active_only
    past = datetime.now(UTC) - timedelta(days=2)
    expired = ValidityInterval(valid_from=past - timedelta(days=1), valid_until=past)
    assert expired.is_active() is False

    # JSON save/load roundtrip
    out_file = tmp_path / "kg.json"
    graph.save(out_file)
    reloaded = EngineeringKnowledgeGraph.load(out_file)
    assert reloaded.stats()["total_nodes"] == graph.stats()["total_nodes"]
    assert reloaded.stats()["total_edges"] == graph.stats()["total_edges"]


def test_knowledge_graph_fastapi_query_api() -> None:
    kg_routes = _load_kg_routes_module()
    kg_routes.reset_knowledge_graph()

    app = FastAPI()
    app.include_router(kg_routes.router)
    client = TestClient(app)

    # Create two nodes across two repos
    r1 = client.post(
        "/api/v1/knowledge-graph/nodes",
        json={
            "node_id": "repo:stripe-python",
            "node_type": "repository",
            "name": "stripe-python",
            "repository_id": "stripe-python",
            "commit_sha": "s111",
            "provenance": [
                {
                    "source_type": "repo_analysis",
                    "repository_id": "stripe-python",
                    "commit_sha": "s111",
                }
            ],
            "verification_status": "verified",
        },
    )
    assert r1.status_code == 201

    r2 = client.post(
        "/api/v1/knowledge-graph/nodes",
        json={
            "node_id": "proj:billing-app",
            "node_type": "project",
            "name": "billing-app",
            "repository_id": "billing-app",
            "commit_sha": "b222",
            "provenance": [
                {
                    "source_type": "repo_analysis",
                    "repository_id": "billing-app",
                    "commit_sha": "b222",
                }
            ],
            "verification_status": "verified",
        },
    )
    assert r2.status_code == 201

    # Add dependency edge
    e1 = client.post(
        "/api/v1/knowledge-graph/edges",
        json={
            "edge_id": "edge:billing-depends-stripe",
            "source_id": "proj:billing-app",
            "target_id": "repo:stripe-python",
            "edge_type": "depends_on",
            "confidence": 0.98,
            "provenance": [
                {
                    "source_type": "lockfile",
                    "repository_id": "billing-app",
                    "commit_sha": "b222",
                    "file_path": "poetry.lock",
                }
            ],
            "verification_status": "verified",
        },
    )
    assert e1.status_code == 201

    # Provenance endpoint
    prov = client.get("/api/v1/knowledge-graph/provenance/edge:billing-depends-stripe")
    assert prov.status_code == 200
    assert prov.json()["has_deterministic_evidence"] is True

    # Impact endpoint
    impact = client.get("/api/v1/knowledge-graph/impact/repo:stripe-python")
    assert impact.status_code == 200
    assert impact.json()["total_impacted"] == 1
    assert impact.json()["impacted_repositories"] == ["billing-app"]

    # Invalidate upstream change
    inv = client.post(
        "/api/v1/knowledge-graph/invalidate",
        json={"repository_id": "stripe-python", "new_commit_sha": "s999", "invalidate": True},
    )
    assert inv.status_code == 200
    assert "edge:billing-depends-stripe" in inv.json()["affected_edge_ids"]

    # Stats endpoint
    stats = client.get("/api/v1/knowledge-graph/stats")
    assert stats.status_code == 200
    assert stats.json()["total_nodes"] == 2
    assert stats.json()["total_edges"] == 1
