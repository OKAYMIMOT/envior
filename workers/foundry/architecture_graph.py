"""PR 12.4: Architecture graph.

Represents services, modules, data stores, interfaces, dependencies, and
trust boundaries generated from a proposed architecture and synchronized
with implementation evidence.
"""

from __future__ import annotations

from typing import Any

from workers.foundry.architecture_alternatives import L3_VERIFIED_CAPABILITIES

_KIND_TO_NODE_TYPE: dict[str, str] = {
    "container_blueprint": "service",
    "api_subsystem": "interface",
    "data_models": "module",
    "data_store": "data_store",
    "service": "service",
    "module": "module",
    "interface": "interface",
}

_DEFAULT_ZONE_BY_TYPE: dict[str, str] = {
    "interface": "edge",
    "service": "internal",
    "module": "internal",
    "data_store": "data",
}


def _infer_node_type(cap: dict[str, Any]) -> str:
    name = str(cap.get("name", "")).lower()
    tags = {str(t).lower() for t in cap.get("tags", [])}
    if "vector-db" in tags or "database" in tags or "qdrant" in name:
        return "data_store"
    kind = str(cap.get("kind", "module")).lower()
    return _KIND_TO_NODE_TYPE.get(kind, "module")


def build_architecture_graph(
    proposed_architecture: dict[str, Any],
    capabilities: list[dict[str, Any]] | None = None,
    implementation_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an architecture graph from a proposed architecture specification."""
    cap_pool = capabilities if capabilities is not None else L3_VERIFIED_CAPABILITIES
    cap_by_name = {str(c["name"]): c for c in cap_pool if "name" in c}

    nodes_by_id: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()

    def _add_node(
        node_id: str,
        node_type: str,
        zone: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if node_id in nodes_by_id:
            return
        resolved_zone = zone or _DEFAULT_ZONE_BY_TYPE.get(node_type, "internal")
        nodes_by_id[node_id] = {
            "id": node_id,
            "type": node_type,
            "trust_zone": resolved_zone,
            "metadata": metadata or {},
        }

    def _add_edge(source: str, target: str, relation: str = "depends_on") -> None:
        key = (source, target, relation)
        if key in seen_edges:
            return
        seen_edges.add(key)
        src_zone = nodes_by_id.get(source, {}).get("trust_zone", "internal")
        tgt_zone = nodes_by_id.get(target, {}).get("trust_zone", "internal")
        edges.append(
            {
                "source": source,
                "target": target,
                "relation": relation,
                "crosses_trust_boundary": src_zone != tgt_zone,
            }
        )

    # 1. Populate nodes from selected capabilities (reusing L3-verified ENVIOR capabilities).
    for cap_name in proposed_architecture.get("selected_capabilities", []):
        cap = cap_by_name.get(cap_name, {"name": cap_name, "kind": "module"})
        node_type = _infer_node_type(cap)
        _add_node(
            cap_name,
            node_type,
            metadata={
                "maturity": cap.get("maturity", "L0"),
                "verified": bool(cap.get("verified", False)),
                "kind": cap.get("kind", "module"),
            },
        )

    # 2. Populate explicit architecture elements (services, modules, data_stores, interfaces).
    for field, node_type in (
        ("services", "service"),
        ("modules", "module"),
        ("data_stores", "data_store"),
        ("interfaces", "interface"),
    ):
        for item in proposed_architecture.get(field, []):
            if isinstance(item, str):
                _add_node(item, node_type)
            elif isinstance(item, dict) and item.get("name"):
                _add_node(
                    str(item["name"]),
                    node_type,
                    zone=item.get("trust_zone"),
                    metadata={k: v for k, v in item.items() if k not in {"name", "trust_zone"}},
                )

    # 3. Wire capability dependencies.
    for cap_name in list(nodes_by_id):
        cap_entry = cap_by_name.get(cap_name)
        if not cap_entry:
            continue
        for dep in cap_entry.get("dependencies", []):
            if dep not in nodes_by_id:
                dep_cap = cap_by_name.get(dep, {"name": dep, "kind": "module"})
                _add_node(dep, _infer_node_type(dep_cap))
            _add_edge(cap_name, dep, "depends_on")

    # 4. Wire explicit dependencies from proposed_architecture.
    for dep in proposed_architecture.get("dependencies", []):
        if isinstance(dep, dict) and dep.get("source") and dep.get("target"):
            src = str(dep["source"])
            tgt = str(dep["target"])
            if src not in nodes_by_id:
                _add_node(src, "module")
            if tgt not in nodes_by_id:
                _add_node(tgt, "module")
            _add_edge(src, tgt, str(dep.get("relation", "depends_on")))

    # 5. Summarize trust boundaries.
    trust_boundaries: dict[str, list[str]] = {}
    for node in nodes_by_id.values():
        trust_boundaries.setdefault(node["trust_zone"], []).append(node["id"])

    boundary_crossings = [e for e in edges if e["crosses_trust_boundary"]]

    graph: dict[str, Any] = {
        "nodes": list(nodes_by_id.values()),
        "edges": edges,
        "trust_boundaries": trust_boundaries,
        "boundary_crossings": boundary_crossings,
    }

    if implementation_evidence is not None:
        return synchronize_with_evidence(graph, implementation_evidence)
    return graph


def synchronize_with_evidence(
    graph: dict[str, Any],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    """Synchronize an architecture graph with implementation evidence."""
    implemented = set(evidence.get("implemented_components", []))
    verified_tests = set(evidence.get("verified_tests", []))

    verified_nodes: list[str] = []
    missing_evidence: list[str] = []

    updated_nodes: list[dict[str, Any]] = []
    for node in graph.get("nodes", []):
        node_id = node["id"]
        has_impl = node_id in implemented
        has_test = node_id in verified_tests
        node_copy = dict(node)
        node_copy["evidence"] = {
            "implemented": has_impl,
            "tested": has_test,
            "in_sync": has_impl,
        }
        updated_nodes.append(node_copy)
        if has_impl:
            verified_nodes.append(node_id)
        else:
            missing_evidence.append(node_id)

    node_ids = {n["id"] for n in updated_nodes}
    drifted_components = sorted(implemented - node_ids)

    return {
        **graph,
        "nodes": updated_nodes,
        "evidence_sync": {
            "in_sync": len(missing_evidence) == 0 and len(drifted_components) == 0,
            "verified_nodes": verified_nodes,
            "missing_evidence": missing_evidence,
            "drifted_components": drifted_components,
        },
    }
