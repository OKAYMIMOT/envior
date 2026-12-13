"""Tests for PR 19.2 — Discovery Map graph models and service."""

from __future__ import annotations

import pytest

from packages.foundry_ui.discovery_map import (
    DiscoveryEdge,
    DiscoveryEdgeKind,
    DiscoveryMapService,
    DiscoveryNode,
    DiscoveryNodeKind,
)


def _seed_service() -> DiscoveryMapService:
    svc = DiscoveryMapService()
    svc.add_node(
        DiscoveryNode(
            node_id="prob-1",
            label="Cold-start latency",
            kind=DiscoveryNodeKind.PROBLEM,
            domain="infra",
            confidence=0.92,
        )
    )
    svc.add_node(
        DiscoveryNode(
            node_id="claim-1",
            label="Snapshotting reduces boot time by 70%",
            kind=DiscoveryNodeKind.CLAIM,
            domain="infra",
            confidence=0.85,
        )
    )
    svc.add_node(
        DiscoveryNode(
            node_id="int-1",
            label="Warm pool pre-hydration",
            kind=DiscoveryNodeKind.INTERVENTION,
            domain="infra",
        )
    )
    svc.add_node(
        DiscoveryNode(
            node_id="wf-1",
            label="Deploy pipeline",
            kind=DiscoveryNodeKind.WORKFLOW,
            domain="devops",
        )
    )
    svc.add_edge(
        DiscoveryEdge(
            edge_id="e-1",
            source_id="int-1",
            target_id="prob-1",
            kind=DiscoveryEdgeKind.MITIGATES,
            weight=0.9,
        )
    )
    svc.add_edge(
        DiscoveryEdge(
            edge_id="e-2",
            source_id="claim-1",
            target_id="int-1",
            kind=DiscoveryEdgeKind.SUPPORTS,
        )
    )
    svc.add_edge(
        DiscoveryEdge(
            edge_id="e-3",
            source_id="int-1",
            target_id="wf-1",
            kind=DiscoveryEdgeKind.APPLIES_TO,
        )
    )
    return svc


def test_discovery_map_full_graph_and_summary() -> None:
    svc = _seed_service()
    graph = svc.get_graph()

    assert graph.summary["total_nodes"] == 4
    assert graph.summary["total_edges"] == 3
    assert graph.summary["problem"] == 1
    assert graph.summary["claim"] == 1
    assert graph.summary["intervention"] == 1
    assert graph.summary["workflow"] == 1


def test_discovery_map_filters_by_kind_and_domain() -> None:
    svc = _seed_service()

    infra_graph = svc.get_graph(domain="infra")
    assert infra_graph.summary["total_nodes"] == 3
    assert infra_graph.summary["total_edges"] == 2
    assert {e.edge_id for e in infra_graph.edges} == {"e-1", "e-2"}

    problems_only = svc.get_graph(kind=DiscoveryNodeKind.PROBLEM)
    assert problems_only.summary["total_nodes"] == 1
    assert problems_only.summary["total_edges"] == 0


def test_discovery_map_neighbors_ego_subgraph() -> None:
    svc = _seed_service()

    neighbors = svc.get_neighbors("int-1")
    assert neighbors.summary["total_nodes"] == 4
    assert neighbors.summary["total_edges"] == 3

    mitigates_only = svc.get_neighbors("int-1", edge_kind=DiscoveryEdgeKind.MITIGATES)
    assert mitigates_only.summary["total_nodes"] == 2
    assert {n.node_id for n in mitigates_only.nodes} == {"int-1", "prob-1"}
    assert mitigates_only.summary["total_edges"] == 1


def test_discovery_map_rejects_unknown_nodes() -> None:
    svc = DiscoveryMapService()
    svc.add_node(
        DiscoveryNode(
            node_id="prob-1",
            label="Latency",
            kind=DiscoveryNodeKind.PROBLEM,
        )
    )

    with pytest.raises(ValueError, match="Unknown source_id"):
        svc.add_edge(
            DiscoveryEdge(
                edge_id="bad-1",
                source_id="missing",
                target_id="prob-1",
                kind=DiscoveryEdgeKind.CAUSES,
            )
        )

    with pytest.raises(ValueError, match="Unknown target_id"):
        svc.add_edge(
            DiscoveryEdge(
                edge_id="bad-2",
                source_id="prob-1",
                target_id="missing",
                kind=DiscoveryEdgeKind.CAUSES,
            )
        )

    with pytest.raises(ValueError, match="Unknown node_id"):
        svc.get_neighbors("missing")
