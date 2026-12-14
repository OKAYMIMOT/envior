"""End-to-end tests for Lab Operations API endpoints."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ["ENVIOR_DISABLE_REAL_EXEC"] = "1"

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "control-plane"))

from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base.metadata.create_all(bind=engine)


def _override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_get_db
client = TestClient(app)
ADMIN = {"X-User-Role": "platform_admin"}


def test_full_lab_operations_and_lifecycle() -> None:
    # 1. Create a test fixture project and environment (demo/seed is removed)
    assert client.post("/api/v1/demo/seed", headers=ADMIN).status_code == 404

    harborlight = client.post(
        "/api/v1/projects",
        headers=ADMIN,
        json={"slug": "lab-ops-fixture", "name": "Lab Ops Fixture", "owner_team": "platform"},
    ).json()
    hl_env = client.post(
        "/api/v1/environments",
        headers=ADMIN,
        json={"project_id": harborlight["id"], "name": "harborlight-lab"},
    ).json()
    hl_env = client.post(f"/api/v1/environments/{hl_env['id']}/provision-all", headers=ADMIN).json()
    assert hl_env["state"] == "READY"

    # 2. Lifecycle: stop -> start -> reset -> destroy on a newly created env
    new_env = client.post(
        "/api/v1/environments",
        headers=ADMIN,
        json={"project_id": harborlight["id"], "name": "ephemeral-check"},
    ).json()
    assert (
        client.post(f"/api/v1/environments/{new_env['id']}/provision-all", headers=ADMIN).json()[
            "state"
        ]
        == "READY"
    )
    assert (
        client.post(f"/api/v1/environments/{new_env['id']}/lifecycle/stop", headers=ADMIN).json()[
            "state"
        ]
        == "STOPPED"
    )
    assert (
        client.post(f"/api/v1/environments/{new_env['id']}/lifecycle/start", headers=ADMIN).json()[
            "state"
        ]
        == "READY"
    )
    assert (
        client.post(f"/api/v1/environments/{new_env['id']}/lifecycle/reset", headers=ADMIN).json()[
            "state"
        ]
        == "READY"
    )
    assert (
        client.post(
            f"/api/v1/environments/{new_env['id']}/lifecycle/destroy", headers=ADMIN
        ).json()["state"]
        == "DESTROYED"
    )

    # 3. Test runs, simulations, security findings, reports, and AI assistant
    tr = client.post(
        "/api/v1/test-runs",
        headers=ADMIN,
        json={
            "environment_id": hl_env["id"],
            "category": "security",
            "suite": "auth-mfa-rbac-penetration",
        },
    )
    assert tr.status_code == 201
    assert tr.json()["status"] == "PASSED"

    sim = client.post(
        "/api/v1/simulations",
        headers=ADMIN,
        json={
            "environment_id": hl_env["id"],
            "scenario": "Payment Provider Outage",
            "fault_type": "503-outage",
        },
    )
    assert sim.status_code == 201
    assert sim.json()["status"] == "COMPLETED"

    finding = client.post(
        "/api/v1/security-findings",
        headers=ADMIN,
        json={
            "project_id": harborlight["id"],
            "severity": "HIGH",
            "category": "sast",
            "component": "auth.py",
            "title": "Verify token expiry",
            "remediation": "Enforce exp claim",
        },
    ).json()
    assert (
        client.patch(
            f"/api/v1/security-findings/{finding['id']}",
            headers=ADMIN,
            json={"status": "RESOLVED"},
        ).json()["status"]
        == "RESOLVED"
    )

    rep = client.post(
        "/api/v1/reports",
        headers=ADMIN,
        json={"project_id": harborlight["id"], "version": "v1.0.0"},
    )
    assert rep.status_code == 201
    assert rep.json()["verdict"] == "APPROVED"
    assert rep.json()["artifact_keys"] == []

    ev = client.post(
        "/api/v1/reports",
        headers=ADMIN,
        json={
            "project_id": harborlight["id"],
            "artifact_keys": ["e2e/env-1/env-1-failure.png"],
        },
    ).json()
    assert ev["artifact_keys"] == ["e2e/env-1/env-1-failure.png"]
    assert "e2e/env-1/env-1-failure.png" in ev["markdown_body"]

    ai = client.post(
        "/api/v1/assistant/analyze",
        json={"project_id": harborlight["id"], "prompt": "Check release readiness"},
    )
    assert ai.status_code == 200
    assert ai.json()["risk_level"] == "LOW"

    # 4. Dark-themed Swagger UI docs
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "Envior — Control Plane API" in docs.text


def test_ensure_columns_upgrades_old_table() -> None:
    from sqlalchemy import inspect, text

    from app.main import _ensure_columns

    old = create_engine("sqlite:///:memory:", poolclass=StaticPool)
    with old.begin() as conn:
        conn.execute(text("CREATE TABLE validation_reports (id TEXT PRIMARY KEY)"))
    _ensure_columns(old)
    _ensure_columns(old)  # idempotent
    assert "artifact_keys" in {c["name"] for c in inspect(old).get_columns("validation_reports")}
