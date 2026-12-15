"""Unit and FastAPI API tests for UI-09 — Interactive Architecture Blueprint."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.ux_blueprint_routes import reset_blueprint_service  # noqa: E402

from app.main import app  # noqa: E402
from packages.common_models.architecture_options import (  # noqa: E402
    ComponentDataFlowDiagram,
    ComponentNode,
    DataFlowEdge,
)
from packages.common_models.ux_blueprint import (  # noqa: E402
    UNKNOWN_VALUE,
    BlueprintEdge,
    BlueprintExportFormat,
    BlueprintNode,
    BlueprintNodeType,
    BlueprintOverlayKind,
    BlueprintSourceType,
    BlueprintVerificationState,
    EdgeDirection,
)
from packages.foundry_ui.ux_blueprint import BlueprintWorkspaceService  # noqa: E402

EXPECTED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


@pytest.fixture(autouse=True)
def _reset_service() -> None:
    reset_blueprint_service()


def test_l3_capabilities_reused_and_all_domains_present() -> None:
    svc = BlueprintWorkspaceService()
    caps = svc.list_l3_capabilities()
    assert set(caps.keys()) == EXPECTED_L3_CAPABILITIES
    for cap_id, meta in caps.items():
        assert meta["maturity"] == "L3"
        assert meta["pinned_version_or_commit"] != UNKNOWN_VALUE
        assert cap_id

    doc = svc.get_or_create_blueprint("proj-alpha", "Alpha Foundry")
    assert set(doc.l3_capabilities_reused) == EXPECTED_L3_CAPABILITIES

    present_types = {n.type for n in doc.nodes}
    assert present_types == set(BlueprintNodeType)


def test_unknown_metadata_is_explicit_and_not_run_never_pass() -> None:
    node = BlueprintNode(
        id="custom-worker",
        type=BlueprintNodeType.BACKEND_SERVICE,
        name="Custom Worker",
    )
    assert node.description == UNKNOWN_VALUE
    assert node.responsibility == UNKNOWN_VALUE
    assert node.data_ownership == UNKNOWN_VALUE
    assert node.security_classification == UNKNOWN_VALUE
    assert node.source_type == BlueprintSourceType.UNKNOWN
    assert node.source_reference == UNKNOWN_VALUE
    assert node.pinned_version_or_commit == UNKNOWN_VALUE
    assert node.maturity == UNKNOWN_VALUE
    assert node.verification_state == BlueprintVerificationState.NOT_RUN

    edge = BlueprintEdge(id="e1", source_id="a", target_id="b")
    assert edge.protocol_or_contract == UNKNOWN_VALUE
    assert edge.data_classification == UNKNOWN_VALUE
    assert edge.failure_behavior == UNKNOWN_VALUE
    assert edge.verification_state == BlueprintVerificationState.NOT_RUN


def test_import_from_sandbox_diagram_reuses_p6_05_models() -> None:
    svc = BlueprintWorkspaceService()
    diagram = ComponentDataFlowDiagram(
        nodes=[
            ComponentNode(
                id="web",
                name="Web UI",
                node_type="frontend",
                trust_zone="public",
            ),
            ComponentNode(
                id="api",
                name="Instructor API",
                node_type="api",
                trust_zone="internal",
                source="catalog_reuse",
                capability_name="instructor-api-subsystem",
                maturity="L3",
            ),
        ],
        edges=[
            DataFlowEdge(
                source="web",
                target="api",
                relation="calls",
                protocol="HTTPS",
                data_classification="internal",
            )
        ],
    )
    doc = svc.import_from_sandbox_diagram("proj-sandbox-bridge", "Bridged App", diagram)
    assert len(doc.nodes) == 2
    assert len(doc.edges) == 1
    api_node = next(n for n in doc.nodes if n.id == "api")
    assert api_node.source_type == BlueprintSourceType.REUSED
    assert api_node.maturity == "L3"
    assert api_node.pinned_version_or_commit != UNKNOWN_VALUE
    assert api_node.verification_state == BlueprintVerificationState.NOT_RUN


def test_search_filter_subsystem_collapse_and_dependency_highlight() -> None:
    svc = BlueprintWorkspaceService()
    svc.get_or_create_blueprint("proj-filter")

    filtered = svc.filter_blueprint(
        "proj-filter",
        query="stripe",
        source_type=BlueprintSourceType.REUSED,
    )
    assert [n.id for n in filtered.nodes] == ["ext-stripe-billing"]

    collapsed = svc.toggle_subsystem("proj-filter", "integrations", collapsed=True)
    assert "integrations" in collapsed.collapsed_subsystems
    integrations_summary = next(
        s for s in collapsed.subsystems if s.subsystem_id == "integrations"
    )
    assert integrations_summary.collapsed is True
    assert integrations_summary.node_count == 2

    highlight = svc.get_dependency_highlight("proj-filter", "api-instructor-service")
    assert "ui-workspace" in highlight.upstream_node_ids
    assert "data-instructor-models" in highlight.downstream_node_ids
    assert "ai-swarm-orchestrator" in highlight.downstream_node_ids
    assert len(highlight.connecting_edge_ids) >= 5


def test_all_four_overlays_and_accessible_table() -> None:
    svc = BlueprintWorkspaceService()
    svc.get_or_create_blueprint("proj-overlays")

    for kind in BlueprintOverlayKind:
        report = svc.compute_overlay("proj-overlays", kind)
        assert report.overlay == kind
        assert len(report.annotations) > 0
        assert len(report.summary) > 0

    rows = svc.to_table_rows("proj-overlays")
    assert len(rows) == 12
    assert any(r.verification_state == BlueprintVerificationState.NOT_RUN for r in rows)
    assert any(r.source_type == BlueprintSourceType.REUSED for r in rows)


def test_revisions_diff_and_exports() -> None:
    svc = BlueprintWorkspaceService()
    doc1 = svc.get_or_create_blueprint("proj-diff")
    assert doc1.revision == 1

    new_node = BlueprintNode(
        id="cache-redis",
        type=BlueprintNodeType.DATA_STORE,
        name="Redis Session Cache",
        subsystem="data",
        source_type=BlueprintSourceType.EXTERNAL,
        verification_state=BlueprintVerificationState.NOT_RUN,
    )
    doc2 = svc.upsert_node("proj-diff", new_node, actor="architect", summary="Added Redis cache")
    assert doc2.revision == 2

    new_edge = BlueprintEdge(
        id="edge-api-redis",
        source_id="api-instructor-service",
        target_id="cache-redis",
        relationship_type="caches_in",
        direction=EdgeDirection.BIDIRECTIONAL,
        protocol_or_contract="RESP3/TLS",
    )
    doc3 = svc.upsert_edge("proj-diff", new_edge, actor="architect", summary="Wired Redis edge")
    assert doc3.revision == 3

    diff = svc.compare_revisions("proj-diff", 1, 3)
    assert diff.added_node_ids == ["cache-redis"]
    assert diff.added_edge_ids == ["edge-api-redis"]
    assert diff.removed_node_ids == []

    mermaid = svc.export_blueprint("proj-diff", BlueprintExportFormat.MERMAID)
    assert mermaid.content.startswith("flowchart LR")
    assert "cache_redis" in mermaid.content

    c4 = svc.export_blueprint("proj-diff", BlueprintExportFormat.C4_STRUCTURIZR)
    assert "workspace " in c4.content
    assert "cache_redis = container" in c4.content

    exported_json = svc.export_blueprint("proj-diff", BlueprintExportFormat.JSON)
    parsed = json.loads(exported_json.content)
    assert parsed["project_id"] == "proj-diff"
    assert parsed["revision"] == 3


def test_fastapi_blueprint_routes_and_html_ui() -> None:
    client = TestClient(app)

    res_caps = client.get("/api/v1/ux/blueprint/capabilities/l3")
    assert res_caps.status_code == 200
    assert set(res_caps.json().keys()) == EXPECTED_L3_CAPABILITIES

    res_get = client.get("/api/v1/ux/blueprint/proj-api")
    assert res_get.status_code == 200
    payload = res_get.json()
    assert payload["project_id"] == "proj-api"
    assert len(payload["nodes"]) == 12

    res_table = client.get("/api/v1/ux/blueprint/proj-api/table?subsystem=security")
    assert res_table.status_code == 200
    assert len(res_table.json()) == 2

    res_overlay = client.get("/api/v1/ux/blueprint/proj-api/overlays/security_boundary")
    assert res_overlay.status_code == 200
    assert res_overlay.json()["overlay"] == "security_boundary"

    res_deps = client.get("/api/v1/ux/blueprint/proj-api/nodes/ui-workspace/dependencies")
    assert res_deps.status_code == 200
    assert "auth-rbac-boundary" in res_deps.json()["downstream_node_ids"]

    res_upsert = client.put(
        "/api/v1/ux/blueprint/proj-api/nodes",
        json={
            "node": {
                "id": "ext-webhook-sink",
                "type": "external_integration",
                "name": "Webhook Sink",
                "subsystem": "integrations",
            },
            "actor": "tester",
            "summary": "Add webhook sink",
        },
    )
    assert res_upsert.status_code == 200
    assert res_upsert.json()["revision"] == 2

    res_diff = client.get("/api/v1/ux/blueprint/proj-api/diff?from_revision=1&to_revision=2")
    assert res_diff.status_code == 200
    assert res_diff.json()["added_node_ids"] == ["ext-webhook-sink"]

    res_remove = client.delete("/api/v1/ux/blueprint/proj-api/nodes/ext-webhook-sink")
    assert res_remove.status_code == 200
    assert res_remove.json()["revision"] == 3

    res_missing = client.delete("/api/v1/ux/blueprint/proj-api/nodes/does-not-exist")
    assert res_missing.status_code == 404

    res_bad_edge = client.put(
        "/api/v1/ux/blueprint/proj-api/edges",
        json={
            "edge": {
                "id": "bad-edge",
                "source_id": "missing-a",
                "target_id": "missing-b",
            }
        },
    )
    assert res_bad_edge.status_code == 422

    res_export = client.get("/api/v1/ux/blueprint/proj-api/export?format=mermaid")
    assert res_export.status_code == 200
    assert "flowchart LR" in res_export.json()["content"]

    res_ui = client.get("/api/v1/ux/blueprint/proj-api/ui")
    assert res_ui.status_code == 200
    assert "ENVIOR · Project Blueprint" in res_ui.text
    assert "Accessible Table" in res_ui.text
    assert "Contextual Inspector" in res_ui.text


def test_design_md_documents_ui09_blueprint() -> None:
    design_text = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "UI-09" in design_text
    assert "Interactive Architecture Blueprint" in design_text
    assert "--bg-canvas" in design_text
    assert "JetBrains Mono" in design_text
