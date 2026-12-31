"""Permanent regression guard for the ENVIOR Intelligence Library.

Prevents the recurring bug where the Intelligence Library silently truncates
to 50 capabilities because of default API pagination limits or missing
local-ingestion merges.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_capability_search_default_limit_exceeds_200() -> None:
    """GET /api/v1/capabilities must never default to 50 or cap at 200."""
    route_path = ROOT / "apps" / "control-plane" / "app" / "capability_routes.py"
    source = route_path.read_text(encoding="utf-8")
    assert "limit: int = Query(default=50," not in source, (
        "Regression: /api/v1/capabilities reverted to default=50, which truncates the 200+ Intelligence Library."
    )
    assert "default=500" in source
    assert "le=2000" in source


def test_dashboard_requests_full_capability_catalog() -> None:
    """Dashboard views must request ?limit=1000 instead of bare /api/v1/capabilities."""
    intel_view = (
        ROOT / "apps" / "dashboard" / "src" / "components" / "IntelligenceLibraryView.tsx"
    ).read_text(encoding="utf-8")
    assert "/api/v1/capabilities?limit=1000" in intel_view
    assert 'fetch("/api/v1/capabilities")' not in intel_view
    assert "mergeWithLocal" in intel_view

    assembly_view = (
        ROOT / "apps" / "dashboard" / "src" / "components" / "AssemblyFloorView.tsx"
    ).read_text(encoding="utf-8")
    assert "/api/v1/capabilities?limit=1000" in assembly_view
    assert 'fetch("/api/v1/capabilities")' not in assembly_view


def test_sync_script_reads_full_cloud_catalog() -> None:
    """sync_capabilities_to_cloud.py must fetch ?limit=1000 so it doesn't see only 50 cloud caps."""
    sync_script = (ROOT / "scripts" / "sync_capabilities_to_cloud.py").read_text(encoding="utf-8")
    assert "/api/v1/capabilities?limit=1000" in sync_script


def test_ingested_knowledge_library_has_over_200_capabilities() -> None:
    """Guard against accidental deletion/truncation of knowledge/ingestion/* capabilities."""
    ing_root = ROOT / "knowledge" / "ingestion"
    assert ing_root.is_dir(), "knowledge/ingestion directory is missing"

    total = 0
    for repo_dir in ing_root.iterdir():
        caps_file = repo_dir / "capabilities.json"
        if repo_dir.is_dir() and caps_file.exists():
            raw = json.loads(caps_file.read_text(encoding="utf-8"))
            cap_list = (
                raw.get("capabilities", [])
                if isinstance(raw, dict)
                else (raw if isinstance(raw, list) else [])
            )
            total += len(cap_list)

    assert total >= 200, f"Expected >= 200 ingested capabilities, found only {total}"


def test_dashboard_nav_has_no_duplicate_numbers_and_no_stale_48_fallback() -> None:
    """Guard against sidebar clutter/duplicate numbers and stale 48-capability fallbacks."""
    import re

    app_tsx = (ROOT / "apps" / "dashboard" / "src" / "App.tsx").read_text(encoding="utf-8")
    nav_nums = re.findall(r'num:\s*"([^"]+)"', app_tsx)
    assert len(nav_nums) == len(set(nav_nums)), f"Duplicate NAV_ITEMS numbers found: {nav_nums}"

    bento = (ROOT / "apps" / "dashboard" / "src" / "components" / "BentoOverview.tsx").read_text(
        encoding="utf-8"
    )
    agent_obs = (
        ROOT / "apps" / "dashboard" / "src" / "components" / "AgentObservatoryView.tsx"
    ).read_text(encoding="utf-8")
    assert "?? 48" not in bento
    assert "?? 48" not in agent_obs
