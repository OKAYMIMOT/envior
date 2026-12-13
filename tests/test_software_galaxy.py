"""Unit tests for PR 18.2 — Software Galaxy."""

import pytest

from packages.foundry_ui import (
    EdgeKind,
    GalaxyEdge,
    GalaxyNode,
    NodeKind,
    SoftwareGalaxyService,
)


def _build_sample_galaxy() -> SoftwareGalaxyService:
    service = SoftwareGalaxyService()
    service.add_node(
        GalaxyNode(
            node_id="repo:envior",
            label="ENVIOR",
            kind=NodeKind.REPOSITORY,
            repository_id="repo:envior",
            maturity="L3",
        )
    )
    service.add_node(
        GalaxyNode(
            node_id="sub:instructor-api",
            label="instructor-api-subsystem",
            kind=NodeKind.SUBSYSTEM,
            repository_id="repo:envior",
            maturity="L3",
        )
    )
    service.add_node(
        GalaxyNode(
            node_id="comp:instructor-models",
            label="instructor-data-models",
            kind=NodeKind.COMPONENT,
            repository_id="repo:envior",
            maturity="L3",
        )
    )
    service.add_node(
        GalaxyNode(
            node_id="dep:qdrant-models",
            label="qdrant-client-data-models",
            kind=NodeKind.DEPENDENCY,
            repository_id="repo:external",
            maturity="L3",
        )
    )

    service.add_edge(
        GalaxyEdge(
            edge_id="e1",
            source_id="repo:envior",
            target_id="sub:instructor-api",
            kind=EdgeKind.CONTAINS,
        )
    )
    service.add_edge(
        GalaxyEdge(
            edge_id="e2",
            source_id="sub:instructor-api",
            target_id="comp:instructor-models",
            kind=EdgeKind.DEPENDS_ON,
        )
    )
    service.add_edge(
        GalaxyEdge(
            edge_id="e3",
            source_id="sub:instructor-api",
            target_id="dep:qdrant-models",
            kind=EdgeKind.DEPENDS_ON,
        )
    )
    return service


def test_software_galaxy_empty_graph() -> None:
    service = SoftwareGalaxyService()
    graph = service.get_graph()
    assert graph.nodes == []
    assert graph.edges == []
    assert graph.summary["total_nodes"] == 0
    assert graph.summary["total_edges"] == 0


def test_software_galaxy_rejects_unknown_edge_endpoints() -> None:
    service = SoftwareGalaxyService()
    service.add_node(
        GalaxyNode(node_id="n1", label="Node 1", kind=NodeKind.REPOSITORY)
    )
    with pytest.raises(ValueError, match="Unknown target_id"):
        service.add_edge(
            GalaxyEdge(
                edge_id="e1",
                source_id="n1",
                target_id="missing",
                kind=EdgeKind.CONTAINS,
            )
        )
    with pytest.raises(ValueError, match="Unknown source_id"):
        service.add_edge(
            GalaxyEdge(
                edge_id="e2",
                source_id="missing",
                target_id="n1",
                kind=EdgeKind.CONTAINS,
            )
        )


def test_software_galaxy_filters_by_kind_and_repository() -> None:
    service = _build_sample_galaxy()

    envior_graph = service.get_graph(repository_id="repo:envior")
    assert len(envior_graph.nodes) == 3
    assert len(envior_graph.edges) == 2
    assert envior_graph.summary["total_nodes"] == 3
    assert envior_graph.summary["total_edges"] == 2

    subsystems = service.get_graph(kind=NodeKind.SUBSYSTEM)
    assert [n.node_id for n in subsystems.nodes] == ["sub:instructor-api"]
    assert subsystems.edges == []


def test_software_galaxy_neighbors_and_dependencies() -> None:
    service = _build_sample_galaxy()

    neighbors = service.neighbors("sub:instructor-api")
    assert [n.node_id for n in neighbors] == [
        "comp:instructor-models",
        "dep:qdrant-models",
        "repo:envior",
    ]

    deps = service.find_dependencies("sub:instructor-api")
    assert [n.node_id for n in deps] == [
        "comp:instructor-models",
        "dep:qdrant-models",
    ]

    dependents = service.find_dependents("comp:instructor-models")
    assert [n.node_id for n in dependents] == ["sub:instructor-api"]
