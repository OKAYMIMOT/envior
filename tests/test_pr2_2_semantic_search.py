"""Tests for PR 2.2: Qdrant Semantic Search with SQLite Offline Fallback."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.db as app_db
import app.main as app_main
from app.models import DiscrepancyRecord
from app.search import SemanticSearchService


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_file = tmp_path / "test_pr2_2.db"
    monkeypatch.setattr(app_db, "DEFAULT_DB_PATH", db_file)
    monkeypatch.setattr(app_main, "get_conn", lambda: app_db.get_conn(db_file))
    monkeypatch.setattr(app_main, "init_db", lambda: app_db.init_db(db_file))
    app_db.init_db(db_file)
    return db_file


def test_semantic_search_returns_tenant_scoped_results(isolated_db: Path) -> None:
    """POST /api/v1/search/semantic returns only records belonging to the requesting tenant."""
    client = TestClient(app_main.app)

    client.post(
        "/api/v1/discrepancies",
        json={
            "tenant_id": "tenant-alpha",
            "title": "OAuth token refresh failure",
            "description": "Social media connector drops refresh token",
            "severity": "high",
        },
    )
    client.post(
        "/api/v1/discrepancies",
        json={
            "tenant_id": "tenant-beta",
            "title": "OAuth token refresh failure",
            "description": "Beta tenant secret",
            "severity": "critical",
        },
    )

    resp = client.post(
        "/api/v1/search/semantic",
        headers={"X-Tenant-Id": "tenant-alpha"},
        json={"query": "OAuth", "limit": 10},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["backend"] == "sqlite_fallback"
    assert len(body["results"]) == 1
    assert body["results"][0]["tenant_id"] == "tenant-alpha"
    assert "OAuth" in body["results"][0]["title"]


def test_qdrant_offline_falls_back_to_sqlite_cleanly(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When Qdrant raises a connection error, search falls back to SQLite LIKE without 500."""

    class OfflineQdrantClient:
        def upsert(self, **_kwargs):
            raise ConnectionError("Qdrant unreachable")

        def search(self, **_kwargs):
            raise ConnectionError("Qdrant unreachable")

    svc = SemanticSearchService(qdrant_client=OfflineQdrantClient(), db_path=isolated_db)
    monkeypatch.setattr(app_main, "search_service", svc)

    client = TestClient(app_main.app)
    created = client.post(
        "/api/v1/discrepancies",
        json={
            "tenant_id": "tenant-1",
            "title": "Rate limit spike",
            "description": "429 responses from feed API",
            "severity": "medium",
        },
    )
    assert created.status_code == 201

    rec = DiscrepancyRecord(**created.json())
    assert svc.index(rec) == "sqlite_fallback"

    resp = client.post(
        "/api/v1/search/semantic",
        headers={"X-Tenant-Id": "tenant-1"},
        json={"query": "Rate limit", "limit": 5},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["backend"] == "sqlite_fallback"
    assert len(body["results"]) == 1
    assert body["results"][0]["title"] == "Rate limit spike"


def test_qdrant_online_returns_qdrant_backend(isolated_db: Path) -> None:
    """When Qdrant is reachable, SemanticSearchService uses Qdrant for index and query."""

    class OnlineQdrantClient:
        def __init__(self) -> None:
            self.points = []

        def upsert(self, collection_name: str, points: list[dict]) -> None:
            self.points.extend(points)

        def search(self, collection_name: str, query_vector, query_filter, limit: int):
            tenant = query_filter["must"][0]["match"]["value"]
            return [
                SimpleNamespace(payload=p["payload"])
                for p in self.points
                if p["payload"]["tenant_id"] == tenant
            ][:limit]

    svc = SemanticSearchService(qdrant_client=OnlineQdrantClient(), db_path=isolated_db)
    rec = DiscrepancyRecord(
        tenant_id="tenant-q",
        title="Webhook signature mismatch",
        description="HMAC verification failed",
        severity="high",
    )
    assert svc.index(rec) == "qdrant"
    res = svc.query("tenant-q", "Webhook", limit=10)
    assert res["backend"] == "qdrant"
    assert len(res["results"]) == 1
    assert res["results"][0]["id"] == rec.id
