"""Unit and API tests for P6-02 — Guided, Builder, and Expert modes."""

from __future__ import annotations

from app.ux_modes_routes import reset_ux_modes_engine
from fastapi.testclient import TestClient

from app.main import app as control_plane_app
from packages.common_models.experience_modes import (
    BackendConnectivityStatus,
    ModeFeatureId,
    WorkflowContextUpdateRequest,
)
from packages.common_models.project_state import ProjectLifecycleState
from packages.common_models.rbac import Permission, Role
from packages.common_models.ux_information_architecture import (
    DisclosureLevel,
    ExperienceMode,
)
from packages.foundry_ui.experience_modes import (
    GUIDED_CONSEQUENTIAL_CHOICES,
    GUIDED_RECOMMENDED_DEFAULTS,
    ExperienceModeEngine,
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


def test_mode_profiles_define_guided_builder_and_expert_progressively() -> None:
    engine = ExperienceModeEngine()
    profiles = {p.mode: p for p in engine.list_profiles()}

    assert set(profiles.keys()) == {
        ExperienceMode.GUIDED,
        ExperienceMode.BUILDER,
        ExperienceMode.EXPERT,
    }

    guided = profiles[ExperienceMode.GUIDED]
    builder = profiles[ExperienceMode.BUILDER]
    expert = profiles[ExperienceMode.EXPERT]

    assert guided.disclosure_level == DisclosureLevel.PRIMARY
    assert builder.disclosure_level == DisclosureLevel.SECONDARY
    assert expert.disclosure_level == DisclosureLevel.EXPERT

    # Guided mode has plain-language intake, defaults, small consequential choices, approvals
    assert set(guided.features) == {
        ModeFeatureId.PLAIN_LANGUAGE_INTAKE,
        ModeFeatureId.RECOMMENDED_DEFAULTS,
        ModeFeatureId.CONSEQUENTIAL_CHOICES,
        ModeFeatureId.APPROVALS_AND_PROGRESS,
    }
    assert guided.max_consequential_choices is not None
    assert len(GUIDED_CONSEQUENTIAL_CHOICES) <= guided.max_consequential_choices
    assert len(GUIDED_RECOMMENDED_DEFAULTS) >= 3

    # Builder mode includes requirements, architecture, catalog, tasks, previews, evidence
    assert {
        ModeFeatureId.REQUIREMENTS_EDITOR,
        ModeFeatureId.ARCHITECTURE_WORKSPACE,
        ModeFeatureId.CAPABILITY_CATALOG,
        ModeFeatureId.TASK_PLANNER,
        ModeFeatureId.LIVE_PREVIEWS,
        ModeFeatureId.VERIFICATION_EVIDENCE,
    }.issubset(set(builder.features))

    # Expert mode includes logs, traces, model routing, config, API details, advanced controls
    assert {
        ModeFeatureId.RAW_LOGS,
        ModeFeatureId.DISTRIBUTED_TRACES,
        ModeFeatureId.MODEL_ROUTING,
        ModeFeatureId.RUNTIME_CONFIGURATION,
        ModeFeatureId.API_DETAILS,
        ModeFeatureId.ADVANCED_CONTROLS,
    }.issubset(set(expert.features))

    # Progressive screen expansion: Guided < Builder < Expert
    assert set(guided.visible_screens).issubset(set(builder.visible_screens))
    assert set(builder.visible_screens).issubset(set(expert.visible_screens))
    assert len(guided.visible_screens) < len(builder.visible_screens) < len(expert.visible_screens)


def test_modes_share_same_project_state_and_rbac_permissions() -> None:
    engine = ExperienceModeEngine()
    pid = "proj-shared-state"
    engine.get_or_create_session(
        pid,
        role=Role.READ_ONLY_VIEWER,
        is_project_member=True,
        project_lifecycle_state=ProjectLifecycleState.VERIFYING,
        initial_mode=ExperienceMode.GUIDED,
    )

    projections = {}
    for mode in (ExperienceMode.GUIDED, ExperienceMode.BUILDER, ExperienceMode.EXPERT):
        engine.switch_mode(pid, mode)
        projections[mode] = engine.get_projection(pid)

    # Identical lifecycle state and RBAC permissions across all modes
    for mode, proj in projections.items():
        assert proj.session.project_lifecycle_state == ProjectLifecycleState.VERIFYING
        assert proj.session.role == Role.READ_ONLY_VIEWER
        assert proj.effective_permissions == [Permission.PROJECT_READ]
        # Read-only viewer cannot access INFRA_MANAGE or PROJECT_CREATE even in Expert mode
        feat_map = {f.feature_id: f for f in proj.features}
        assert not feat_map[ModeFeatureId.PLAIN_LANGUAGE_INTAKE].permitted
        assert not feat_map[ModeFeatureId.PLAIN_LANGUAGE_INTAKE].available
        assert not feat_map[ModeFeatureId.ADVANCED_CONTROLS].permitted
        assert not feat_map[ModeFeatureId.ADVANCED_CONTROLS].available
        assert mode == proj.session.active_mode


def test_switching_modes_preserves_user_input_and_workflow_context() -> None:
    engine = ExperienceModeEngine()
    pid = "proj-context-preserve"
    engine.get_or_create_session(pid, role=Role.PROJECT_ADMIN, initial_mode=ExperienceMode.GUIDED)

    engine.update_context(
        pid,
        WorkflowContextUpdateRequest(
            active_screen_id="projects",
            active_journey_id="create-new-project",
            intake_prompt="Build a compliant vendor onboarding workflow",
            project_name="Vendor Gate",
            project_slug="vendor-gate",
            selected_choices={
                "delivery_target": "Staging Environment",
                "data_sensitivity": "Customer PII (Strict Isolation)",
            },
            pending_approval_ids=["apr-arch-01"],
            unsaved_form_fields={"owner_team": "security-ops", "region": "us-west-2"},
            selected_environment_id="env-001",
            notes="Keep draft intact across modes",
        ),
    )

    guided_ctx = engine.get_projection(pid).session.context.model_dump()

    engine.switch_mode(pid, ExperienceMode.BUILDER)
    builder_proj = engine.get_projection(pid)
    assert builder_proj.session.context.model_dump() == guided_ctx

    engine.switch_mode(pid, ExperienceMode.EXPERT)
    expert_proj = engine.get_projection(pid)
    assert expert_proj.session.context.model_dump() == guided_ctx

    engine.switch_mode(pid, ExperienceMode.GUIDED)
    returned_proj = engine.get_projection(pid)
    assert returned_proj.session.context.model_dump() == guided_ctx
    assert len(returned_proj.session.mode_switch_history) == 3
    checksums = {rec.context_checksum for rec in returned_proj.session.mode_switch_history}
    assert len(checksums) == 1


def test_no_feature_is_falsely_available_when_backend_disconnected() -> None:
    engine = ExperienceModeEngine()
    pid = "proj-connectivity"
    engine.get_or_create_session(pid, role=Role.PLATFORM_ADMIN, initial_mode=ExperienceMode.EXPERT)

    # Disconnect previews and audit events
    engine.set_backend_connectivity("/api/v1/builds", BackendConnectivityStatus.DISCONNECTED)
    engine.set_backend_connectivity("/api/v1/audit-events", BackendConnectivityStatus.UNCONFIGURED)

    for mode in (ExperienceMode.GUIDED, ExperienceMode.BUILDER, ExperienceMode.EXPERT):
        engine.switch_mode(pid, mode)
        proj = engine.get_projection(pid)
        feat_map = {f.feature_id: f for f in proj.features}

        previews = feat_map[ModeFeatureId.LIVE_PREVIEWS]
        assert previews.backend_connected is False
        assert previews.available is False
        assert previews.unavailable_reason == "backend_disconnected"
        assert ModeFeatureId.LIVE_PREVIEWS not in proj.available_feature_ids

        raw_logs = feat_map[ModeFeatureId.RAW_LOGS]
        assert raw_logs.backend_connected is False
        assert raw_logs.available is False
        assert raw_logs.unavailable_reason == "backend_unconfigured"
        assert ModeFeatureId.RAW_LOGS not in proj.available_feature_ids


def test_sync_connected_routes_matches_live_control_plane_openapi() -> None:
    engine = ExperienceModeEngine()
    openapi_paths = set(control_plane_app.openapi().get("paths", {}).keys()) | {"/openapi.json"}
    status_map = engine.sync_connected_routes(openapi_paths)

    disconnected = [
        ep for ep, st in status_map.items() if st != BackendConnectivityStatus.CONNECTED
    ]
    assert not disconnected, f"Feature endpoints missing from Control Plane OpenAPI: {disconnected}"


def test_acceptance_audit_passes_all_p6_02_gates() -> None:
    engine = ExperienceModeEngine()
    audit = engine.run_acceptance_audit()

    assert audit.passed is True
    assert audit.shared_project_state_and_permissions is True
    assert audit.context_preserved_across_mode_switches is True
    assert audit.no_false_availability_when_backend_disconnected is True
    assert audit.guided_mode_complete is True
    assert audit.builder_mode_complete is True
    assert audit.expert_mode_complete is True
    assert audit.violations == []


def test_control_plane_ux_modes_api_end_to_end() -> None:
    reset_ux_modes_engine()
    client = TestClient(control_plane_app)

    # 1. List modes & verify L3 capabilities reused
    resp = client.get("/api/v1/ux/modes")
    assert resp.status_code == 200
    body = resp.json()
    assert [m["mode"] for m in body["modes"]] == ["guided", "builder", "expert"]
    assert EXPECTED_L3_CAPABILITIES.issubset(set(body["l3_reused_capabilities"].keys()))

    # 2. Audit endpoint passes
    audit_resp = client.get("/api/v1/ux/modes/audit")
    assert audit_resp.status_code == 200
    assert audit_resp.json()["passed"] is True

    # 3. Initialize session in Guided mode & save user input
    init_resp = client.get(
        "/api/v1/ux/modes/sessions/proj-api-1",
        params={"role": "project_admin", "mode": "guided"},
    )
    assert init_resp.status_code == 200
    assert init_resp.json()["session"]["active_mode"] == "guided"

    ctx_resp = client.patch(
        "/api/v1/ux/modes/sessions/proj-api-1/context",
        json={
            "intake_prompt": "Create a real-time order tracker",
            "project_name": "Order Pulse",
            "selected_choices": {"delivery_target": "Exportable Source Bundle"},
        },
    )
    assert ctx_resp.status_code == 200
    assert ctx_resp.json()["session"]["context"]["project_name"] == "Order Pulse"

    # 4. Switch to Builder and Expert -> context & permissions preserved
    sw_builder = client.post(
        "/api/v1/ux/modes/sessions/proj-api-1/switch",
        json={"target_mode": "builder"},
    )
    assert sw_builder.status_code == 200
    assert sw_builder.json()["session"]["active_mode"] == "builder"
    assert (
        sw_builder.json()["session"]["context"]["intake_prompt"]
        == "Create a real-time order tracker"
    )

    sw_expert = client.post(
        "/api/v1/ux/modes/sessions/proj-api-1/switch",
        json={"target_mode": "expert"},
    )
    assert sw_expert.status_code == 200
    assert sw_expert.json()["session"]["active_mode"] == "expert"
    assert sw_expert.json()["session"]["context"]["project_name"] == "Order Pulse"
    assert sw_expert.json()["effective_permissions"] == sw_builder.json()["effective_permissions"]

    # 5. Disconnect backend route -> truthfully unavailable
    conn_resp = client.post(
        "/api/v1/ux/modes/connectivity",
        json={"endpoint": "/api/v1/architecture/options", "status": "disconnected"},
    )
    assert conn_resp.status_code == 200

    after_disc = client.get("/api/v1/ux/modes/sessions/proj-api-1")
    assert after_disc.status_code == 200
    assert "architecture_workspace" not in after_disc.json()["available_feature_ids"]
    reset_ux_modes_engine()
