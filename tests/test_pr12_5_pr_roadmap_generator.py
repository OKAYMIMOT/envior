"""Tests for PR 12.5: PR roadmap generator."""

from __future__ import annotations

from pathlib import Path

from workers.foundry.architecture_alternatives import L3_VERIFIED_CAPABILITIES
from workers.foundry.pr_roadmap_generator import (
    generate_pr_roadmap,
    match_l3_capabilities,
    parse_pr_backlog,
    render_roadmap_markdown,
)


def test_generate_pr_roadmap_from_project_inbox(tmp_path: Path) -> None:
    prs_dir = Path("project-inbox/prs")
    roadmap_dir = Path("project-inbox/roadmap")
    if not (prs_dir / "DISCOVERY_NETWORK_ENVIOR_PR_BACKLOG.md").exists():
        prs_dir = tmp_path / "prs"
        roadmap_dir = tmp_path / "roadmap"
        prs_dir.mkdir(parents=True, exist_ok=True)
        roadmap_dir.mkdir(parents=True, exist_ok=True)
        backlog_lines = [
            "# Project 0 — Stabilization\n",
        ]
        for idx in range(1, 12):
            pr_id = "0.1" if idx == 1 else f"1.{idx}"
            backlog_lines.append(
                f"### PR {pr_id} — Vector search and billing API {idx}\n"
                "- Integrate vector-db retrieval and stripe billing.\n"
                "**Acceptance**\n"
                "- Endpoints return 200.\n"
            )
        (prs_dir / "DISCOVERY_NETWORK_ENVIOR_PR_BACKLOG.md").write_text(
            "\n".join(backlog_lines), encoding="utf-8"
        )
        (roadmap_dir / "MASTER_ROADMAP.md").write_text(
            "# Discovery Network + ENVIOR — Master Roadmap\n\n## Phase 1\n- Core stabilization.\n",
            encoding="utf-8",
        )

    roadmap = generate_pr_roadmap(
        prs_dir=str(prs_dir),
        roadmap_dir=str(roadmap_dir),
    )

    assert "DISCOVERY_NETWORK_ENVIOR_PR_BACKLOG.md" in roadmap["pr_sources"]
    assert len(roadmap["roadmap_sources"]) >= 1
    assert any(
        src["title"] == "Discovery Network + ENVIOR — Master Roadmap"
        for src in roadmap["roadmap_sources"]
    )
    assert roadmap["summary"]["total_projects"] >= 1
    assert roadmap["summary"]["total_prs"] >= 10
    assert roadmap["summary"]["verified_pool_size"] == len(L3_VERIFIED_CAPABILITIES)
    assert roadmap["summary"]["prs_with_l3_reuse"] >= 1
    assert len(roadmap["summary"]["unique_l3_capabilities_reused"]) >= 1

    first_pr = roadmap["prs"][0]
    assert first_pr["pr_id"] == "0.1"
    assert first_pr["priority_order"] == 1
    assert len(first_pr["acceptance_criteria"]) >= 1


def test_parse_and_render_with_l3_capability_matching(tmp_path: Path) -> None:
    prs_dir = tmp_path / "prs"
    roadmap_dir = tmp_path / "roadmap"
    prs_dir.mkdir()
    roadmap_dir.mkdir()

    (roadmap_dir / "MASTER.md").write_text(
        "# Test Master Roadmap\n\n## 1. Phase One\n## 2. Phase Two\n",
        encoding="utf-8",
    )
    (prs_dir / "BACKLOG.md").write_text(
        "# Project 1 — Core Platform\n\n"
        "### PR 1.1 — Vector search and billing API\n"
        "- Integrate vector-db retrieval and stripe billing.\n"
        "**Acceptance**\n"
        "- Endpoints return 200.\n",
        encoding="utf-8",
    )

    roadmap = generate_pr_roadmap(prs_dir=prs_dir, roadmap_dir=roadmap_dir)
    assert roadmap["summary"]["total_projects"] == 1
    assert roadmap["summary"]["total_prs"] == 1

    reused = set(roadmap["prs"][0]["reused_capabilities"])
    assert "qdrant-client-data-models" in reused
    assert "stripe-python-api-subsystem" in reused

    md = render_roadmap_markdown(roadmap)
    assert "# Generated PR Roadmap" in md
    assert "PR 1.1" in md


def test_match_l3_capabilities_ignores_unverified() -> None:
    pool = [
        {
            "name": "unverified-billing",
            "maturity": "L3",
            "verified": False,
            "tags": ["billing"],
        },
        {
            "name": "stripe-python-api-subsystem",
            "maturity": "L3",
            "verified": True,
            "tags": ["billing"],
        },
    ]
    matched = match_l3_capabilities("billing", capabilities=pool)
    assert [c["name"] for c in matched] == ["stripe-python-api-subsystem"]


def test_generate_pr_roadmap_missing_dirs(tmp_path: Path) -> None:
    roadmap = generate_pr_roadmap(
        prs_dir=tmp_path / "missing_prs",
        roadmap_dir=tmp_path / "missing_roadmap",
    )
    assert roadmap["summary"]["total_projects"] == 0
    assert roadmap["summary"]["total_prs"] == 0
    assert parse_pr_backlog("")["prs"] == []
