"""PR 12.5: PR roadmap generator.

Generates a structured PR execution roadmap from markdown files in
``project-inbox/prs/`` and ``project-inbox/roadmap/``, reusing L3-verified
ENVIOR capabilities from ``workers.foundry.architecture_alternatives``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from workers.foundry.architecture_alternatives import L3_VERIFIED_CAPABILITIES

_PROJECT_RE = re.compile(r"^#\s+Project\s+(\d+)\s+[—-]\s+(.+)$")
_PR_RE = re.compile(r"^###\s+PR\s+([0-9]+(?:\.[0-9]+)*)\s+[—-]\s+(.+)$")
_SECTION_RE = re.compile(r"^##\s+(.+)$")
_TITLE_RE = re.compile(r"^#\s+(.+)$")


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def match_l3_capabilities(
    text: str,
    capabilities: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return L3-verified capabilities whose name/tags match ``text``."""
    pool = capabilities if capabilities is not None else L3_VERIFIED_CAPABILITIES
    tokens = _tokenize(text)
    matched: list[dict[str, Any]] = []
    for cap in pool:
        if not cap.get("verified") or cap.get("maturity") != "L3":
            continue
        cap_tokens = _tokenize(cap["name"]) | {
            t.lower() for tag in cap.get("tags", []) for t in _tokenize(tag)
        }
        if tokens & cap_tokens:
            matched.append(cap)
    return matched


def parse_pr_backlog(markdown: str, source_name: str = "") -> dict[str, Any]:
    """Parse a PR backlog markdown document into projects and PRs."""
    projects: list[dict[str, Any]] = []
    prs: list[dict[str, Any]] = []
    current_project: dict[str, Any] | None = None
    current_pr: dict[str, Any] | None = None
    in_acceptance = False

    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        proj_match = _PROJECT_RE.match(line)
        if proj_match:
            in_acceptance = False
            current_pr = None
            current_project = {
                "project_id": proj_match.group(1),
                "title": proj_match.group(2).strip(),
                "source": source_name,
            }
            projects.append(current_project)
            continue

        pr_match = _PR_RE.match(line)
        if pr_match:
            in_acceptance = False
            current_pr = {
                "pr_id": pr_match.group(1),
                "title": pr_match.group(2).strip(),
                "project_id": current_project["project_id"] if current_project else None,
                "project_title": current_project["title"] if current_project else None,
                "details": [],
                "acceptance_criteria": [],
                "source": source_name,
            }
            prs.append(current_pr)
            continue

        if current_pr is not None:
            if line.startswith("**Acceptance**"):
                in_acceptance = True
                continue
            if line.startswith("- "):
                item = line[2:].strip()
                if in_acceptance:
                    current_pr["acceptance_criteria"].append(item)
                else:
                    current_pr["details"].append(item)

    return {"source": source_name, "projects": projects, "prs": prs}


def parse_roadmap_doc(markdown: str, source_name: str = "") -> dict[str, Any]:
    """Parse a master roadmap markdown document into title and sections."""
    title = ""
    sections: list[str] = []
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not title:
            m_title = _TITLE_RE.match(line)
            if m_title:
                title = m_title.group(1).strip()
                continue
        m_sec = _SECTION_RE.match(line)
        if m_sec:
            sections.append(m_sec.group(1).strip())
    return {"source": source_name, "title": title, "sections": sections}


def generate_pr_roadmap(
    prs_dir: str | Path = "project-inbox/prs",
    roadmap_dir: str | Path = "project-inbox/roadmap",
    capabilities: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate a structured PR roadmap from ``prs_dir`` and ``roadmap_dir``."""
    prs_path = Path(prs_dir)
    roadmap_path = Path(roadmap_dir)
    cap_pool = capabilities if capabilities is not None else L3_VERIFIED_CAPABILITIES

    roadmap_docs: list[dict[str, Any]] = []
    if roadmap_path.exists():
        for md_file in sorted(roadmap_path.glob("*.md")):
            roadmap_docs.append(
                parse_roadmap_doc(md_file.read_text(encoding="utf-8"), md_file.name)
            )

    all_projects: list[dict[str, Any]] = []
    all_prs: list[dict[str, Any]] = []
    pr_sources: list[str] = []

    if prs_path.exists():
        for md_file in sorted(prs_path.glob("*.md")):
            pr_sources.append(md_file.name)
            parsed = parse_pr_backlog(md_file.read_text(encoding="utf-8"), md_file.name)
            all_projects.extend(parsed["projects"])
            all_prs.extend(parsed["prs"])

    unique_reused: set[str] = set()
    prs_with_reuse = 0
    for idx, pr in enumerate(all_prs, start=1):
        combined_text = " ".join(
            [pr["title"], *pr["details"], *pr["acceptance_criteria"]]
        )
        matched = match_l3_capabilities(combined_text, cap_pool)
        reused_names = [c["name"] for c in matched]
        pr["reused_capabilities"] = reused_names
        pr["priority_order"] = idx
        if reused_names:
            prs_with_reuse += 1
            unique_reused.update(reused_names)

    return {
        "roadmap_sources": roadmap_docs,
        "pr_sources": pr_sources,
        "projects": all_projects,
        "prs": all_prs,
        "summary": {
            "total_projects": len(all_projects),
            "total_prs": len(all_prs),
            "prs_with_l3_reuse": prs_with_reuse,
            "unique_l3_capabilities_reused": sorted(unique_reused),
            "verified_pool_size": len(cap_pool),
        },
    }


def render_roadmap_markdown(roadmap: dict[str, Any]) -> str:
    """Render a generated PR roadmap dictionary as concise markdown."""
    summary = roadmap["summary"]
    lines = [
        "# Generated PR Roadmap",
        "",
        f"- **Total Projects:** {summary['total_projects']}",
        f"- **Total PRs:** {summary['total_prs']}",
        f"- **PRs with L3 Reuse:** {summary['prs_with_l3_reuse']}",
        "",
    ]
    for pr in roadmap["prs"]:
        reused = ", ".join(pr["reused_capabilities"]) or "none"
        lines.append(
            f"{pr['priority_order']}. **PR {pr['pr_id']}** — {pr['title']} "
            f"(L3 reuse: {reused})"
        )
    return "\n".join(lines) + "\n"
