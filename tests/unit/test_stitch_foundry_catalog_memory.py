"""Tests verifying Google Stitch Design Skills are registered in ENVIOR Catalog & Memory."""

from __future__ import annotations

from pathlib import Path

from packages.discovery_memory.learning_flywheel import PersistentLearningFlywheel
from workers.foundry.stitch_skills_catalog import (
    STITCH_DESIGN_CAPABILITIES,
    STITCH_DOCS_URL,
    register_stitch_skills_in_flywheel,
    write_stitch_design_md,
)


def test_stitch_design_skills_persisted_in_foundry_catalog_and_memory(tmp_path: Path) -> None:
    db = tmp_path / "foundry_flywheel.db"
    fw1 = PersistentLearningFlywheel(db)
    promoted = register_stitch_skills_in_flywheel(fw1)
    assert len(promoted) == len(STITCH_DESIGN_CAPABILITIES)

    # Verify persistence across restart
    fw2 = PersistentLearningFlywheel(db)
    recalled = fw2.retrieve_lessons(domain="design-system")
    assert len(recalled["engineering_lessons"]) == 1
    assert STITCH_DOCS_URL in recalled["engineering_lessons"][0]["user_feedback"]
    cap_names = {c["capability_name"] for c in recalled["promoted_capabilities"]}
    assert "google-stitch-design-md-skill" in cap_names
    assert "google-stitch-canvas-mcp-subsystem" in cap_names
    assert "google-stitch-ui-review-gate" in cap_names

    design_file = write_stitch_design_md(tmp_path / "ws", "demo-app", "Demo App")
    assert design_file.exists()
    assert STITCH_DOCS_URL in design_file.read_text(encoding="utf-8")
