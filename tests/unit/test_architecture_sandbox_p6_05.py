"""Unit and API tests for P6-05 Architecture Sandbox & Assembly Floor."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from packages.common_models.architecture_sandbox import (
    CodeOrigin,
    DiagramEditOperation,
    DiagramEditRequest,
    EditMode,
)
from packages.foundry_ui.architecture_sandbox import (
    L3_VERIFIED_CAPABILITIES,
    ArchitectureSandboxService,
    render_architecture_sandbox_html,
)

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


def _load_control_plane_app():
    control_plane_dir = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
    if control_plane_dir not in sys.path:
        sys.path.insert(0, control_plane_dir)
    spec = importlib.util.spec_from_file_location(
        "control_plane_main_p6_05",
        Path(control_plane_dir) / "app" / "main.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app


def _make_session(svc: ArchitectureSandboxService):
    return svc.create_session(
        project_id="proj-p605",
        project_name="Billing & AI Extraction Platform",
        requirements=[
            "structured llm extraction api with schema validation",
            "vector search knowledge store",
            "stripe billing webhooks and email notifications",
            "feature flags for gradual rollout",
        ],
    )


def test_l3_verified_capabilities_seeded_on_assembly_floor() -> None:
    svc = ArchitectureSandboxService()
    caps = svc.list_l3_capabilities()
    assert set(caps.keys()) == EXPECTED_L3_CAPABILITIES
    floor_caps = {c.capability_id for c in svc.assembly_floor.list_capabilities()}
    assert EXPECTED_L3_CAPABILITIES.issubset(floor_caps)


def test_session_derives_diagram_views_and_alternatives_from_structured_data() -> None:
    svc = ArchitectureSandboxService()
    session = _make_session(svc)

    assert len(session.alternatives) >= 2
    assert session.plan_revision == 1
    assert len(session.diagram.nodes) > 0
    assert "flowchart LR" in session.diagram.mermaid
    for node in session.diagram.nodes:
        assert node.name in session.diagram.mermaid

    # Dependency and data-flow views derive from structured nodes and edges
    assert set(session.dependency_view.adjacency.keys()) == {n.id for n in session.diagram.nodes}
    assert len(session.data_flow_view.edges) == len(session.diagram.edges)
    assert "graph TD" in session.dependency_view.mermaid
    assert "flowchart LR" in session.data_flow_view.mermaid


def test_select_alternative_switches_active_option_and_recomputes_views() -> None:
    svc = ArchitectureSandboxService()
    session = _make_session(svc)
    other = next(a for a in session.alternatives if a.option_id != session.active_option_id)

    updated = svc.select_alternative(session.sandbox_id, other.option_id)
    assert updated.active_option_id == other.option_id
    assert updated.plan_revision == 2
    assert updated.edit_history[-1]["action"] == "select_alternative"
    assert len(updated.diagram.nodes) == other.component_count


def test_preview_only_edit_does_not_mutate_project_plan() -> None:
    svc = ArchitectureSandboxService()
    session = _make_session(svc)
    before_nodes = len(session.diagram.nodes)
    before_rev = session.plan_revision

    preview = svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_COMPONENT,
            mode=EditMode.PREVIEW_ONLY,
            component_id="email-worker",
            name="Resend Email Worker",
            node_type="worker",
            trust_zone="internal",
            capability_id="resend-python-container-blueprint",
        ),
    )

    assert preview.valid is True
    assert preview.applied_to_plan is False
    assert preview.mode == EditMode.PREVIEW_ONLY
    assert preview.plan_revision == before_rev
    assert "Preview-only" in preview.explanation
    assert preview.resulting_diagram is not None
    assert len(preview.resulting_diagram.nodes) == before_nodes + 1

    # Persisted session remains untouched
    persisted = svc.get_session(session.sandbox_id)
    assert persisted is not None
    assert persisted.plan_revision == before_rev
    assert len(persisted.diagram.nodes) == before_nodes


def test_commit_to_plan_updates_diagram_breakdown_and_file_links() -> None:
    svc = ArchitectureSandboxService()
    session = _make_session(svc)
    before_rev = session.plan_revision

    commit = svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_COMPONENT,
            mode=EditMode.COMMIT_TO_PLAN,
            component_id="flags-service",
            name="Unleash Feature Flags",
            node_type="service",
            trust_zone="internal",
            capability_id="unleash-client-python-container-blueprint",
        ),
    )

    assert commit.valid is True
    assert commit.applied_to_plan is True
    assert commit.plan_revision == before_rev + 1

    updated = svc.get_session(session.sandbox_id)
    assert updated is not None
    assert updated.plan_revision == before_rev + 1
    link = next((fl for fl in updated.file_links if fl.component_id == "flags-service"), None)
    assert link is not None
    assert link.origin == CodeOrigin.REUSED
    assert link.source_files == L3_VERIFIED_CAPABILITIES[
        "unleash-client-python-container-blueprint"
    ]["source_files"]
    assert any("flags_service" in f for f in link.generated_files)
    assert (
        updated.code_breakdown.reused_count
        + updated.code_breakdown.adapted_count
        + updated.code_breakdown.generated_count
        == updated.code_breakdown.total_components
    )


def test_invalid_changes_are_explained_and_never_mutate_plan() -> None:
    svc = ArchitectureSandboxService()
    session = _make_session(svc)
    existing_node = session.diagram.nodes[0]

    # 1. Duplicate component
    dup = svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_COMPONENT,
            mode=EditMode.COMMIT_TO_PLAN,
            component_id=existing_node.id,
            name="Duplicate",
        ),
    )
    assert dup.valid is False
    assert dup.applied_to_plan is False
    assert any("already exists" in e for e in dup.validation_errors)

    # 2. Unknown capability swap
    bad_cap = svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.SWAP_CAPABILITY,
            mode=EditMode.COMMIT_TO_PLAN,
            component_id=existing_node.id,
            capability_id="unverified-mystery-lib",
        ),
    )
    assert bad_cap.valid is False
    assert any("not an L3-verified" in e for e in bad_cap.validation_errors)

    # 3. Self-loop edge
    self_loop = svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_EDGE,
            mode=EditMode.COMMIT_TO_PLAN,
            source_id=existing_node.id,
            target_id=existing_node.id,
        ),
    )
    assert self_loop.valid is False
    assert any("Self-loop" in e for e in self_loop.validation_errors)

    # 4. Removing a component still referenced by an edge
    if session.diagram.edges:
        referenced_id = session.diagram.edges[0].source
        rem = svc.apply_edit(
            session.sandbox_id,
            DiagramEditRequest(
                operation=DiagramEditOperation.REMOVE_COMPONENT,
                mode=EditMode.COMMIT_TO_PLAN,
                component_id=referenced_id,
            ),
        )
        assert rem.valid is False
        assert any("active edges" in e for e in rem.validation_errors)

    # 5. Cycle creation rejected
    svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_COMPONENT,
            mode=EditMode.COMMIT_TO_PLAN,
            component_id="cyc-a",
            name="Cycle A",
        ),
    )
    svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_COMPONENT,
            mode=EditMode.COMMIT_TO_PLAN,
            component_id="cyc-b",
            name="Cycle B",
        ),
    )
    edge_ab = svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_EDGE,
            mode=EditMode.COMMIT_TO_PLAN,
            source_id="cyc-a",
            target_id="cyc-b",
            protocol="https",
        ),
    )
    assert edge_ab.valid is True
    edge_ba = svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_EDGE,
            mode=EditMode.COMMIT_TO_PLAN,
            source_id="cyc-b",
            target_id="cyc-a",
            protocol="https",
        ),
    )
    assert edge_ba.valid is False
    assert any("dependency cycle" in e for e in edge_ba.validation_errors)


def test_compatibility_warnings_for_unmet_dependency_and_plaintext_boundary() -> None:
    svc = ArchitectureSandboxService()
    session = _make_session(svc)

    # Add an external component and plaintext HTTP edge across trust boundary
    svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_COMPONENT,
            mode=EditMode.COMMIT_TO_PLAN,
            component_id="public-gateway",
            name="Public Gateway",
            trust_zone="public",
        ),
    )
    svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_COMPONENT,
            mode=EditMode.COMMIT_TO_PLAN,
            component_id="internal-vault",
            name="Internal Vault",
            trust_zone="restricted",
        ),
    )
    preview = svc.apply_edit(
        session.sandbox_id,
        DiagramEditRequest(
            operation=DiagramEditOperation.ADD_EDGE,
            mode=EditMode.PREVIEW_ONLY,
            source_id="public-gateway",
            target_id="internal-vault",
            protocol="http",
            data_classification="confidential",
        ),
    )
    assert preview.valid is True
    assert any("plaintext HTTP" in w.reason for w in preview.added_warnings)


def test_html_renderer_includes_stitch_tokens_and_file_links() -> None:
    svc = ArchitectureSandboxService()
    session = _make_session(svc)
    html_doc = render_architecture_sandbox_html(session)
    assert "Architecture Sandbox &amp; Assembly Floor" in html_doc
    assert "--bg-canvas: #0b0c0e" in html_doc
    assert "--accent: #315c4b" in html_doc
    assert "Assembly Floor File Links" in html_doc


def test_control_plane_api_routes_end_to_end() -> None:
    app = _load_control_plane_app()
    from app.architecture_sandbox_routes import reset_architecture_sandbox_service

    reset_architecture_sandbox_service()
    client = TestClient(app)

    # L3 capabilities endpoint
    caps_resp = client.get("/api/v1/ux/architecture-sandbox/capabilities/l3")
    assert caps_resp.status_code == 200
    assert set(caps_resp.json().keys()) == EXPECTED_L3_CAPABILITIES

    # Create session
    create_resp = client.post(
        "/api/v1/ux/architecture-sandbox/sessions",
        json={
            "project_id": "proj-api-p605",
            "project_name": "API Sandbox Project",
            "requirements": ["structured extraction api", "billing webhooks"],
        },
    )
    assert create_resp.status_code == 201
    data = create_resp.json()
    sandbox_id = data["sandbox_id"]

    # Retrieve session, views, warnings, assembly, and UI
    assert client.get(f"/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}").status_code == 200
    assert (
        client.get(
            f"/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/views/dependencies"
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/views/data-flow"
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/warnings"
        ).status_code
        == 200
    )
    assembly_resp = client.get(f"/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/assembly")
    assert assembly_resp.status_code == 200
    assert "code_breakdown" in assembly_resp.json()
    assert "file_links" in assembly_resp.json()

    ui_resp = client.get(f"/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/ui")
    assert ui_resp.status_code == 200
    assert "text/html" in ui_resp.headers["content-type"]

    # Preview edit via API
    edit_resp = client.post(
        f"/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/edits",
        json={
            "operation": "add_component",
            "mode": "preview_only",
            "component_id": "stripe-billing",
            "name": "Stripe Billing API",
            "capability_id": "stripe-python-api-subsystem",
        },
    )
    assert edit_resp.status_code == 200
    assert edit_resp.json()["valid"] is True
    assert edit_resp.json()["applied_to_plan"] is False

    # 404 on unknown session
    assert client.get("/api/v1/ux/architecture-sandbox/sessions/does-not-exist").status_code == 404
