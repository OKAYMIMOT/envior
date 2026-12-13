"""PR 13.6 — Database and migrations: schemas, migrations, constraints, and test fixtures."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Sequence

from workers.foundry.assembler import validate_identifier, validate_project_name
from workers.foundry.reuse_first_assembly import (
    DEFAULT_L3_VERIFIED_CAPABILITIES,
    ReuseAssemblyResult,
    assemble_reuse_first,
)

VALID_CONSTRAINT_KINDS: tuple[str, ...] = (
    "primary_key",
    "foreign_key",
    "unique",
    "check",
    "index",
)


@dataclass(frozen=True)
class ColumnSpec:
    """Typed database column specification."""

    name: str
    data_type: str
    nullable: bool = False
    unique: bool = False
    default: str | None = None
    primary_key: bool = False


@dataclass(frozen=True)
class ConstraintSpec:
    """Typed database constraint specification."""

    name: str
    kind: str
    columns: tuple[str, ...]
    reference_table: str | None = None
    reference_columns: tuple[str, ...] = ()
    check_expression: str | None = None


@dataclass(frozen=True)
class TableSchemaSpec:
    """Database table schema with columns and constraints."""

    name: str
    columns: tuple[ColumnSpec, ...]
    constraints: tuple[ConstraintSpec, ...] = ()
    reused_capability: str | None = None


@dataclass(frozen=True)
class MigrationStep:
    """Reversible database migration step."""

    version: str
    description: str
    up_sql: str
    down_sql: str
    reversible: bool = True
    data_assumptions: tuple[str, ...] = ()


@dataclass(frozen=True)
class TestFixtureSpec:
    """Deterministic test fixture for a database table."""

    name: str
    table: str
    rows: tuple[dict[str, Any], ...]
    description: str = ""


@dataclass(frozen=True)
class DatabaseMigrationPlan:
    """Complete database schema, migration, and fixture plan."""

    project_name: str
    schemas: tuple[TableSchemaSpec, ...]
    migrations: tuple[MigrationStep, ...]
    fixtures: tuple[TestFixtureSpec, ...]
    reused_capabilities: tuple[str, ...]
    reuse_report: ReuseAssemblyResult


def _validate_table_spec(table: TableSchemaSpec) -> None:
    validate_identifier(table.name)
    if not table.columns:
        raise ValueError(f"Table '{table.name}' must define at least one column.")
    col_names = set()
    for col in table.columns:
        validate_identifier(col.name)
        if col.name in col_names:
            raise ValueError(f"Duplicate column '{col.name}' in table '{table.name}'.")
        col_names.add(col.name)
    for constraint in table.constraints:
        validate_identifier(constraint.name)
        if constraint.kind not in VALID_CONSTRAINT_KINDS:
            raise ValueError(f"Unsupported constraint kind: '{constraint.kind}'.")
        for col in constraint.columns:
            if col not in col_names:
                raise ValueError(
                    f"Constraint '{constraint.name}' references unknown column '{col}' in '{table.name}'."
                )
        if constraint.kind == "foreign_key" and not constraint.reference_table:
            raise ValueError(
                f"Foreign key constraint '{constraint.name}' requires reference_table."
            )


def _render_create_table_sql(table: TableSchemaSpec) -> str:
    lines: list[str] = []
    for col in table.columns:
        parts = [f"  {col.name} {col.data_type}"]
        if col.primary_key:
            parts.append("PRIMARY KEY")
        if not col.nullable and not col.primary_key:
            parts.append("NOT NULL")
        if col.unique and not col.primary_key:
            parts.append("UNIQUE")
        if col.default is not None:
            parts.append(f"DEFAULT {col.default}")
        lines.append(" ".join(parts))

    for c in table.constraints:
        cols_str = ", ".join(c.columns)
        if c.kind == "primary_key":
            lines.append(f"  CONSTRAINT {c.name} PRIMARY KEY ({cols_str})")
        elif c.kind == "unique":
            lines.append(f"  CONSTRAINT {c.name} UNIQUE ({cols_str})")
        elif c.kind == "foreign_key":
            ref_cols = ", ".join(c.reference_columns or c.columns)
            lines.append(
                f"  CONSTRAINT {c.name} FOREIGN KEY ({cols_str}) "
                f"REFERENCES {c.reference_table} ({ref_cols})"
            )
        elif c.kind == "check" and c.check_expression:
            lines.append(f"  CONSTRAINT {c.name} CHECK ({c.check_expression})")

    body = ",\n".join(lines)
    return f"CREATE TABLE IF NOT EXISTS {table.name} (\n{body}\n);"


def _default_tables_for_project() -> tuple[TableSchemaSpec, ...]:
    return (
        TableSchemaSpec(
            name="records",
            columns=(
                ColumnSpec("id", "TEXT", primary_key=True),
                ColumnSpec("name", "TEXT", nullable=False),
                ColumnSpec("created_at", "TIMESTAMP", nullable=False, default="CURRENT_TIMESTAMP"),
            ),
            constraints=(
                ConstraintSpec("uq_records_name", "unique", ("name",)),
            ),
            reused_capability="instructor-data-models",
        ),
        TableSchemaSpec(
            name="audit_events",
            columns=(
                ColumnSpec("id", "TEXT", primary_key=True),
                ColumnSpec("record_id", "TEXT", nullable=False),
                ColumnSpec("event_type", "TEXT", nullable=False),
                ColumnSpec("payload", "JSONB", nullable=False, default="'{}'"),
            ),
            constraints=(
                ConstraintSpec(
                    "fk_audit_events_record",
                    "foreign_key",
                    ("record_id",),
                    reference_table="records",
                    reference_columns=("id",),
                ),
            ),
            reused_capability="openai-swarm-data-models",
        ),
    )


def build_database_migration_plan(
    project_name: str,
    *,
    tables: Sequence[TableSchemaSpec] | None = None,
    existing_data_assumptions: Sequence[str] = (),
    capabilities: Sequence[Any] | None = None,
) -> DatabaseMigrationPlan:
    """Build a reversible database schema, migration, and fixture plan reusing L3 capabilities."""
    validate_project_name(project_name)

    resolved_tables = tuple(tables) if tables is not None else _default_tables_for_project()
    for table in resolved_tables:
        _validate_table_spec(table)

    reuse_report = assemble_reuse_first(
        project_name=project_name,
        candidates=list(capabilities) if capabilities is not None else list(DEFAULT_L3_VERIFIED_CAPABILITIES),
    )

    reused_caps: list[str] = [
        d.capability_name for d in reuse_report.selected_components
    ]
    for t in resolved_tables:
        if t.reused_capability and t.reused_capability not in reused_caps:
            reused_caps.append(t.reused_capability)

    migrations: list[MigrationStep] = []
    fixtures: list[TestFixtureSpec] = []
    assumptions = tuple(existing_data_assumptions)

    for idx, table in enumerate(resolved_tables, start=1):
        version = f"{idx:04d}"
        up_sql = _render_create_table_sql(table)
        down_sql = f"DROP TABLE IF EXISTS {table.name};"
        migrations.append(
            MigrationStep(
                version=version,
                description=f"Create table {table.name}",
                up_sql=up_sql,
                down_sql=down_sql,
                reversible=bool(down_sql.strip()),
                data_assumptions=assumptions,
            )
        )

        sample_row: dict[str, Any] = {}
        for col in table.columns:
            if col.primary_key:
                sample_row[col.name] = f"{table.name}-1"
            elif col.name.endswith("_id"):
                sample_row[col.name] = "records-1"
            elif "TIMESTAMP" in col.data_type.upper():
                sample_row[col.name] = "2026-01-01T00:00:00Z"
            elif "JSON" in col.data_type.upper():
                sample_row[col.name] = {}
            else:
                sample_row[col.name] = f"sample_{col.name}"

        fixtures.append(
            TestFixtureSpec(
                name=f"fixture_{table.name}",
                table=table.name,
                rows=(sample_row,),
                description=f"Seed fixture for {table.name}",
            )
        )

    return DatabaseMigrationPlan(
        project_name=project_name,
        schemas=resolved_tables,
        migrations=tuple(migrations),
        fixtures=tuple(fixtures),
        reused_capabilities=tuple(reused_caps),
        reuse_report=reuse_report,
    )


def verify_migrations_against_assumptions(
    plan: DatabaseMigrationPlan,
    existing_rows_by_table: dict[str, Sequence[dict[str, Any]]],
) -> dict[str, Any]:
    """Verify migrations and constraints against existing data assumptions."""
    violations: list[str] = []
    schema_map = {s.name: s for s in plan.schemas}

    for table_name, rows in existing_rows_by_table.items():
        schema = schema_map.get(table_name)
        if schema is None:
            violations.append(f"Unknown table '{table_name}' in existing data.")
            continue

        non_null_cols = [c.name for c in schema.columns if not c.nullable and c.default is None]
        unique_cols = [c.name for c in schema.columns if c.unique or c.primary_key]
        seen_unique: dict[str, set[Any]] = {col: set() for col in unique_cols}

        for row_idx, row in enumerate(rows):
            for col in non_null_cols:
                if row.get(col) is None:
                    violations.append(
                        f"{table_name}[{row_idx}]: NOT NULL column '{col}' is null."
                    )
            for col in unique_cols:
                val = row.get(col)
                if val is not None:
                    if val in seen_unique[col]:
                        violations.append(
                            f"{table_name}[{row_idx}]: duplicate value '{val}' for unique column '{col}'."
                        )
                    seen_unique[col].add(val)

    reversible_count = sum(1 for m in plan.migrations if m.reversible and m.down_sql.strip())
    return {
        "valid": len(violations) == 0,
        "violations": violations,
        "reversible_count": reversible_count,
        "total_migrations": len(plan.migrations),
    }


def render_migration_plan_dict(plan: DatabaseMigrationPlan) -> dict[str, Any]:
    """Serialize a DatabaseMigrationPlan into a JSON-compatible dictionary."""
    return asdict(plan)
