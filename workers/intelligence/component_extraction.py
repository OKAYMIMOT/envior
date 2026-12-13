"""PR 11.3 — Component extraction.

Extracts reusable components, services, workflows, schemas, and infrastructure
patterns by reusing `extract_reusable_capabilities`, linking each asset to
source location, version, dependencies, and license metadata.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workers.intelligence.capability_extractor_v2 import extract_reusable_capabilities

ASSET_CATEGORIES: tuple[str, ...] = (
    "component",
    "service",
    "workflow",
    "schema",
    "infrastructure_pattern",
)


def _classify_asset(cap: dict[str, Any]) -> str:
    """Classify an extracted capability into one of the PR 11.3 asset categories."""
    level = str(cap.get("level", "")).lower()
    name = str(cap.get("name", "")).lower()
    summary = str(cap.get("summary", "")).lower()
    routes = cap.get("routes") or []
    models = cap.get("models") or []

    if level == "blueprint" or "container" in name or "infra" in name or "docker" in summary:
        return "infrastructure_pattern"
    if "workflow" in name or "pipeline" in name or "workflow" in summary:
        return "workflow"
    if models and not routes:
        return "schema"
    if level == "subsystem" or routes or "service" in name or "api" in name:
        return "service"
    return "component"


def extract_components(
    repo_path: Path,
    *,
    repo_url: str = "",
    commit_sha: str | None = None,
    version: str | None = None,
) -> list[dict[str, Any]]:
    """Extract reusable assets with source location, version, dependencies, and license."""
    capabilities = extract_reusable_capabilities(
        repo_path,
        repo_url=repo_url,
        commit_sha=commit_sha,
    )

    assets: list[dict[str, Any]] = []
    for cap in capabilities:
        resolved_version = version or str(cap.get("source_commit") or commit_sha or "HEAD")
        source_paths = list(cap.get("source_paths") or cap.get("evidence_refs") or [])
        assets.append(
            {
                "name": str(cap.get("name", "unknown")),
                "category": _classify_asset(cap),
                "summary": str(cap.get("summary", "")),
                "source_location": {
                    "repo": str(cap.get("source_repo") or repo_url),
                    "paths": source_paths,
                },
                "version": resolved_version,
                "dependencies": list(cap.get("dependencies") or []),
                "license": str(cap.get("license") or "unknown"),
            }
        )

    return assets
