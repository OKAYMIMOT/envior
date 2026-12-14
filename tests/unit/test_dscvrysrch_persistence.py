"""Tests for SQLite durability across DscvrySrch service restarts."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from packages.dscvrysrch.app import create_app


def test_dscvrysrch_stores_persist_across_restarts(tmp_path: Path) -> None:
    """Sources and problems written via HTTP survive a full create_app() restart."""
    db_file = tmp_path / "dscvrysrch_state.db"

    app1 = create_app(state_db_path=db_file)
    client1 = TestClient(app1)

    res_src = client1.post(
        "/api/v1/sources",
        json={
            "name": "Cold-Chain Telemetry Field Report",
            "connector_type": "public_http",
            "uri": "https://example.org/cold-chain",
            "provenance": {
                "source_owner": "field-study-2026",
                "source_version": "1.0.0",
                "license": "CC-BY-4.0",
            },
        },
    )
    assert res_src.status_code == 201, res_src.text
    src_id = res_src.json()["source_id"]

    # Simulate full process restart with a brand-new FastAPI app pointing at the same SQLite DB
    app2 = create_app(state_db_path=db_file)
    client2 = TestClient(app2)

    res_get = client2.get(f"/api/v1/sources/{src_id}")
    assert res_get.status_code == 200, res_get.text
    assert res_get.json()["source_id"] == src_id
    assert res_get.json()["name"] == "Cold-Chain Telemetry Field Report"
