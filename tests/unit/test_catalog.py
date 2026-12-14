"""Unit tests for the cross-project dissector, catalog API, and builder reuse hook."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

from tests.unit.test_builder import _manifest
from workers.provisioning.catalog import (
    dissect_local_repo,
    incorporate_components,
    recommend_components,
)

_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.catalog_routes import _CATALOG  # noqa: E402

from app.main import app  # noqa: E402

ADMIN_HEADERS = {"X-User-Role": "platform_admin"}


def _make_sample_repo(root: Path) -> Path:
    (root / ".agents" / "skills" / "deploy-helper").mkdir(parents=True)
    (root / ".agents" / "skills" / "deploy-helper" / "SKILL.md").write_text(
        "# Deploy Helper\nAutomates ECS preview deploys.\n", encoding="utf-8"
    )
    (root / "plugins" / "auth-jwt").mkdir(parents=True)
    (root / "plugins" / "auth-jwt" / "plugin.json").write_text('{"name":"auth-jwt"}')
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    (root / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    (root / "workers" / "notifier").mkdir(parents=True)
    (root / "workers" / "notifier" / "send.py").write_text("def send(): pass\n", encoding="utf-8")
    return root


def test_dissect_recommend_and_incorporate(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path / "sample-proj")
    components = dissect_local_repo(repo)
    categories = {c.category for c in components}
    assert {"skill", "plugin", "workflow", "foundation", "feature"} <= categories

    ranked = recommend_components(components, query="deploy ecs preview skill")
    assert ranked
    assert ranked[0][0].name == "deploy-helper"

    target = tmp_path / "new-app"
    written = incorporate_components([ranked[0][0]], target)
    assert "REUSED_COMPONENTS.md" in written
    assert any(p.endswith("SKILL.md") for p in written)
    assert (target / "REUSED_COMPONENTS.md").is_file()


def test_catalog_api_scan_register_recommend_and_reuse(tmp_path: Path) -> None:
    _CATALOG.clear()
    repo = _make_sample_repo(tmp_path / "harborlight")
    client = TestClient(app)

    scan = client.post("/api/v1/catalog/scan", json={"paths": [str(repo)]}, headers=ADMIN_HEADERS)
    assert scan.status_code == 201
    assert len(scan.json()) >= 5

    reg = client.post(
        "/api/v1/catalog/register",
        json={
            "source_project": "movingon",
            "source_type": "notebooklm",
            "source_ref": "5fbcb49a-d9cc-483b-9fb5-4c4fad652faf",
            "category": "extension",
            "name": "stripe-billing-kit",
            "summary": "Reusable Stripe checkout and webhook extension",
            "tags": ["stripe", "billing", "webhook"],
        },
        headers=ADMIN_HEADERS,
    )
    assert reg.status_code == 201
    stripe_id = reg.json()["id"]

    rec = client.post("/api/v1/catalog/recommend", json={"query": "stripe billing"})
    assert rec.status_code == 200
    assert rec.json()[0]["component"]["id"] == stripe_id

    skill_id = next(c["id"] for c in scan.json() if c["category"] == "skill")
    build = client.post(
        "/api/v1/builds",
        json={"manifest": _manifest(), "reuse_components": [skill_id, stripe_id]},
        headers=ADMIN_HEADERS,
    )
    assert build.status_code == 201
    files = build.json()["files"]
    assert "REUSED_COMPONENTS.md" in files
    assert any(f.endswith("SKILL.md") for f in files)
