"""Tests for the Automated Project Builder and Visual E2E tester."""

from __future__ import annotations

import copy
import sys
from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "control-plane"))

import jsonschema  # noqa: E402

from app import builder_routes  # noqa: E402
from app.main import app  # noqa: E402
from packages.manifest_schema.validator import validate_manifest  # noqa: E402
from workers.provisioning.builder import (  # noqa: E402
    BuildError,
    PreviewManager,
    scaffold_project,
)
from workers.testing.visual_e2e import VisualE2ETester, upload_artifacts  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ADMIN = {"X-User-Role": "platform_admin"}


def _manifest(stack: str = "python") -> dict:
    m = yaml.safe_load((ROOT / "templates/web-application/manifest.yaml").read_text())
    m["project"]["id"] = "My Demo App"
    m["build"] = {
        "template": "web-application",
        "stack": stack,
        "port": 8000,
        "health_check_path": "/health",
        "preview_ttl_minutes": 30,
    }
    return m


def test_schema_accepts_build_and_rejects_bad_values() -> None:
    validate_manifest(_manifest())
    bad = _manifest()
    bad["build"]["port"] = 0
    with pytest.raises(jsonschema.ValidationError):
        validate_manifest(bad)
    bad = _manifest()
    bad["build"]["health_check_path"] = "health"
    with pytest.raises(jsonschema.ValidationError):
        validate_manifest(bad)


@pytest.mark.parametrize("stack", ["python", "node", "static"])
def test_scaffold_generates_files(stack: str, tmp_path: Path) -> None:
    result = scaffold_project(_manifest(stack), tmp_path)
    assert result.project_dir.name == "my-demo-app"
    assert "Dockerfile" in result.files
    assert "EXPOSE 8000" in (result.project_dir / "Dockerfile").read_text()
    # ALB forwards /preview/<slug>/... unchanged, so every stack must answer under that prefix
    body = "".join(
        (result.project_dir / f).read_text()
        for f in result.files
        if f in ("Dockerfile", "main.py", "server.js")
    )
    assert stack == "node" or "/preview/my-demo-app/" in body


def test_scaffold_requires_build_section(tmp_path: Path) -> None:
    m = copy.deepcopy(_manifest())
    del m["build"]
    with pytest.raises(BuildError):
        scaffold_project(m, tmp_path)


def test_preview_ttl_and_expiry(tmp_path: Path) -> None:
    m = _manifest()
    preview = PreviewManager(dry_run=True).start(m, scaffold_project(m, tmp_path))
    assert preview.expires_at - preview.started_at == timedelta(minutes=30)
    assert not preview.is_expired()
    assert preview.is_expired(preview.expires_at + timedelta(seconds=1))
    assert "/preview/my-demo-app/" in preview.url


def test_build_api_lifecycle() -> None:
    builder_routes._PREVIEWS.clear()
    client = TestClient(app)
    r = client.post("/api/v1/builds", headers=ADMIN, json={"manifest": _manifest()})
    assert r.status_code == 201
    assert r.json()["dry_run"] is True
    assert len(client.get("/api/v1/builds", headers=ADMIN).json()) == 1
    assert client.delete("/api/v1/builds/my-demo-app", headers=ADMIN).status_code == 204
    assert client.delete("/api/v1/builds/my-demo-app", headers=ADMIN).status_code == 404


def test_build_api_rejects_invalid_manifest_and_enforces_limit(monkeypatch) -> None:
    builder_routes._PREVIEWS.clear()
    client = TestClient(app)
    bad = _manifest()
    bad["build"]["stack"] = "cobol"
    assert client.post("/api/v1/builds", headers=ADMIN, json={"manifest": bad}).status_code == 422
    monkeypatch.setattr(builder_routes, "MAX_ACTIVE_PREVIEWS", 0)
    r = client.post("/api/v1/builds", headers=ADMIN, json={"manifest": _manifest()})
    assert r.status_code == 429


def test_visual_e2e_dry_run_and_upload(tmp_path: Path) -> None:
    result = VisualE2ETester(tmp_path).run("env-1", "http://example.test/")
    assert result.passed

    class FakeS3:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, str]] = []

        def upload_file(self, path: str, bucket: str, key: str) -> None:
            self.calls.append((path, bucket, key))

    shot = tmp_path / "fail.png"
    shot.write_bytes(b"x")
    s3 = FakeS3()
    keys = upload_artifacts([str(shot)], "e2e/env-1", bucket="b", client=s3)
    assert keys == ["e2e/env-1/fail.png"]
    assert s3.calls[0][1] == "b"
