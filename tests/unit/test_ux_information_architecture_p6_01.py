"""Unit and API tests for P6-01 — UX Information Architecture and User Journeys."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.ux_information_architecture import (
    ConsolidationRule,
    DisclosureLevel,
    ExperienceMode,
    JourneyId,
    JourneyStep,
    NavigationGroup,
    PrimaryAction,
    ProgressiveDisclosureLayer,
    ScreenDefinition,
    UserJourneyMap,
)
from packages.foundry_ui.ux_information_architecture import (
    L3_VERIFIED_CAPABILITIES,
    UXInformationArchitectureRegistry,
    audit_information_architecture,
    build_ux_information_architecture,
    project_journey_disclosure,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE_DIR = REPO_ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.ux_ia_routes import reset_ux_ia_registry  # noqa: E402

from app.main import app  # noqa: E402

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

EXPECTED_JOURNEY_IDS = {
    "first-time-user",
    "create-new-project",
    "analyze-existing-repository",
    "explore-catalog-capabilities",
    "approve-architecture",
    "monitor-autonomous-build",
    "review-failed-verification",
    "inspect-source-provenance",
    "export-deliver-project",
    "improve-envior-itself",
}


@pytest.fixture(autouse=True)
def _reset_registry() -> None:
    reset_ux_ia_registry()


# ---------------------------------------------------------------------------
# 1. L3 capability reuse & canonical IA completeness
# ---------------------------------------------------------------------------


def test_l3_verified_capabilities_reused() -> None:
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == EXPECTED_L3_CAPABILITIES
    for cap_id, meta in L3_VERIFIED_CAPABILITIES.items():
        assert meta["maturity"] == "L3", f"{cap_id} must be L3"
        assert meta["role"].strip()


def test_canonical_ia_contains_all_ten_required_journeys() -> None:
    ia = build_ux_information_architecture()
    present_ids = {j.journey_id.value for j in ia.journeys}
    assert present_ids == EXPECTED_JOURNEY_IDS
    assert len(ia.journeys) == 10


def test_canonical_ia_passes_all_p6_01_acceptance_gates() -> None:
    ia = build_ux_information_architecture()
    audit = ia.audit
    assert audit.passed is True
    assert audit.violations == []
    assert audit.journey_count == 10
    assert audit.screen_count == len(ia.screens)
    assert audit.consolidation_count >= 5
    assert audit.single_primary_action_per_step is True
    assert audit.zero_redundant_navigation is True
    assert audit.zero_duplicate_status_surfaces is True
    assert audit.progressive_disclosure_complete is True
    assert audit.every_screen_maps_to_real_task is True


def test_every_journey_step_has_one_clear_primary_action_and_sequential_order() -> None:
    ia = build_ux_information_architecture()
    screen_ids = {s.screen_id for s in ia.screens}
    for journey in ia.journeys:
        assert len(journey.steps) >= 2
        orders = [s.order for s in journey.steps]
        assert orders == list(range(1, len(journey.steps) + 1))
        for step in journey.steps:
            assert step.screen_id in screen_ids
            assert step.primary_action.action_id
            assert step.primary_action.label
            assert step.primary_action.target_screen_id in screen_ids
            assert step.primary_action.api_endpoint.startswith("/")


def test_redundant_navigation_and_duplicate_status_surfaces_consolidated() -> None:
    ia = build_ux_information_architecture()
    kinds = {rule.surface_kind for rule in ia.consolidation_rules}
    assert "redundant_navigation" in kinds
    assert "duplicate_status_surface" in kinds
    status_surfaces = [s.canonical_status_surface for s in ia.screens]
    assert len(status_surfaces) == len(set(status_surfaces))
    route_hashes = [s.route_hash for s in ia.screens]
    assert len(route_hashes) == len(set(route_hashes))


# ---------------------------------------------------------------------------
# 2. Progressive disclosure projection
# ---------------------------------------------------------------------------


def test_progressive_disclosure_filters_technical_depth() -> None:
    registry = UXInformationArchitectureRegistry()
    journey = registry.get_journey("approve-architecture")
    assert journey is not None

    primary = project_journey_disclosure(journey, DisclosureLevel.PRIMARY)
    secondary = project_journey_disclosure(journey, DisclosureLevel.SECONDARY)
    expert = project_journey_disclosure(journey, DisclosureLevel.EXPERT)

    for step in primary.steps:
        assert step.summary
        assert step.builder_details == []
        assert step.expert_details == []

    for step in secondary.steps:
        assert step.summary
        assert len(step.builder_details) >= 1
        assert step.expert_details == []

    for step in expert.steps:
        assert step.summary
        assert len(step.builder_details) >= 1
        assert len(step.expert_details) >= 1


# ---------------------------------------------------------------------------
# 3. Validation & audit failure detection (negative tests)
# ---------------------------------------------------------------------------


def test_journey_model_rejects_non_sequential_step_orders() -> None:
    step = JourneyStep(
        step_id="bad-1",
        order=2,
        title="Out of order",
        user_goal="Test failure",
        screen_id="overview",
        primary_action=PrimaryAction(
            action_id="a1",
            label="Go",
            target_screen_id="overview",
            api_endpoint="/health",
            description="desc",
        ),
        disclosure=ProgressiveDisclosureLayer(
            summary="s",
            builder_details=["b"],
            expert_details=["e"],
        ),
        entry_criteria="in",
        exit_criteria="out",
    )
    with pytest.raises(ValidationError, match="sequential"):
        UserJourneyMap(
            journey_id=JourneyId.FIRST_TIME_USER,
            title="Bad Journey",
            persona="User",
            objective="Fail",
            recommended_mode=ExperienceMode.GUIDED,
            entry_screen_id="overview",
            completion_outcome="Done",
            steps=[step],
        )


def test_audit_detects_duplicate_status_surface_and_orphan_screen() -> None:
    ia = build_ux_information_architecture()
    orphan_screen = ScreenDefinition(
        screen_id="orphan-duplicate",
        label="Duplicate Status Screen",
        route_hash="#/orphan-duplicate",
        nav_group=NavigationGroup.OPERATE,
        primary_user_task="Unused screen",
        supported_journeys=[JourneyId.FIRST_TIME_USER],
        canonical_status_surface=ia.screens[0].canonical_status_surface,
        api_endpoints=["/health"],
    )
    audit = audit_information_architecture(
        screens=[*ia.screens, orphan_screen],
        journeys=ia.journeys,
        consolidation_rules=ia.consolidation_rules,
    )
    assert audit.passed is False
    assert audit.zero_duplicate_status_surfaces is False
    assert audit.every_screen_maps_to_real_task is False
    assert any("Duplicate canonical_status_surface" in v for v in audit.violations)
    assert any("Orphan screen 'orphan-duplicate'" in v for v in audit.violations)


def test_audit_detects_invalid_consolidation_target() -> None:
    ia = build_ux_information_architecture()
    bad_rule = ConsolidationRule(
        rule_id="CONSOL-BAD",
        legacy_surface="Ghost nav",
        surface_kind="redundant_navigation",
        consolidated_into_screen_id="nonexistent-screen",
        reason="Broken target",
    )
    audit = audit_information_architecture(
        screens=ia.screens,
        journeys=ia.journeys,
        consolidation_rules=[*ia.consolidation_rules, bad_rule],
    )
    assert audit.passed is False
    assert audit.zero_redundant_navigation is False
    assert any("CONSOL-BAD" in v for v in audit.violations)


# ---------------------------------------------------------------------------
# 4. FastAPI Control Plane API routes
# ---------------------------------------------------------------------------


def test_api_routes_expose_ia_journeys_screens_audit_and_disclosure() -> None:
    client = TestClient(app)

    caps_res = client.get("/api/v1/ux/information-architecture/capabilities/l3")
    assert caps_res.status_code == 200
    assert set(caps_res.json().keys()) == EXPECTED_L3_CAPABILITIES

    ia_res = client.get("/api/v1/ux/information-architecture")
    assert ia_res.status_code == 200
    ia_payload = ia_res.json()
    assert ia_payload["audit"]["passed"] is True
    assert len(ia_payload["journeys"]) == 10

    audit_res = client.get("/api/v1/ux/information-architecture/audit")
    assert audit_res.status_code == 200
    assert audit_res.json()["passed"] is True

    journeys_res = client.get("/api/v1/ux/information-architecture/journeys")
    assert journeys_res.status_code == 200
    assert {j["journey_id"] for j in journeys_res.json()} == EXPECTED_JOURNEY_IDS

    # Progressive disclosure query parameter
    primary_res = client.get(
        "/api/v1/ux/information-architecture/journeys/review-failed-verification?disclosure=primary"
    )
    assert primary_res.status_code == 200
    assert primary_res.json()["disclosure_level"] == "primary"
    assert primary_res.json()["steps"][0]["builder_details"] == []
    assert primary_res.json()["steps"][0]["expert_details"] == []

    expert_res = client.get(
        "/api/v1/ux/information-architecture/journeys/review-failed-verification?disclosure=expert"
    )
    assert expert_res.status_code == 200
    assert expert_res.json()["disclosure_level"] == "expert"
    assert len(expert_res.json()["steps"][0]["expert_details"]) >= 1

    # Screens & nav_group filter
    verify_screens = client.get("/api/v1/ux/information-architecture/screens?nav_group=verify")
    assert verify_screens.status_code == 200
    assert {s["screen_id"] for s in verify_screens.json()} == {"tests", "reports"}

    screen_res = client.get("/api/v1/ux/information-architecture/screens/overview")
    assert screen_res.status_code == 200
    assert screen_res.json()["canonical_status_surface"] == "workspace_command_status"

    consol_res = client.get("/api/v1/ux/information-architecture/consolidations")
    assert consol_res.status_code == 200
    assert len(consol_res.json()) >= 5

    # 404 handling
    assert (
        client.get("/api/v1/ux/information-architecture/journeys/does-not-exist").status_code == 404
    )
    assert (
        client.get("/api/v1/ux/information-architecture/screens/does-not-exist").status_code == 404
    )


def test_design_md_documents_p6_01_section() -> None:
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "UX Information Architecture & User Journeys (P6-01)" in design_md
    assert "/api/v1/ux/information-architecture" in design_md
