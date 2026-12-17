"""Unit and API tests for PR QA-39 — Production Deployment Infrastructure."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.deployment_service import reset_deployment_service
from app.main import create_app


@pytest.fixture(autouse=True)
def _reset_service() -> None:
    reset_deployment_service()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_deployment_artifacts_exist() -> None:
    root = Path(__file__).resolve().parent.parent
    assert (root / "Dockerfile").is_file()
    assert (root / "docker-compose.prod.yml").is_file()
    assert (root / "docs" / "production" / "PRODUCTION_DEPLOYMENT_GUIDE.md").is_file()


def test_list_and_update_environments(client: TestClient) -> None:
    res = client.get("/api/v1/deployment/environments")
    assert res.status_code == 200
    envs = res.json()
    assert {e["environment"] for e in envs} == {"staging", "production"}

    update = client.put(
        "/api/v1/deployment/environments/production",
        json={"replicas": 3, "maintenance_mode": False},
        headers={"X-User-Role": "devops"},
    )
    assert update.status_code == 200
    assert update.json()["replicas"] == 3


def test_rbac_blocks_unauthorized_mutation(client: TestClient) -> None:
    res = client.put(
        "/api/v1/deployment/environments/production",
        json={"replicas": 5},
        headers={"X-User-Role": "staff"},
    )
    assert res.status_code == 403


def test_deploy_and_rollback_release(client: TestClient) -> None:
    deploy = client.post(
        "/api/v1/deployment/releases",
        json={
            "environment": "production",
            "version": "0.26.0",
            "commit_sha": "abc1234",
            "image_tag": "harborlight/big-bear-food-bank:0.26.0",
            "deployed_by": "release-bot",
            "notes": "PR QA-39 production rollout",
        },
        headers={"X-User-Role": "release_manager"},
    )
    assert deploy.status_code == 201
    data = deploy.json()
    assert data["version"] == "0.26.0"
    assert data["previous_version"] == "0.25.0"

    env_res = client.get("/api/v1/deployment/environments/production")
    assert env_res.json()["active_version"] == "0.26.0"

    rollback = client.post(
        "/api/v1/deployment/releases/rollback",
        json={
            "environment": "production",
            "reason": "Elevated 5xx error rate during canary",
            "initiated_by": "oncall-sre",
        },
        headers={"X-User-Role": "admin"},
    )
    assert rollback.status_code == 200
    rb_data = rollback.json()
    assert rb_data["version"] == "0.25.0"
    assert rb_data["status"] == "rolled_back"

    env_after = client.get("/api/v1/deployment/environments/production")
    assert env_after.json()["active_version"] == "0.25.0"


def test_secrets_metadata_and_rotation(client: TestClient) -> None:
    res = client.get("/api/v1/deployment/secrets")
    assert res.status_code == 200
    keys = {s["key_name"] for s in res.json()}
    assert "DATABASE_URL" in keys
    assert "KMS_BACKUP_KEY_ID" in keys

    reg = client.post(
        "/api/v1/deployment/secrets",
        json={"key_name": "telemetry_api_key", "provider": "hashicorp-vault", "rotation_days": 30},
        headers={"X-User-Role": "admin"},
    )
    assert reg.status_code == 201
    assert reg.json()["key_name"] == "TELEMETRY_API_KEY"

    rot = client.post(
        "/api/v1/deployment/secrets/TELEMETRY_API_KEY/rotate",
        headers={"X-User-Role": "devops"},
    )
    assert rot.status_code == 200
    assert rot.json()["is_configured"] is True

    missing = client.post(
        "/api/v1/deployment/secrets/DOES_NOT_EXIST/rotate",
        headers={"X-User-Role": "devops"},
    )
    assert missing.status_code == 404


def test_preflight_readiness_and_audit_log(client: TestClient) -> None:
    res = client.get("/api/v1/deployment/preflight?environment=production")
    assert res.status_code == 200
    report = res.json()
    assert report["ready"] is True
    assert len(report["checks"]) >= 6

    # Enabling maintenance mode should fail preflight readiness
    client.put(
        "/api/v1/deployment/environments/production",
        json={"maintenance_mode": True},
        headers={"X-User-Role": "admin"},
    )
    res2 = client.get("/api/v1/deployment/preflight?environment=production")
    assert res2.status_code == 200
    assert res2.json()["ready"] is False

    audit = client.get("/api/v1/deployment/audit")
    assert audit.status_code == 200
    assert len(audit.json()) >= 1
    assert audit.json()[0]["action"] == "update_environment"


def test_deployment_ui_renders(client: TestClient) -> None:
    res = client.get("/ui/deployment")
    assert res.status_code == 200
    assert "Production Deployment Infrastructure" in res.text
    assert "Pre-flight Readiness" in res.text
    assert "KMS_BACKUP_KEY_ID" in res.text
