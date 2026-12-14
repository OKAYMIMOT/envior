"""Phase 2 PR K tests: canonical persistent capability catalog & indexes."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "control-plane"))
from app.capability_routes import CATALOG_SCHEMA_VERSION  # noqa: E402
from app.catalog_routes import CANONICAL_CATALOG_PREFIX  # noqa: E402

from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402


def _make_client() -> TestClient:
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    def _override() -> Iterator[Session]:
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override
    return TestClient(app)


def test_canonical_catalog_schema_version_and_indexes() -> None:
    assert CANONICAL_CATALOG_PREFIX == "/api/v1/capabilities"
    client = _make_client()
    try:
        created = client.post(
            "/api/v1/capabilities",
            headers={"X-User-Role": "platform_admin"},
            json={
                "name": "canonical-auth-mod",
                "level": "subsystem",
                "source_repo": "https://github.com/OKAYMIMOT/envior",
                "source_commit": "a" * 40,
                "license": "MIT",
                "maturity": "L2",
                "supported_stacks": ["python", "fastapi"],
            },
        )
        assert created.status_code == 201
        body = created.json()
        assert body["schema_version"] == CATALOG_SCHEMA_VERSION

        idx_resp = client.get("/api/v1/capabilities/indexes")
        assert idx_resp.status_code == 200
        idx = idx_resp.json()
        assert idx["schema_version"] == CATALOG_SCHEMA_VERSION
        assert body["id"] in idx["by_license"]["MIT"]
        assert body["id"] in idx["by_technology"]["python"]
        assert body["id"] in idx["by_repository"]["https://github.com/OKAYMIMOT/envior"]
    finally:
        app.dependency_overrides.clear()
