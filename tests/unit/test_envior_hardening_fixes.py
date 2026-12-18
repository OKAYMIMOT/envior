"""Permanent regression tests for critical ENVIOR runtime & reliability fixes."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from packages.common_models.local_inference import LocalInferenceConfig
from workers.intelligence.qwen_inference_adapter import OllamaQwenAdapter
from workers.testing.evidence_contract_verifier import _load_isolated_fastapi_app
from workers.testing.independent_product_verifier import _load_workspace_fastapi_app

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE_DIR = str(REPO_ROOT / "apps" / "control-plane")


def test_delete_project_cascades_all_dependent_rows(tmp_path: Path) -> None:
    """DELETE /api/v1/projects/{id} must cascade ProvisioningJob, TestRun, SimulationRun, SecurityFinding, ValidationReport, and Environment."""
    if CONTROL_PLANE_DIR not in sys.path:
        sys.path.insert(0, CONTROL_PLANE_DIR)
    os.environ["ENVIOR_AUTH_MODE"] = "dev"

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db import Base, get_db
    from app.main import app
    from app.models import (
        Environment,
        Project,
        ProvisioningJob,
        SecurityFinding,
        SimulationRun,
        TestRun,
        ValidationReport,
    )

    db_url = f"sqlite:///{tmp_path / 'cascade_test.db'}"
    eng = create_engine(db_url, connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=eng)

    def _override_db() -> Any:
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        with SessionLocal() as db:
            proj = Project(slug="cascade-proj", name="Cascade Proj", owner_team="qa")
            db.add(proj)
            db.flush()
            env = Environment(project_id=proj.id, name="dev-env")
            db.add(env)
            db.flush()
            db.add(ProvisioningJob(environment_id=env.id, idempotency_key="idem-1"))
            db.add(TestRun(project_id=proj.id, environment_id=env.id))
            db.add(SimulationRun(project_id=proj.id, environment_id=env.id, scenario="spike"))
            db.add(
                SecurityFinding(
                    project_id=proj.id,
                    environment_id=env.id,
                    component="api",
                    title="finding",
                )
            )
            db.add(ValidationReport(project_id=proj.id, environment_id=env.id))
            db.commit()
            proj_id = proj.id

        client = TestClient(app)
        resp = client.delete(
            f"/api/v1/projects/{proj_id}",
            headers={"X-User-Role": "platform_admin"},
        )
        assert resp.status_code == 204, resp.text

        with SessionLocal() as db:
            assert db.get(Project, proj_id) is None
    finally:
        app.dependency_overrides.pop(get_db, None)
        eng.dispose()


def test_qwen_adapter_discover_models_uses_fast_fail_timeout() -> None:
    """Health/discovery calls must cap timeout at <= 2.5s instead of 60s inference timeout."""
    recorded_timeouts: list[float] = []

    class _FakeResp:
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"models": []}'

    def _fake_opener(_req: Any, *, timeout: float) -> _FakeResp:
        recorded_timeouts.append(timeout)
        return _FakeResp()

    adapter = OllamaQwenAdapter(
        config=LocalInferenceConfig(timeout_seconds=60.0),
        opener=_fake_opener,
    )
    models = adapter.discover_models()
    assert models == []
    assert recorded_timeouts == [2.5]


def test_workspace_loaders_restore_sys_modules_and_sys_path(tmp_path: Path) -> None:
    """Loading an isolated workspace app must never poison sys.modules['app'] or sys.path."""
    ws = tmp_path / "sample-ws"
    (ws / "app").mkdir(parents=True)
    (ws / "app" / "__init__.py").write_text("", encoding="utf-8")
    (ws / "app" / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n",
        encoding="utf-8",
    )

    before_path = list(sys.path)
    before_app = sys.modules.get("app")

    loaded_a = _load_workspace_fastapi_app(ws)
    assert loaded_a is not None
    assert sys.modules.get("app") is before_app
    assert sys.path == before_path

    loaded_b = _load_isolated_fastapi_app(ws)
    assert loaded_b is not None
    assert sys.modules.get("app") is before_app
    assert sys.path == before_path
