"""Unit tests for PR 11.3 — Component extraction."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from workers.intelligence.component_extraction import (
    ASSET_CATEGORIES,
    extract_components,
)


def test_extract_components_links_required_metadata(tmp_path: Path) -> None:
    """Each extracted asset must link to source_location, version, dependencies, and license."""
    fake_capabilities = [
        {
            "name": "billing-api-subsystem",
            "level": "subsystem",
            "summary": "HTTP API subsystem with 2 routes.",
            "source_repo": "https://github.com/example/repo",
            "source_commit": "abc1234",
            "source_paths": ["billing/routes.py", "billing/service.py"],
            "dependencies": ["fastapi", "pydantic"],
            "license": "MIT",
            "routes": [{"path": "/charge"}],
            "models": [],
        },
        {
            "name": "user-data-models",
            "level": "component",
            "summary": "Data model layer with 3 schemas.",
            "source_repo": "https://github.com/example/repo",
            "source_commit": "abc1234",
            "source_paths": ["users/models.py"],
            "dependencies": ["pydantic"],
            "license": "MIT",
            "routes": [],
            "models": [{"name": "User"}],
        },
        {
            "name": "app-container-blueprint",
            "level": "blueprint",
            "summary": "Containerized deployment blueprint.",
            "source_repo": "https://github.com/example/repo",
            "source_commit": "abc1234",
            "evidence_refs": ["Dockerfile"],
            "dependencies": [],
            "license": "Apache-2.0",
        },
    ]

    with patch(
        "workers.intelligence.component_extraction.extract_reusable_capabilities",
        return_value=fake_capabilities,
    ):
        assets = extract_components(
            tmp_path,
            repo_url="https://github.com/example/repo",
            commit_sha="abc1234",
        )

    assert len(assets) == 3
    categories = {a["name"]: a["category"] for a in assets}
    assert categories["billing-api-subsystem"] == "service"
    assert categories["user-data-models"] == "schema"
    assert categories["app-container-blueprint"] == "infrastructure_pattern"

    for asset in assets:
        assert asset["category"] in ASSET_CATEGORIES
        assert asset["source_location"]["repo"] == "https://github.com/example/repo"
        assert len(asset["source_location"]["paths"]) >= 1
        assert asset["version"] == "abc1234"
        assert isinstance(asset["dependencies"], list)
        assert asset["license"] in {"MIT", "Apache-2.0"}


def test_extract_components_version_override(tmp_path: Path) -> None:
    """Explicit version parameter overrides commit SHA."""
    fake_capabilities = [
        {
            "name": "ingest-workflow",
            "level": "component",
            "summary": "Ingestion workflow.",
            "source_repo": "https://github.com/example/repo",
            "source_commit": "abc1234",
            "source_paths": ["ingest/flow.py"],
            "dependencies": ["httpx"],
            "license": "MIT",
        }
    ]

    with patch(
        "workers.intelligence.component_extraction.extract_reusable_capabilities",
        return_value=fake_capabilities,
    ):
        assets = extract_components(tmp_path, version="1.2.3")

    assert len(assets) == 1
    assert assets[0]["category"] == "workflow"
    assert assets[0]["version"] == "1.2.3"
    assert assets[0]["dependencies"] == ["httpx"]
    assert assets[0]["license"] == "MIT"
