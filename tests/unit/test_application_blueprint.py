"""Unit tests for PR 13.1 — Application blueprint."""

from __future__ import annotations

import pytest

from workers.foundry.application_blueprint import (
    ApplicationBlueprint,
    build_application_blueprint,
    validate_blueprint_alignment,
)


def test_build_application_blueprint_maps_requirements_and_architecture() -> None:
    requirements = {
        "requirement_id": "req-101",
        "entities": ["Order", "Customer"],
        "endpoints": ["/health", "/api/v1/orders"],
        "capabilities": ["instructor-data-models", "stripe-python-api-subsystem"],
        "quality_targets": {"min_test_coverage": 0.9, "max_lint_errors": 0},
    }
    architecture = {
        "architecture_id": "arch-fastapi-01",
        "runtime": {"language": "python", "framework": "fastapi", "python_version": "3.11"},
        "persistence": "postgres",
    }

    bp = build_application_blueprint(
        app_name="order-service",
        requirements=requirements,
        architecture=architecture,
        approved=True,
    )

    assert isinstance(bp, ApplicationBlueprint)
    assert bp.app_name == "order-service"
    assert bp.requirement_id == "req-101"
    assert bp.architecture_id == "arch-fastapi-01"
    assert bp.approved is True
    assert bp.runtime.framework == "fastapi"
    assert [m.name for m in bp.data_models] == ["Order", "Customer"]
    assert bp.data_models[0].persistence == "postgres"
    assert bp.interfaces[0].endpoints == ["/health", "/api/v1/orders"]
    assert [i.capability_id for i in bp.integrations] == [
        "instructor-data-models",
        "stripe-python-api-subsystem",
    ]
    assert bp.quality_targets.min_test_coverage == 0.9
    assert "entity:Order" in bp.requirement_mappings
    assert "capability:stripe-python-api-subsystem" in bp.requirement_mappings


def test_build_application_blueprint_from_string_requirements() -> None:
    bp = build_application_blueprint(
        app_name="notes-app",
        requirements="Build a FastAPI service for managing notes.",
        architecture={"architecture_id": "arch-01"},
        approved=True,
        reused_capabilities=["instructor-container-blueprint"],
    )

    assert bp.app_name == "notes-app"
    assert bp.reused_capabilities == ["instructor-container-blueprint"]
    assert len(bp.integrations) == 1


def test_build_application_blueprint_rejects_unapproved() -> None:
    with pytest.raises(ValueError, match="unapproved"):
        build_application_blueprint(
            app_name="bad-app",
            requirements={"requirement_id": "req-1"},
            architecture={"architecture_id": "arch-1"},
            approved=False,
        )


def test_build_application_blueprint_rejects_missing_arch_id_or_name() -> None:
    with pytest.raises(ValueError, match="app_name"):
        build_application_blueprint(
            app_name="   ",
            requirements={"requirement_id": "req-1"},
            architecture={"architecture_id": "arch-1"},
        )

    with pytest.raises(ValueError, match="architecture_id"):
        build_application_blueprint(
            app_name="valid-app",
            requirements={"requirement_id": "req-1"},
            architecture={},
        )


def test_validate_blueprint_alignment() -> None:
    requirements = {
        "requirement_id": "req-202",
        "entities": ["Invoice"],
        "capabilities": ["qdrant-client-data-models"],
    }
    architecture = {"architecture_id": "arch-202"}

    bp = build_application_blueprint(
        app_name="billing-app",
        requirements=requirements,
        architecture=architecture,
    )

    ok = validate_blueprint_alignment(bp, requirements, architecture)
    assert ok["aligned"] is True
    assert ok["errors"] == []
    assert ok["missing_mappings"] == []

    mismatch = validate_blueprint_alignment(
        bp,
        {"requirement_id": "req-999", "entities": ["Invoice", "Payment"]},
        {"architecture_id": "arch-999"},
    )
    assert mismatch["aligned"] is False
    assert len(mismatch["errors"]) == 2
    assert "entity:Payment" in mismatch["missing_mappings"]
