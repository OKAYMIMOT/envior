"""Tests for PR 1.29 (PR 02): Test architecture and regression suite."""

from __future__ import annotations

import pytest
from app.test_architecture import (
    TestArchitectureRegistry,
    generate_deterministic_pantry_seed,
)
from fastapi.testclient import TestClient


@pytest.mark.unit
@pytest.mark.regression
def test_deterministic_pantry_seed_repeatability() -> None:
    seed_a = generate_deterministic_pantry_seed(seed=42)
    seed_b = generate_deterministic_pantry_seed(seed=42)
    seed_c = generate_deterministic_pantry_seed(seed=99)

    assert seed_a == seed_b
    assert seed_a["fictional_only"] is True
    assert seed_a["households"][0]["household_id"] != seed_c["households"][0]["household_id"]
    assert all(h["is_fictional"] is True for h in seed_a["households"])
    assert all(v["is_fictional"] is True for v in seed_a["volunteers"])


@pytest.mark.unit
def test_all_test_layers_have_documented_commands_and_ci_jobs(
    isolated_registry: TestArchitectureRegistry,
) -> None:
    layers = isolated_registry.list_layers()
    layer_names = {layer["layer"] for layer in layers}
    assert {"unit", "service", "api", "db", "e2e", "security", "regression"} <= layer_names
    for layer in layers:
        assert layer["command"].startswith("pytest -m ")
        assert layer["ci_job"]
        assert layer["isolation_strategy"]


@pytest.mark.service
def test_register_regression_validation_and_isolation(
    isolated_registry: TestArchitectureRegistry,
) -> None:
    initial_count = len(isolated_registry.list_regressions())
    created = isolated_registry.register_regression(
        entry_id="REG-DEF-999",
        kind="defect",
        title="Ensure isolated registry mutation does not leak across tests",
        test_node="tests/test_test_architecture_pr1_29.py::test_register_regression_validation_and_isolation",
        layer="service",
    )
    assert created["id"] == "REG-DEF-999"
    assert len(isolated_registry.list_regressions()) == initial_count + 1

    with pytest.raises(ValueError, match="kind must be"):
        isolated_registry.register_regression(
            entry_id="REG-BAD-1",
            kind="invalid",
            title="Invalid kind",
            test_node="tests/test_x.py::test_y",
            layer="unit",
        )

    with pytest.raises(ValueError, match="Unknown test layer"):
        isolated_registry.register_regression(
            entry_id="REG-BAD-2",
            kind="defect",
            title="Invalid layer",
            test_node="tests/test_x.py::test_y",
            layer="unknown_layer",
        )


@pytest.mark.db
@pytest.mark.regression
def test_db_concurrency_and_rls_contract(
    isolated_registry: TestArchitectureRegistry,
) -> None:
    layers = {layer["layer"]: layer for layer in isolated_registry.list_layers()}
    assert layers["db"]["requires_postgres"] is True
    assert "PostgreSQL" in layers["db"]["isolation_strategy"]
    assert "RLS" in layers["db"]["description"]


@pytest.mark.api
def test_api_test_architecture_endpoints(isolated_client: TestClient) -> None:
    layers_resp = isolated_client.get("/api/v1/test-architecture/layers")
    assert layers_resp.status_code == 200
    layers_body = layers_resp.json()
    assert layers_body["layer_count"] >= 7
    assert "db" in layers_body["postgres_required_layers"]

    seed_resp = isolated_client.get("/api/v1/test-architecture/seed?seed=77")
    assert seed_resp.status_code == 200
    seed_body = seed_resp.json()
    assert seed_body["seed"] == 77
    assert seed_body["fictional_only"] is True
    assert len(seed_body["households"]) == 3

    evidence_resp = isolated_client.get("/api/v1/test-architecture/evidence")
    assert evidence_resp.status_code == 200
    evidence_body = evidence_resp.json()
    assert evidence_body["all_critical_workflows_covered"] is True
    assert evidence_body["workflow_count"] >= 3

    reg_resp = isolated_client.get("/api/v1/test-architecture/regressions?kind=defect")
    assert reg_resp.status_code == 200
    assert reg_resp.json()["count"] >= 1


@pytest.mark.e2e
def test_e2e_test_architecture_workflow(
    isolated_client: TestClient,
    pantry_seed: dict,
) -> None:
    # Step 1: Verify UI renders test architecture dashboard
    ui_resp = isolated_client.get("/ui/test-architecture")
    assert ui_resp.status_code == 200
    assert "Harborlight Test Architecture" in ui_resp.text
    assert "pytest -m db -q" in ui_resp.text
    assert "WF-INTAKE" in ui_resp.text

    # Step 2: Verify API seed matches fixture seed
    api_seed_resp = isolated_client.get("/api/v1/test-architecture/seed?seed=42")
    assert api_seed_resp.status_code == 200
    assert api_seed_resp.json() == pantry_seed

    # Step 3: Register a new regression entry via API and verify it appears in UI
    post_resp = isolated_client.post(
        "/api/v1/test-architecture/regressions",
        json={
            "id": "REG-E2E-129",
            "kind": "capability",
            "title": "Test architecture dashboard renders all layers and evidence",
            "test_node": "tests/test_test_architecture_pr1_29.py::test_e2e_test_architecture_workflow",
            "layer": "e2e",
            "verified": True,
        },
    )
    assert post_resp.status_code == 201
    ui_after = isolated_client.get("/ui/test-architecture")
    assert "REG-E2E-129" in ui_after.text


@pytest.mark.security
@pytest.mark.regression
def test_security_headers_regression(isolated_client: TestClient) -> None:
    resp = isolated_client.get("/api/v1/test-architecture/layers")
    assert resp.status_code == 200
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Cache-Control"] == "no-store"
    assert resp.headers["X-Correlation-ID"]
