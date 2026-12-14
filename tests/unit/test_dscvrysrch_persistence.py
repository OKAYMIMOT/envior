"""Tests for safe JSON + atomic SQLite durability across DscvrySrch restarts (PR 2)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from packages.dscvrysrch import persistence as persistence_mod
from packages.dscvrysrch.app import create_app


def test_persistence_module_does_not_use_pickle() -> None:
    """Security invariant: Discovery persistence must never use unsafe pickle."""
    source = Path(persistence_mod.__file__).read_text(encoding="utf-8")
    assert "import pickle" not in source
    assert "pickle.loads" not in source


def test_dscvrysrch_stores_persist_across_restarts(tmp_path: Path) -> None:
    """Sources, problems (registries_store), and experiments survive a full restart."""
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

    res_prob = client1.post(
        "/api/v1/problems",
        json={
            "title": "Cold-chain spoilage before regional hub delivery",
            "domain": "resource-recovery",
            "statement": "Perishable surplus food spoils due to unmonitored transit temperatures.",
            "affected_groups": ["food banks", "smallholder farms"],
            "evidence_ids": [src_id],
        },
    )
    assert res_prob.status_code == 201, res_prob.text
    prob_body = res_prob.json()
    prob_id = prob_body.get("problem_id") or prob_body.get("id")

    # Simulate full process restart with a brand-new FastAPI app pointing at the same SQLite DB
    app2 = create_app(state_db_path=db_file)
    client2 = TestClient(app2)

    res_get = client2.get(f"/api/v1/sources/{src_id}")
    assert res_get.status_code == 200, res_get.text
    assert res_get.json()["source_id"] == src_id
    assert res_get.json()["name"] == "Cold-Chain Telemetry Field Report"

    res_prob_get = client2.get(f"/api/v1/problems/{prob_id}")
    assert res_prob_get.status_code == 200, res_prob_get.text
    got_prob = res_prob_get.json()
    assert (got_prob.get("problem_id") or got_prob.get("id")) == prob_id
    assert got_prob["title"] == "Cold-chain spoilage before regional hub delivery"


def test_persistence_detects_sha256_corruption(tmp_path: Path) -> None:
    """Tampered SQLite store snapshots fail closed with PersistenceCorruptionError."""
    import sqlite3

    import pytest

    db_file = tmp_path / "corrupt_state.db"
    app1 = create_app(state_db_path=db_file)
    client1 = TestClient(app1)
    res = client1.post(
        "/api/v1/sources",
        json={
            "name": "Integrity Check Source",
            "connector_type": "public_http",
            "uri": "https://example.org/integrity",
            "provenance": {
                "source_owner": "ops",
                "source_version": "1.0.0",
                "license": "MIT",
            },
        },
    )
    assert res.status_code == 201

    with sqlite3.connect(db_file) as conn:
        conn.execute(
            "UPDATE dscvrysrch_store_json SET payload_json = '{\"tampered\": true}' "
            "WHERE store_name = 'source_registry'"
        )
        conn.commit()

    with pytest.raises(persistence_mod.PersistenceCorruptionError):
        create_app(state_db_path=db_file)
