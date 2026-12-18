"""UI-01: Current-state UI audit completeness and evidence verification.

Validates that ``docs/ui/UI_CURRENT_STATE_AUDIT.md`` satisfies Section 2 of the
ENVIOR UI/UX Master Specification by checking:
1. Required inventory table schema (all 11 mandatory columns).
2. Full coverage of every SPA ``NAV_ITEMS`` route in ``apps/dashboard/src/App.tsx``.
3. Coverage of global overlays and orphaned components in ``apps/dashboard/src/components/``.
4. Coverage of all server-rendered HTML UI routes in ``apps/control-plane/app/``.
5. Explicit identification of simulated/hardcoded UI paths and duplicated views.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIT_DOC = REPO_ROOT / "docs" / "ui" / "UI_CURRENT_STATE_AUDIT.md"
DASHBOARD_SRC = REPO_ROOT / "apps" / "dashboard" / "src"

REQUIRED_COLUMNS = [
    "Route/view",
    "User purpose",
    "Current components",
    "Data source",
    "Actions",
    "State coverage",
    "Test coverage",
    "Status",
    "Target location",
    "Migration",
    "Risks",
]

SERVER_RENDERED_UI_ROUTES = [
    "/overview",
    "/ui/foundry-home",
    "/ui/agent-observatory",
    "/ui/verification-center",
    "/ui/cost-telemetry",
    "/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/ui",
    "/api/v1/ux/accessibility-benchmark/ui",
]


def _read_audit() -> str:
    assert AUDIT_DOC.exists(), f"Missing required UI-01 audit artifact: {AUDIT_DOC}"
    content = AUDIT_DOC.read_text(encoding="utf-8")
    assert len(content.strip()) > 1000, "UI_CURRENT_STATE_AUDIT.md appears incomplete"
    return content


def test_audit_contains_required_inventory_columns() -> None:
    """Section 2.2 requires all 11 inventory fields in the audit table."""
    content = _read_audit()
    header_pattern = "| " + " | ".join(REQUIRED_COLUMNS) + " |"
    normalized = re.sub(r"\s*\|\s*", " | ", content)
    for col in REQUIRED_COLUMNS:
        assert col in normalized, f"Missing required inventory column: {col}"
    assert "| Route/view | User purpose |" in normalized, (
        f"Inventory table header missing expected sequence: {header_pattern}"
    )


def test_audit_accounts_for_all_spa_nav_sections() -> None:
    """Every NAV_ITEMS route in App.tsx must appear in the UI-01 audit."""
    content = _read_audit()
    app_tsx = (DASHBOARD_SRC / "App.tsx").read_text(encoding="utf-8")
    nav_ids = re.findall(r"""\{\s*id:\s*"([a-z0-9-]+)",\s*num:""", app_tsx)
    assert len(nav_ids) >= 13, f"Expected at least 13 NAV_ITEMS in App.tsx, found {len(nav_ids)}"

    missing = [sec for sec in nav_ids if f"`#/{sec}`" not in content]
    assert not missing, f"SPA routes missing from UI_CURRENT_STATE_AUDIT.md: {missing}"


def test_audit_accounts_for_overlays_and_orphaned_components() -> None:
    """Mounted overlays and unmounted/orphaned components must be documented."""
    content = _read_audit()
    for component in ("AssistantDrawer", "CommandPalette", "AgyTerminalView"):
        assert (DASHBOARD_SRC / "components" / f"{component}.tsx").exists()
        assert component in content, f"Component {component} missing from UI-01 audit"


def test_audit_accounts_for_server_rendered_ui_routes() -> None:
    """All server-rendered HTML UI routes in control-plane must be inventoried."""
    content = _read_audit()
    missing = [route for route in SERVER_RENDERED_UI_ROUTES if route not in content]
    assert not missing, f"Server-rendered UI routes missing from UI-01 audit: {missing}"


def test_audit_flags_simulated_and_duplicated_surfaces() -> None:
    """Evidence rules require marking simulated data and duplicated views."""
    content = _read_audit().lower()
    assert "**simulated**" in content, "Audit must explicitly flag simulated views"
    assert "**duplicate**" in content or "duplicate / simulated" in content, (
        "Audit must explicitly flag duplicated views"
    )
    assert "42 ms" in content and "18.4%" in content, (
        "Audit must document hardcoded ObservabilityView KPI values"
    )
    assert "47.149.177.84/32" in content, (
        "Audit must document hardcoded CIDR in AssemblyFloorView"
    )


def test_ui_current_state_audit_verifier_module_and_l3_reuse() -> None:
    """Live UI-01 verifier module passes gate and reuses all 8 L3 capabilities."""
    from packages.foundry_ui.ui_current_state_audit import (
        EXPECTED_L3_CAPABILITY_IDS,
        build_ui_current_state_audit,
    )

    report = build_ui_current_state_audit(REPO_ROOT)
    assert report.gate_passed is True
    assert len(report.spa_nav_sections) >= 13
    assert "AgyTerminalView" in report.orphan_components
    assert "/overview" in report.server_rendered_html_routes
    assert "/ui/foundry-home" in report.server_rendered_html_routes
    assert "/ui/agent-observatory" in report.server_rendered_html_routes
    assert "/ui/verification-center" in report.server_rendered_html_routes
    assert "/ui/cost-telemetry" in report.server_rendered_html_routes
    assert set(report.reused_l3_capabilities) == set(EXPECTED_L3_CAPABILITY_IDS)


def test_design_md_documents_ui_01_baseline_tokens() -> None:
    """Root DESIGN.md must include the UI-01 audited token & layout baseline."""
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "UI-01 Current-State Audit & Token Baseline" in design_md
    assert "docs/ui/UI_CURRENT_STATE_AUDIT.md" in design_md
    assert "--bg-canvas: #0b0c0e" in design_md
    assert "--accent: #315c4b" in design_md
