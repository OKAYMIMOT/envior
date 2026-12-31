"""Unit and API tests for P3-05 Data Architecture & Migration Intelligence."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.data_architecture import (
    DatabaseEngine,
    DomainEntitySpec,
    EntityFieldSpec,
    MigrationSpec,
    RelationshipKind,
    RelationshipSpec,
    TenantIsolationMode,
)
from workers.foundry.data_architecture_intelligence import (
    audit_persistence_claims,
    check_migration_compatibility,
    design_domain_entities_and_relationships,
    generate_data_architecture_plan,
    select_database_engine,
    verify_migrations_on_sqlite,
    verify_tenant_and_auth_boundaries,
)


def _control_plane_client() -> TestClient:
    control_plane_dir = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
    if control_plane_dir not in sys.path:
        sys.path.insert(0, control_plane_dir)
    from app.main import app

    return TestClient(app)


def test_database_selection_rationale_and_l3_reuse() -> None:
    # Multi-tenant transactional -> PostgreSQL, never in-memory
    pg = select_database_engine(requirements=["multi-tenant billing ledger"], multi_tenant=True)
    assert pg.primary_engine == DatabaseEngine.POSTGRESQL
    assert pg.durable_persistence is True
    assert DatabaseEngine.IN_MEMORY.value in pg.rejected_alternatives
    assert "instructor-data-models" in pg.reused_capabilities

    # Semantic/vector workload -> PostgreSQL + Qdrant reusing qdrant-client-data-models
    vec = select_database_engine(requirements=["semantic search with RAG embeddings"])
    assert vec.primary_engine == DatabaseEngine.POSTGRESQL_QDRANT
    assert "qdrant" in vec.secondary_engines
    assert "qdrant-client-data-models" in vec.reused_capabilities

    # Single-node embedded tool -> SQLite file (durable, not in-memory)
    embedded = select_database_engine(
        multi_tenant=False,
        high_concurrency=False,
        embedded_only=True,
    )
    assert embedded.primary_engine == DatabaseEngine.SQLITE_FILE
    assert embedded.durable_persistence is True


def test_domain_entity_and_relationship_design_injects_tenant_and_lifecycle_fields() -> None:
    entities, rels = design_domain_entities_and_relationships(
        entities=[
            DomainEntitySpec(
                name="customers",
                fields=[EntityFieldSpec(name="email", data_type="TEXT", unique=True, pii=True)],
            ),
            DomainEntitySpec(
                name="orders",
                fields=[
                    EntityFieldSpec(
                        name="customer_id", data_type="TEXT", nullable=False, indexed=True
                    ),
                    EntityFieldSpec(name="total_cents", data_type="INTEGER", nullable=False),
                ],
            ),
        ],
        relationships=[
            RelationshipSpec(
                name="fk_orders_customer",
                source_entity="orders",
                target_entity="customers",
                source_column="customer_id",
                target_column="id",
                kind=RelationshipKind.ONE_TO_MANY,
            )
        ],
        multi_tenant=True,
    )

    cust_fields = {f.name for f in entities[0].fields}
    assert {"id", "tenant_id", "email", "created_at", "deleted_at"}.issubset(cust_fields)
    assert len(rels) == 1
    assert rels[0].target_entity == "customers"


def test_domain_relationship_validation_rejects_unknown_column() -> None:
    with pytest.raises(ValueError, match="unknown column"):
        design_domain_entities_and_relationships(
            entities=[
                DomainEntitySpec(
                    name="orders",
                    fields=[EntityFieldSpec(name="id", data_type="TEXT", primary_key=True)],
                )
            ],
            relationships=[
                RelationshipSpec(
                    name="fk_bad",
                    source_entity="orders",
                    target_entity="orders",
                    source_column="missing_col",
                    target_column="id",
                )
            ],
        )


def test_generate_full_data_architecture_plan_with_lifecycle_and_l3_reuse() -> None:
    plan = generate_data_architecture_plan(
        "atlas-ops",
        requirements=["multi-tenant case management", "audit history"],
        multi_tenant=True,
    )

    assert plan.project_name == "atlas-ops"
    assert plan.database_selection.primary_engine == DatabaseEngine.POSTGRESQL
    assert plan.compatibility_report.compatible is True
    assert plan.tenant_policy.isolation_mode == TenantIsolationMode.ROW_LEVEL_SECURITY
    assert plan.tenant_policy.cross_tenant_access_denied is True
    assert len(plan.indexes) >= 2
    assert len(plan.constraints) >= 2
    assert len(plan.migrations) == 2

    # Backup, restore, retention, export, and deletion plans
    assert plan.lifecycle_plan.backup_restore.point_in_time_recovery is True
    assert len(plan.lifecycle_plan.backup_restore.restore_runbook_steps) >= 3
    assert len(plan.lifecycle_plan.retention_policies) == 2
    assert plan.lifecycle_plan.export_deletion.tenant_scoped_export is True
    # Child table (audit_logs) must appear before parent table (workspaces) in cascade deletion order
    assert plan.lifecycle_plan.export_deletion.cascade_order.index("audit_logs") < (
        plan.lifecycle_plan.export_deletion.cascade_order.index("workspaces")
    )
    assert "workspaces" in plan.lifecycle_plan.export_deletion.pii_anonymization_fields

    # Reuses L3-verified ENVIOR capabilities
    for cap in (
        "instructor-data-models",
        "openai-swarm-data-models",
        "instructor-container-blueprint",
    ):
        assert cap in plan.reused_capabilities


def test_migrations_tested_against_clean_and_previous_version_databases() -> None:
    plan = generate_data_architecture_plan("ledger-core", multi_tenant=True)

    # Simulate an incremental v2 migration adding a nullable column with default
    v2_migration = MigrationSpec(
        version="0003",
        description="Add region column to workspaces",
        up_sql="ALTER TABLE workspaces ADD COLUMN region TEXT NOT NULL DEFAULT 'us-east-1';",
        down_sql="",
        reversible=False,
    )
    all_migrations = [*plan.migrations, v2_migration]

    # Seed existing rows in the v1 (previous-version) database before upgrading
    seed_rows = {
        "workspaces": [
            {
                "id": "ws-1",
                "tenant_id": "tenant-a",
                "name": "Alpha Workspace",
                "owner_email": "ops@alpha.test",
                "status": "active",
            }
        ],
        "audit_logs": [
            {
                "id": "aud-1",
                "tenant_id": "tenant-a",
                "workspace_id": "ws-1",
                "actor_id": "user-1",
                "action": "workspace.created",
                "payload": "{}",
            }
        ],
    }

    report = verify_migrations_on_sqlite(
        all_migrations,
        previous_version_migrations=plan.migrations,
        previous_version_seed_rows=seed_rows,
        test_rollback=True,
    )

    assert report.passed is True
    assert report.clean_db_passed is True
    assert report.previous_version_db_passed is True
    assert report.rollback_passed is True
    assert report.preserved_row_count == 2
    assert report.errors == []


def test_destructive_migrations_require_explicit_plan_and_rollback_or_restore_strategy() -> None:
    # Unapproved destructive migration (DROP COLUMN without plan/rollback) -> rejected
    unapproved = MigrationSpec(
        version="0010",
        description="Drop legacy notes column",
        up_sql="ALTER TABLE workspaces DROP COLUMN legacy_notes;",
        down_sql="",
        reversible=False,
    )
    bad_report = check_migration_compatibility([unapproved])
    assert bad_report.compatible is False
    assert bad_report.destructive_detected is True
    assert bad_report.destructive_approved is False
    assert any(f.code == "DESTRUCTIVE_MIGRATION_UNAPPROVED" for f in bad_report.findings)

    # Approved destructive migration with explicit plan AND restore/rollback strategy -> allowed
    approved = MigrationSpec(
        version="0010",
        description="Drop deprecated legacy_notes column after archive",
        up_sql="ALTER TABLE workspaces DROP COLUMN legacy_notes;",
        down_sql="",
        reversible=False,
        destructive=True,
        destructive_plan="Archive legacy_notes to cold_storage_archive table and verify 0 active readers for 14 days.",
        restore_strategy="Restore from pre-migration PITR snapshot and replay archived legacy_notes rows by workspace id.",
    )
    good_report = check_migration_compatibility([approved])
    assert good_report.compatible is True
    assert good_report.destructive_detected is True
    assert good_report.destructive_approved is True
    assert any(f.code == "DESTRUCTIVE_MIGRATION_APPROVED" for f in good_report.findings)


def test_not_null_column_without_default_is_flagged_incompatible() -> None:
    breaking = MigrationSpec(
        version="0011",
        description="Add mandatory column without default",
        up_sql="ALTER TABLE workspaces ADD COLUMN mandatory_code TEXT NOT NULL;",
        down_sql="",
        reversible=False,
    )
    report = check_migration_compatibility([breaking])
    assert report.compatible is False
    assert any(f.code == "NOT_NULL_WITHOUT_DEFAULT" for f in report.findings)


def test_persistence_audit_rejects_in_memory_only_when_claiming_persistence() -> None:
    fake_persistent_app = {
        "app/store.py": (
            "_RECORDS: dict[str, dict] = {}\n"
            "def save_record(rec_id: str, payload: dict) -> None:\n"
            "    _RECORDS[rec_id] = payload\n"
        )
    }
    audit_fail = audit_persistence_claims(
        claims_persistence=True,
        source_files=fake_persistent_app,
    )
    assert audit_fail.valid is False
    assert len(audit_fail.in_memory_only_violations) >= 1

    # SQLite :memory: URL while claiming persistence must also fail
    audit_mem_url = audit_persistence_claims(
        claims_persistence=True,
        database_url="sqlite:///:memory:",
    )
    assert audit_mem_url.valid is False

    # Real PostgreSQL / SQLAlchemy durable app passes
    real_persistent_app = {
        "app/db.py": (
            "from sqlalchemy import create_engine\n"
            "engine = create_engine('postgresql+psycopg://user:pass@db:5432/app')\n"
        )
    }
    audit_pass = audit_persistence_claims(
        claims_persistence=True,
        source_files=real_persistent_app,
    )
    assert audit_pass.valid is True
    assert "postgresql" in audit_pass.detected_storage_backends


def test_tenant_and_authorization_boundaries_enforced() -> None:
    plan = generate_data_architecture_plan("tenant-guard-app", multi_tenant=True)
    result = verify_tenant_and_auth_boundaries(plan)

    assert result.passed is True
    assert result.cross_tenant_read_blocked is True
    assert result.cross_tenant_write_blocked is True
    assert result.unauthorized_role_blocked is True
    assert result.authorized_role_allowed is True
    assert result.violations == []


def test_control_plane_data_architecture_routes() -> None:
    client = _control_plane_client()

    # 1. Generate plan via API
    plan_resp = client.post(
        "/api/v1/data-architecture/plan",
        json={
            "project_name": "api-ledger",
            "requirements": ["multi-tenant relational persistence", "vector search"],
            "multi_tenant": True,
        },
    )
    assert plan_resp.status_code == 201
    body = plan_resp.json()
    assert body["database_selection"]["primary_engine"] == "postgresql+qdrant"
    assert body["tenant_boundary_verification"]["passed"] is True

    # 2. Check migrations + SQLite execution via API
    check_resp = client.post(
        "/api/v1/data-architecture/check-migrations",
        json={
            "migrations": body["migrations"],
            "run_sqlite_verification": True,
        },
    )
    assert check_resp.status_code == 200
    check_data = check_resp.json()
    assert check_data["compatibility"]["compatible"] is True
    assert check_data["execution"]["passed"] is True

    # 3. Audit persistence via API
    audit_resp = client.post(
        "/api/v1/data-architecture/audit-persistence",
        json={
            "claims_persistence": True,
            "source_files": {"app/main.py": "ITEMS_STORE: list = []\n"},
        },
    )
    assert audit_resp.status_code == 200
    assert audit_resp.json()["valid"] is False
