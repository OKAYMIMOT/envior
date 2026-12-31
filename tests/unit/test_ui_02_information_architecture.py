"""Unit and API tests for UI-02 — Information Architecture & Route Map."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.ux_information_architecture import (
    RouteMapEntry,
    RouteMigrationDisposition,
    TargetDestination,
)
from packages.foundry_ui.ux_information_architecture import (
    ALL_17_DASHBOARD_SECTIONS,
    L3_VERIFIED_CAPABILITIES,
    PRIMARY_TARGET_DESTINATIONS,
    UXInformationArchitectureRegistry,
    audit_route_map,
    build_route_map,
    build_ux_information_architecture,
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


@pytest.fixture(autouse=True)
def _reset_registry() -> None:
    reset_ux_ia_registry()


# ---------------------------------------------------------------------------
# 1. Reuse & Route Map Completeness
# ---------------------------------------------------------------------------


def test_ui_02_reuses_all_eight_l3_capabilities() -> None:
    route_map = build_route_map()
    assert route_map.pr_code == "UI-02"
    assert set(route_map.l3_reused_capabilities.keys()) == EXPECTED_L3_CAPABILITIES
    assert route_map.l3_reused_capabilities == L3_VERIFIED_CAPABILITIES


def test_ui_02_maps_every_nav_item_from_dashboard_app_tsx() -> None:
    """Verify 100% of NAV_ITEMS in apps/dashboard/src/App.tsx are mapped in UI-02."""
    app_tsx = (REPO_ROOT / "apps" / "dashboard" / "src" / "App.tsx").read_text(encoding="utf-8")
    actual_nav_ids = re.findall(r"""\{\s*id:\s*"([a-z0-9-]+)",\s*num:""", app_tsx)
    assert len(actual_nav_ids) >= 8
    assert (set(actual_nav_ids) - {"self-build"}).issubset(set(ALL_17_DASHBOARD_SECTIONS))

    registry = UXInformationArchitectureRegistry()
    for sec in actual_nav_ids:
        entry = registry.resolve_legacy_route(f"#/{sec}")
        assert entry is not None, f"Dashboard section '#/{sec}' missing from UI-02 route map"
        assert entry.surface_type == "dashboard_hash"
        assert entry.breadcrumbs
        assert entry.deep_link_pattern
        assert entry.backend_endpoints


def test_ui_02_route_map_audit_passes_all_gates() -> None:
    route_map = build_route_map()
    audit = route_map.audit
    assert audit.passed is True
    assert audit.violations == []
    assert audit.dashboard_sections_mapped == 17
    assert audit.server_ui_routes_mapped == 6
    assert audit.total_routes == 23
    assert audit.all_five_destinations_covered is True
    assert audit.zero_unmapped_legacy_routes is True
    assert audit.zero_orphan_canonical_screens is True
    assert audit.settings_non_competing is True
    assert audit.deep_links_defined is True


def test_ui_02_primary_and_utility_destinations() -> None:
    route_map = build_route_map()
    assert tuple(route_map.primary_destinations) == PRIMARY_TARGET_DESTINATIONS
    assert [d.value for d in route_map.primary_destinations] == [
        "home",
        "build",
        "intelligence",
        "observatory",
        "evolution",
    ]
    assert route_map.utility_destinations == [TargetDestination.UTILITY]

    registry = UXInformationArchitectureRegistry()
    settings_entry = registry.resolve_legacy_route("settings")
    assert settings_entry is not None
    assert settings_entry.target_destination == TargetDestination.UTILITY


# ---------------------------------------------------------------------------
# 2. Negative Audit Detection
# ---------------------------------------------------------------------------


def test_audit_route_map_flags_unmapped_dashboard_section_and_orphan_screen() -> None:
    ia = build_ux_information_architecture()
    route_map = build_route_map(screens=ia.screens)
    trimmed = [r for r in route_map.routes if r.legacy_route != "#/settings"]

    bad_audit = audit_route_map(routes=trimmed, screens=ia.screens)
    assert bad_audit.passed is False
    assert bad_audit.zero_unmapped_legacy_routes is False
    assert bad_audit.zero_orphan_canonical_screens is False
    assert bad_audit.settings_non_competing is False
    assert any("settings" in v for v in bad_audit.violations)


def test_audit_route_map_flags_settings_in_primary_destination() -> None:
    ia = build_ux_information_architecture()
    route_map = build_route_map(screens=ia.screens)
    mutated = [
        RouteMapEntry(
            **{
                **r.model_dump(),
                "target_destination": TargetDestination.HOME,
            }
        )
        if r.canonical_screen_id == "settings"
        else r
        for r in route_map.routes
    ]
    bad_audit = audit_route_map(routes=mutated, screens=ia.screens)
    assert bad_audit.passed is False
    assert bad_audit.settings_non_competing is False


# ---------------------------------------------------------------------------
# 3. FastAPI Control Plane Endpoints
# ---------------------------------------------------------------------------


def test_route_map_api_endpoints() -> None:
    client = TestClient(app)

    resp = client.get("/api/v1/ux/information-architecture/route-map")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["pr_code"] == "UI-02"
    assert payload["audit"]["passed"] is True
    assert payload["audit"]["total_routes"] == 23

    intel_resp = client.get(
        "/api/v1/ux/information-architecture/route-map/routes",
        params={"destination": "intelligence"},
    )
    assert intel_resp.status_code == 200
    intel_routes = intel_resp.json()
    assert {r["canonical_screen_id"] for r in intel_routes} == {
        "software-galaxy",
        "intelligence-library",
    }

    server_resp = client.get(
        "/api/v1/ux/information-architecture/route-map/routes",
        params={"surface_type": "server_ui"},
    )
    assert server_resp.status_code == 200
    assert len(server_resp.json()) == 6

    resolve_resp = client.get(
        "/api/v1/ux/information-architecture/route-map/resolve",
        params={"legacy_route": "#/environments"},
    )
    assert resolve_resp.status_code == 200
    resolved = resolve_resp.json()
    assert resolved["target_destination"] == "build"
    assert resolved["canonical_route"] == "#/previews"
    assert resolved["disposition"] == RouteMigrationDisposition.CONSOLIDATE.value

    missing_resp = client.get(
        "/api/v1/ux/information-architecture/route-map/resolve",
        params={"legacy_route": "#/nonexistent-view"},
    )
    assert missing_resp.status_code == 404


# ---------------------------------------------------------------------------
# 4. Documentation & DESIGN.md Integrity
# ---------------------------------------------------------------------------


def test_ui_02_documentation_and_design_md_present() -> None:
    ia_doc = REPO_ROOT / "docs" / "ui" / "UI_INFORMATION_ARCHITECTURE.md"
    assert ia_doc.is_file()
    ia_text = ia_doc.read_text(encoding="utf-8")
    assert "UI-02" in ia_text
    assert "/api/v1/ux/information-architecture/route-map" in ia_text

    design_md = REPO_ROOT / "DESIGN.md"
    assert design_md.is_file()
    design_text = design_md.read_text(encoding="utf-8")
    assert "UI-02" in design_text
    assert "Non-Competing Utility Rail" in design_text
