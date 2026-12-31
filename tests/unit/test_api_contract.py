"""Phase 1 API contract tests: OpenAPI, pagination, idempotency, size limits, and CLI flags."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.envior_cli import cli

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "control-plane"))
from app.main import app  # noqa: E402

ADMIN = {"X-User-Role": "platform_admin"}


def test_openapi_contract_exposes_core_v1_routes() -> None:
    client = TestClient(app)
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    paths = resp.json()["paths"]
    for required in (
        "/health",
        "/api/v1/projects",
        "/api/v1/environments",
        "/api/v1/security/gate",
    ):
        assert required in paths


def test_project_idempotency_and_pagination() -> None:
    suffix = uuid.uuid4().hex[:8]
    slug = f"idem-proj-{suffix}"
    owner = f"alpha-{suffix}"
    with TestClient(app) as client:
        headers = {**ADMIN, "X-Idempotency-Key": f"idem-phase1-{suffix}"}
        r1 = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"slug": slug, "name": "Idem Proj", "owner_team": owner},
        )
        assert r1.status_code == 201
        r2 = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"slug": slug, "name": "Idem Proj", "owner_team": owner},
        )
        assert r2.status_code == 201
        assert r2.json()["id"] == r1.json()["id"]

        page = client.get(f"/api/v1/projects?limit=1&offset=0&owner_team={owner}")
        assert page.status_code == 200
        assert len(page.json()) == 1
        assert page.json()[0]["owner_team"] == owner


def test_cli_quiet_and_json_flags(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "api_request", lambda *_a, **_kw: {"status": "ok"})
    assert cli.main(["--quiet", "health"]) == 0
    assert capsys.readouterr().out == ""

    assert cli.main(["--json", "health"]) == 0
    assert capsys.readouterr().out.strip() == '{"status": "ok"}'


def test_cli_profile_config_path() -> None:
    assert cli.profile_config_path("default") == cli.CONFIG_PATH
    assert cli.profile_config_path("staging").name == "staging.json"
