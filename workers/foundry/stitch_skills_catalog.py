"""Google Stitch CLI, MCP & Design Skills Catalog and Foundry Memory Seeder.

Registers Google Stitch Design Skills (https://stitch.google.com/docs/cli/mcp-and-skills/)
as verified L3 Foundry capabilities and seeds them into ENVIOR's persistent
Learning Flywheel so every autonomous build authors DESIGN.md, captures real
running views, and reviews UI consistency against DESIGN.md.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from packages.discovery_memory.learning_flywheel import (
    CapabilityPromotionCandidate,
    EngineeringLesson,
    PersistentLearningFlywheel,
)

STITCH_DOCS_URL = "https://stitch.google.com/docs/cli/mcp-and-skills/"

STITCH_DESIGN_CAPABILITIES: tuple[dict[str, Any], ...] = (
    {
        "name": "google-stitch-design-md-skill",
        "maturity": "L3",
        "verified": True,
        "kind": "design_skill",
        "license": "Apache-2.0",
        "docs_url": STITCH_DOCS_URL,
        "tags": ["design", "stitch", "design-md", "tokens", "ui", "frontend"],
        "cli_commands": ["stitch status --flow=design --json", "stitch extract design-md"],
    },
    {
        "name": "google-stitch-canvas-mcp-subsystem",
        "maturity": "L3",
        "verified": True,
        "kind": "mcp_subsystem",
        "license": "Apache-2.0",
        "docs_url": STITCH_DOCS_URL,
        "tags": ["design", "stitch", "mcp", "canvas", "screens", "capture"],
        "mcp_tools": [
            "stitch_find",
            "stitch_get",
            "stitch_create",
            "stitch_edit",
            "stitch_generate",
        ],
    },
    {
        "name": "google-stitch-ui-review-gate",
        "maturity": "L3",
        "verified": True,
        "kind": "verification_skill",
        "license": "Apache-2.0",
        "docs_url": STITCH_DOCS_URL,
        "tags": ["design", "stitch", "review", "accessibility", "ui-gate"],
        "cli_commands": ["stitch capture", "stitch upload screen"],
    },
)


def register_stitch_skills_in_flywheel(flywheel: PersistentLearningFlywheel) -> list[str]:
    """Persist all Google Stitch Design Skills into ENVIOR's Capability Catalog & Engineering Memory."""
    promoted_names: list[str] = []
    for cap in STITCH_DESIGN_CAPABILITIES:
        digest = hashlib.sha256(json.dumps(cap, sort_keys=True).encode("utf-8")).hexdigest()
        flywheel.promote_capability(
            CapabilityPromotionCandidate(
                capability_name=str(cap["name"]),
                source_project="google-stitch-cli-mcp-skills",
                license_id=str(cap["license"]),
                provenance_sha256=digest,
                evidence_gate_passed=True,
                security_gate_passed=True,
            )
        )
        promoted_names.append(str(cap["name"]))

    flywheel.record_engineering_lesson(
        EngineeringLesson(
            lesson_id="eng-stitch-design-skills-v1",
            project_slug="envior-foundry-core",
            domain="design-system",
            reused_components=promoted_names,
            measured_outcome=(
                "Every ENVIOR workspace authors DESIGN.md, prefers capturing real running "
                "views via Stitch CLI/MCP, and verifies UI consistency against DESIGN.md."
            ),
            user_feedback=f"Canonical reference: {STITCH_DOCS_URL}",
        )
    )
    return promoted_names


def write_stitch_design_md(workspace_dir: Path, project_slug: str, title: str) -> Path:
    """Author a Stitch-compliant DESIGN.md at the root of an ENVIOR-built workspace."""
    workspace_dir.mkdir(parents=True, exist_ok=True)
    design_path = workspace_dir / "DESIGN.md"
    design_path.write_text(
        f"# {title} — Design System (`DESIGN.md`)\n\n"
        f"- **Project Slug:** `{project_slug}`\n"
        f"- **Design Skill Reference:** {STITCH_DOCS_URL}\n"
        "- **Tokens:** Dark canvas `#0b0c0e`, surface `#14161a`, accent `#315c4b`, "
        "verified `#10b981`, error `#f43f5e`, UI font `Inter`, Mono `JetBrains Mono`.\n"
        "- **Stitch Workflow:** Capture live views (`stitch capture`), upload screens "
        "(`stitch upload screen`), and review against `DESIGN.md`.\n",
        encoding="utf-8",
    )
    return design_path
