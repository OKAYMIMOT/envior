"""Tests for PR 1.2 — FastAPI Control Plane, Health & Discrepancy CRUD."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    db_file = str(tmp_path / "test_pr1_2.db")
    monkeypatch.setenv("ENVIOR_DB_PATH", db_file)
    monkeypatch.setenv("ENVIOR_APP_DB_PATH", db_file)
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", db_file, raising=False)
    monkeypatch.setattr(db, "DB_PATH", db_file, raising=False)
    db.init_db(db_file)
    yield


def test_health_endpoint_returns_200():
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_create_and_list_discrepancies_tenant_isolated():
    tenant_a = f"tenant-a-{uuid4()}"
    tenant_b = f"tenant-b-{uuid4()}"
    with TestClient(app) as client:
        r1 = client.post(
            "/api/v1/discrepancies",
            json={
                "tenant_id": tenant_a,
                "title": "Missing autonomy guard",
                "description": "Agent posts without approval",
                "severity": "high",
            },
        )
        assert r1.status_code == 201
        d1 = r1.json()
        assert d1["tenant_id"] == tenant_a
        assert d1["provenance_hash"]

        r2 = client.post(
            "/api/v1/discrepancies",
            json={
                "tenant_id": tenant_b,
                "title": "Rate limit bypass",
                "severity": "critical",
            },
        )
        assert r2.status_code == 201

        list_a = client.get("/api/v1/discrepancies", params={"tenant_id": tenant_a})
        assert list_a.status_code == 200
        items_a = list_a.json()
        assert len(items_a) == 1
        assert items_a[0]["id"] == d1["id"]

        # Cross-tenant GET by ID returns 404 (never leaks existence)
        cross = client.get(
            f"/api/v1/discrepancies/{d1['id']}",
            params={"tenant_id": tenant_b},
        )
        assert cross.status_code == 404
        assert cross.json()["code"] == "http_error"


def test_missing_discrepancy_returns_structured_404():
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/discrepancies/nonexistent-id",
            params={"tenant_id": "tenant-a"},
        )
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "http_error"
    assert "not found" in body["detail"].lower()


def test_malformed_json_returns_structured_422():
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/discrepancies",
            content="{not valid json",
            headers={"Content-Type": "application/json"},
        )
    assert resp.status_code == 422
    assert resp.json()["code"] == "validation_error"
