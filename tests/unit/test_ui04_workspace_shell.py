"""UI-04 — Persistent Workspace Shell unit, API, and frontend contract tests."""

from __future__ import annotations

from pathlib import Path

from app.workspace_shell_routes import reset_workspace_shell_engine
from fastapi.testclient import TestClient

from app.main import app as control_plane_app
from packages.common_models.workspace_shell import (
    ActivityFeedEntry,
    ActivityTab,
    ConnectionState,
    EvidenceStatus,
    InspectorEntityType,
    WorkspaceShellUpdateRequest,
)
from packages.foundry_ui.workspace_shell import (
    L3_VERIFIED_CAPABILITIES,
    WorkspaceShellEngine,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_l3_capabilities_reused_complete() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap_id in expected:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"


def test_workspace_shell_engine_preserves_project_context_across_updates() -> None:
    engine = WorkspaceShellEngine()
    initial = engine.get_state("ws-1")
    assert initial.left_rail_collapsed is False
    assert initial.inspector_open is False
    assert initial.bottom_drawer_open is False
    assert initial.bottom_active_tab == ActivityTab.ACTIVITY

    updated = engine.update_state(
        "ws-1",
        WorkspaceShellUpdateRequest(
            active_project_id="proj-42",
            active_section="intelligence-library",
            inspector_open=True,
            bottom_drawer_open=True,
            bottom_active_tab=ActivityTab.TASKS,
        ),
    )
    assert updated.active_project_id == "proj-42"
    assert updated.active_section == "intelligence-library"
    assert updated.inspector_open is True
    assert updated.bottom_drawer_open is True
    assert updated.bottom_active_tab == ActivityTab.TASKS

    # Switching sections and collapsing rail must preserve active_project_id & bottom tab
    switched = engine.update_state(
        "ws-1",
        WorkspaceShellUpdateRequest(
            active_section="agent-observatory",
            left_rail_collapsed=True,
            connection_state=ConnectionState.DEGRADED,
        ),
    )
    assert switched.active_project_id == "proj-42"
    assert switched.active_section == "agent-observatory"
    assert switched.left_rail_collapsed is True
    assert switched.bottom_active_tab == ActivityTab.TASKS
    assert switched.connection_state == ConnectionState.DEGRADED


def test_inspector_resolves_all_typed_entities_truthfully() -> None:
    engine = WorkspaceShellEngine()
    for entity_type in InspectorEntityType:
        payload = engine.resolve_inspector(
            entity_type=entity_type,
            entity_id=f"id-{entity_type.value}",
            attributes={"status": "not_run", "source_repository": "envior/core"},
        )
        assert payload.entity_type == entity_type
        assert payload.evidence_status == EvidenceStatus.NOT_RUN
        assert len(payload.fields) >= 4
        assert payload.links and payload.links[0]["href"].startswith("#/")

    verified_cap = engine.resolve_inspector(
        entity_type=InspectorEntityType.CAPABILITY,
        entity_id="cap-1",
        title="instructor-data-models",
        attributes={"maturity": "L3", "license": "MIT", "commit": "abc1234"},
    )
    assert verified_cap.evidence_status == EvidenceStatus.VERIFIED
    assert any(f.label == "License" and f.value == "MIT" for f in verified_cap.fields)

    failed_test = engine.resolve_inspector(
        entity_type=InspectorEntityType.FAILED_TEST,
        entity_id="test-99",
        attributes={"status": "failed", "failure_details": "AssertionError"},
    )
    assert failed_test.evidence_status == EvidenceStatus.FAILED


def test_filter_activity_entries_never_fabricates() -> None:
    engine = WorkspaceShellEngine()
    assert engine.filter_activity_entries([], tab=ActivityTab.ACTIVITY) == []

    entries = [
        ActivityFeedEntry(
            id="e1",
            tab=ActivityTab.TASKS,
            timestamp="2026-12-14T10:00:00Z",
            status="PASSED",
            actor="runner",
            project_id="p1",
            summary="Unit tests passed",
        ),
        ActivityFeedEntry(
            id="e2",
            tab=ActivityTab.CHANGES,
            timestamp="2026-12-14T10:01:00Z",
            status="RECORDED",
            actor="user",
            project_id="p2",
            summary="Updated project p2",
        ),
    ]
    tasks_p1 = engine.filter_activity_entries(entries, tab=ActivityTab.TASKS, project_id="p1")
    assert [e.id for e in tasks_p1] == ["e1"]
    assert engine.filter_activity_entries(entries, tab=ActivityTab.NOTIFICATIONS) == []


def test_control_plane_workspace_shell_api_endpoints() -> None:
    reset_workspace_shell_engine()
    client = TestClient(control_plane_app)

    caps_res = client.get("/api/v1/ux/workspace-shell/capabilities/l3")
    assert caps_res.status_code == 200
    assert "instructor-api-subsystem" in caps_res.json()

    state_res = client.get("/api/v1/ux/workspace-shell/state?workspace_id=test-ui04")
    assert state_res.status_code == 200
    assert state_res.json()["workspace_id"] == "test-ui04"

    patch_res = client.patch(
        "/api/v1/ux/workspace-shell/state?workspace_id=test-ui04",
        json={
            "active_project_id": "proj-1",
            "left_rail_collapsed": True,
            "inspector_open": True,
            "bottom_drawer_open": True,
            "bottom_active_tab": "logs",
        },
    )
    assert patch_res.status_code == 200
    patched = patch_res.json()
    assert patched["active_project_id"] == "proj-1"
    assert patched["left_rail_collapsed"] is True
    assert patched["inspector_open"] is True
    assert patched["bottom_active_tab"] == "logs"

    inspect_res = client.post(
        "/api/v1/ux/workspace-shell/inspector/resolve",
        json={
            "entity_type": "architecture_node",
            "entity_id": "node-api",
            "title": "Control Plane API",
            "attributes": {"purpose": "Authoritative API", "status": "verified"},
        },
    )
    assert inspect_res.status_code == 200
    assert inspect_res.json()["evidence_status"] == "verified"

    activity_res = client.get("/api/v1/ux/workspace-shell/activity?tab=changes&limit=10")
    assert activity_res.status_code == 200
    act_body = activity_res.json()
    assert act_body["simulated"] is False
    assert act_body["tab"] == "changes"
    assert isinstance(act_body["items"], list)


def test_dashboard_shell_and_design_md_contract() -> None:
    app_tsx = (REPO_ROOT / "apps" / "dashboard" / "src" / "App.tsx").read_text(encoding="utf-8")
    panels_tsx = (
        REPO_ROOT / "apps" / "dashboard" / "src" / "components" / "WorkspaceShellPanels.tsx"
    ).read_text(encoding="utf-8")
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")

    # 4-region shell wiring in App.tsx
    assert "ContextInspectorPanel" in app_tsx
    assert "BottomActivityDrawer" in app_tsx
    assert "CommandPalette" in app_tsx
    assert "leftRailCollapsed" in app_tsx
    assert "shell-breadcrumb" in app_tsx

    # All 5 spec activity tabs present in BottomActivityDrawer
    for tab in ("Activity", "Tasks", "Logs", "Changes", "Notifications"):
        assert tab in panels_tsx

    # Stitch Canvas DESIGN.md documents UI-04 shell
    assert "UI-04" in design_md
    assert "Persistent Workspace Shell" in design_md
