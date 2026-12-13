"""Unit tests for PR 13.6 — Database and migrations."""

from __future__ import annotations

import pytest

from workers.foundry.database_migrations import (
    ColumnSpec,
    ConstraintSpec,
    TableSchemaSpec,
    build_database_migration_plan,
    render_migration_plan_dict,
    verify_migrations_against_assumptions,
)


def test_build_database_migration_plan_defaults_and_reversibility() -> None:
    plan = build_database_migration_plan(
        "billing-service",
        existing_data_assumptions=("records.id is non-empty",),
    )

    assert plan.project_name == "billing-service"
    assert len(plan.schemas) == 2
    assert len(plan.migrations) == 2
    assert all(m.reversible for m in plan.migrations)
    assert all("DROP TABLE IF EXISTS" in m.down_sql for m in plan.migrations)
    assert "instructor-data-models" in plan.reused_capabilities
    assert "openai-swarm-data-models" in plan.reused_capabilities
    assert len(plan.fixtures) == 2

    serialized = render_migration_plan_dict(plan)
    assert serialized["project_name"] == "billing-service"
    assert len(serialized["migrations"]) == 2


def test_verify_migrations_against_assumptions_passes_and_catches_violations() -> None:
    plan = build_database_migration_plan("ledger-app")

    ok_result = verify_migrations_against_assumptions(
        plan,
        {
            "records": [{"id": "rec-1", "name": "alpha"}],
            "audit_events": [{"id": "evt-1", "record_id": "rec-1", "event_type": "created"}],
        },
    )
    assert ok_result["valid"] is True
    assert ok_result["violations"] == []
    assert ok_result["reversible_count"] == ok_result["total_migrations"]

    bad_result = verify_migrations_against_assumptions(
        plan,
        {
            "records": [
                {"id": "rec-1", "name": "alpha"},
                {"id": "rec-1", "name": None},
            ],
        },
    )
    assert bad_result["valid"] is False
    assert len(bad_result["violations"]) == 2


def test_invalid_table_constraints_rejected() -> None:
    bad_table = TableSchemaSpec(
        name="orders",
        columns=(ColumnSpec("id", "TEXT", primary_key=True),),
        constraints=(
            ConstraintSpec("fk_missing_ref", "foreign_key", ("id",)),
        ),
    )
    with pytest.raises(ValueError, match="requires reference_table"):
        build_database_migration_plan("order-service", tables=[bad_table])
