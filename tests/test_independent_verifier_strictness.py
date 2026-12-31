"""Strictness tests for IndependentProductVerifier (PR-V1).

Proves that a /health-only stub, a dead button, or a copyleft license can NEVER
pass the 14 independent verification gates.
"""

from __future__ import annotations

import json
from pathlib import Path

from workers.testing.independent_product_verifier import IndependentProductVerifier


def _write_minimal_app(ws: Path, *, main_code: str, manifest: dict, design_md: bool = True) -> None:
    (ws / "app").mkdir(parents=True, exist_ok=True)
    (ws / "tests").mkdir(parents=True, exist_ok=True)
    (ws / "app" / "__init__.py").write_text("", encoding="utf-8")
    (ws / "app" / "main.py").write_text(main_code, encoding="utf-8")
    (ws / "tests" / "test_basic.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    (ws / "assembly.manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if design_md:
        (ws / "DESIGN.md").write_text("# Design\n", encoding="utf-8")


def test_health_only_app_fails_persistence_auth_and_ui_gates(tmp_path: Path):
    ws = tmp_path / "stub-app"
    _write_minimal_app(
        ws,
        main_code=(
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "_ITEMS = []\n"
            "@app.get('/health')\n"
            "def health(): return {'status': 'ok'}\n"
        ),
        manifest={"project_slug": "stub-app", "reused_capabilities": []},
    )
    report = IndependentProductVerifier().verify_workspace(
        project_slug="stub-app",
        workspace_dir=ws,
        acceptance_criteria=["Support inventory warehouse replenishment"],
    )
    assert report.approved is False
    assert "database_migrations_and_persistence" in report.failed_gates
    assert "authentication_and_authorization" in report.failed_gates
    assert "ui_controls_navigation_and_forms" in report.failed_gates
    assert "requirements_coverage" in report.failed_gates
    assert "Support inventory warehouse replenishment" in report.unmet_acceptance_criteria


def test_dead_button_fails_ui_controls_gate(tmp_path: Path):
    ws = tmp_path / "dead-btn-app"
    _write_minimal_app(
        ws,
        main_code=(
            "from fastapi import FastAPI\n"
            "from fastapi.responses import HTMLResponse\n"
            "app = FastAPI()\n"
            "@app.get('/health')\n"
            "def health(): return {'status': 'ok'}\n"
            "@app.get('/', response_class=HTMLResponse)\n"
            'def ui(): return \'<html><head><meta name="viewport" content="width=device-width"></head><body><h1>Demo</h1><button>Dead</button></body></html>\'\n'
        ),
        manifest={"project_slug": "dead-btn-app", "reused_capabilities": []},
    )
    report = IndependentProductVerifier().verify_workspace(
        project_slug="dead-btn-app",
        workspace_dir=ws,
    )
    assert report.approved is False
    assert "ui_controls_navigation_and_forms" in report.failed_gates


def test_copyleft_license_fails_provenance_gate(tmp_path: Path):
    ws = tmp_path / "agpl-app"
    _write_minimal_app(
        ws,
        main_code=(
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "@app.get('/health')\n"
            "def health(): return {'status': 'ok'}\n"
        ),
        manifest={
            "project_slug": "agpl-app",
            "reused_capabilities": [
                {
                    "capability_name": "neo4j-graph",
                    "license_id": "AGPL-3.0",
                    "source_sha256": "abc123",
                }
            ],
        },
    )
    report = IndependentProductVerifier().verify_workspace(
        project_slug="agpl-app",
        workspace_dir=ws,
    )
    assert report.approved is False
    assert "license_and_provenance_checks" in report.failed_gates


def test_complete_compliant_app_passes_all_14_gates(tmp_path: Path):
    ws = tmp_path / "full-app"
    _write_minimal_app(
        ws,
        main_code=(
            "import sqlite3\n"
            "from fastapi import FastAPI, Header\n"
            "from fastapi.middleware.cors import CORSMiddleware\n"
            "from fastapi.responses import HTMLResponse\n"
            "app = FastAPI()\n"
            "app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])\n"
            "@app.get('/health')\n"
            "def health(): return {'status': 'ok'}\n"
            "@app.get('/api/v1/inventory')\n"
            "def list_inventory(x_tenant_id: str = Header(default='t1')): return {'tenant_id': x_tenant_id, 'items': []}\n"
            "@app.get('/', response_class=HTMLResponse)\n"
            "def ui():\n"
            '    return (\'<!doctype html><html><head><meta name="viewport" content="width=device-width"></head>\'\n'
            "            '<body><main><h1>Inventory Ops</h1><button onclick=\"refresh()\">Refresh</button></main>'\n"
            "            '<script>function refresh(){return true;}</script></body></html>')\n"
        ),
        manifest={
            "project_slug": "full-app",
            "reused_capabilities": [
                {
                    "capability_name": "temporal-workflow",
                    "license_id": "MIT",
                    "source_sha256": "deadbeef1234",
                }
            ],
        },
    )
    report = IndependentProductVerifier().verify_workspace(
        project_slug="full-app",
        workspace_dir=ws,
        acceptance_criteria=["Expose inventory endpoint with tenant isolation"],
    )
    assert report.approved is True, (
        f"Expected approval, got failed={report.failed_gates}, unmet={report.unmet_acceptance_criteria}"
    )
    assert len(report.passed_gates) == 14
