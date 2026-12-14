"""Unit tests for PR 12.4: Architecture graph."""

from workers.foundry.architecture_graph import (
    build_architecture_graph,
    synchronize_with_evidence,
)


def test_build_architecture_graph_from_l3_capabilities() -> None:
    proposed = {
        "selected_capabilities": [
            "instructor-api-subsystem",
            "instructor-container-blueprint",
            "qdrant-client-data-models",
            "stripe-python-api-subsystem",
        ],
    }

    graph = build_architecture_graph(proposed)
    nodes_by_id = {n["id"]: n for n in graph["nodes"]}

    assert nodes_by_id["instructor-api-subsystem"]["type"] == "interface"
    assert nodes_by_id["instructor-container-blueprint"]["type"] == "service"
    assert nodes_by_id["qdrant-client-data-models"]["type"] == "data_store"
    # Auto-resolved dependency from L3_VERIFIED_CAPABILITIES
    assert "instructor-data-models" in nodes_by_id
    assert nodes_by_id["instructor-data-models"]["type"] == "module"

    edge_pairs = {(e["source"], e["target"]): e for e in graph["edges"]}
    assert ("instructor-api-subsystem", "instructor-data-models") in edge_pairs
    assert (
        edge_pairs[("instructor-api-subsystem", "instructor-data-models")]["crosses_trust_boundary"]
        is True
    )
    assert len(graph["boundary_crossings"]) >= 1
    assert "edge" in graph["trust_boundaries"]
    assert "internal" in graph["trust_boundaries"]
    assert "data" in graph["trust_boundaries"]


def test_build_architecture_graph_with_explicit_elements_and_dependencies() -> None:
    proposed = {
        "selected_capabilities": ["resend-python-container-blueprint", "openai-swarm-data-models"],
        "interfaces": [{"name": "public-gateway", "trust_zone": "external"}],
        "data_stores": ["postgres-primary"],
        "dependencies": [
            {"source": "public-gateway", "target": "resend-python-container-blueprint"},
            {"source": "resend-python-container-blueprint", "target": "postgres-primary"},
        ],
    }

    graph = build_architecture_graph(proposed)
    nodes_by_id = {n["id"]: n for n in graph["nodes"]}

    assert nodes_by_id["public-gateway"]["trust_zone"] == "external"
    assert nodes_by_id["postgres-primary"]["type"] == "data_store"
    assert len(graph["boundary_crossings"]) == 2


def test_synchronize_with_evidence_tracks_sync_and_drift() -> None:
    proposed = {
        "selected_capabilities": [
            "unleash-client-python-container-blueprint",
            "instructor-data-models",
        ],
    }
    graph = build_architecture_graph(proposed)

    in_sync = synchronize_with_evidence(
        graph,
        {
            "implemented_components": [
                "unleash-client-python-container-blueprint",
                "instructor-data-models",
            ],
            "verified_tests": ["unleash-client-python-container-blueprint"],
        },
    )
    assert in_sync["evidence_sync"]["in_sync"] is True
    assert in_sync["evidence_sync"]["missing_evidence"] == []
    assert in_sync["evidence_sync"]["drifted_components"] == []

    out_of_sync = synchronize_with_evidence(
        graph,
        {
            "implemented_components": [
                "unleash-client-python-container-blueprint",
                "undocumented-service",
            ],
        },
    )
    assert out_of_sync["evidence_sync"]["in_sync"] is False
    assert out_of_sync["evidence_sync"]["missing_evidence"] == ["instructor-data-models"]
    assert out_of_sync["evidence_sync"]["drifted_components"] == ["undocumented-service"]
