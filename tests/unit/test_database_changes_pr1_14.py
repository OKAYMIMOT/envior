"""Unit & live-route tests for PR 1.14 — Database Changes Governance."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE = ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database_changes_engine import (  # noqa: E402
    DatabaseChangesEngine,
    DialectVerification,
    RollbackSafety,
)

from app.main import app  # noqa: E402


def test_versioned_migration_ordering_and_rollback_safety() -> None:
    engine = DatabaseChangesEngine()
    rec = engine.register_migration(
        version="0004",
        name="add_donation_items_check",
        up_sql="SET lock_timeout = '5s'; ALTER TABLE donation_items ADD CONSTRAINT ck_qty CHECK (qty > 0);",
        down_sql="ALTER TABLE donation_items DROP CONSTRAINT ck_qty;",
        transactional=True,
        dialect_verification=DialectVerification.POSTGRES_VERIFIED,
    )
    assert rec.rollback_safety == RollbackSafety.REVERSIBLE
    assert rec.warnings == []

    with pytest.raises(ValueError, match="already exists"):
        engine.register_migration(
            version="0004",
            name="duplicate",
            up_sql="SELECT 1;",
            down_sql="SELECT 1;",
        )

    with pytest.raises(ValueError, match="out of order"):
        engine.register_migration(
            version="0000",
            name="out_of_order",
            up_sql="SELECT 1;",
            down_sql="SELECT 1;",
        )


def test_concurrent_index_and_sqlite_parity_warnings() -> None:
    engine = DatabaseChangesEngine()
    rec = engine.register_migration(
        version="0004",
        name="concurrent_idx_in_tx",
        up_sql="CREATE INDEX CONCURRENTLY idx_test ON items (organization_id);",
        down_sql="",
        transactional=True,
        dialect_verification=DialectVerification.SQLITE_ONLY,
    )
    assert rec.rollback_safety == RollbackSafety.IRREVERSIBLE
    assert any("CONCURRENTLY" in w for w in rec.warnings)
    assert any("PostgreSQL" in w for w in rec.warnings)

    verified = engine.mark_migration_postgres_verified("0004")
    assert verified.dialect_verification == DialectVerification.POSTGRES_VERIFIED
    assert not any("PostgreSQL" in w for w in verified.warnings)


def test_runtime_ddl_guard_detects_forbidden_ddl_in_handlers() -> None:
    engine = DatabaseChangesEngine()
    clean = engine.scan_runtime_ddl(
        file_path="apps/api/routes.py",
        source_code="def get_orgs(db):\n    return db.execute('SELECT id FROM organizations').fetchall()\n",
    )
    assert clean["clean"] is True
    assert clean["violation_count"] == 0

    dirty = engine.scan_runtime_ddl(
        file_path="apps/api/bad_handler.py",
        source_code=(
            "def handle_request(db):\n"
            "    db.execute('CREATE TABLE temp_items (id int)')\n"
            "    Base.metadata.create_all(bind=engine)\n"
        ),
    )
    assert dirty["clean"] is False
    assert dirty["violation_count"] == 2
    patterns = {v["pattern"] for v in dirty["violations"]}
    assert "CREATE_TABLE" in patterns
    assert "METADATA_CREATE_ALL" in patterns


def test_runtime_role_evaluation_enforces_least_privilege() -> None:
    engine = DatabaseChangesEngine()
    good = engine.evaluate_runtime_role(
        role_name="app_runtime",
        grants=["SELECT", "INSERT", "UPDATE", "DELETE"],
        is_superuser=False,
        bypass_rls=False,
    )
    assert good.compliant is True
    assert good.violations == []

    bad = engine.evaluate_runtime_role(
        role_name="app_admin_leak",
        grants=["SELECT", "CREATE", "ALTER"],
        is_superuser=True,
        bypass_rls=True,
    )
    assert bad.compliant is False
    assert bad.can_create_schema_objects is True
    assert len(bad.violations) >= 4


def test_table_governance_enforces_tenant_ownership_and_forced_rls() -> None:
    engine = DatabaseChangesEngine()
    bad_table = engine.register_table(
        table_name="donations",
        tenant_scoped=True,
        has_organization_id=False,
        rls_enabled=False,
        rls_forced=False,
        foreign_keys=[],
        indexes=[],
        dialect_verification=DialectVerification.SQLITE_ONLY,
    )
    assert bad_table.compliant is False
    assert len(bad_table.violations) >= 5


def test_live_control_plane_database_changes_routes() -> None:
    client = TestClient(app)

    summary_res = client.get("/api/v1/database-changes/summary")
    assert summary_res.status_code == 200
    summary = summary_res.json()
    assert summary["pr"] == "PR 1.14"
    assert summary["postgres_parity_enforced"] is True
    assert summary["total_migrations"] >= 3

    mig_res = client.get("/api/v1/database-changes/migrations")
    assert mig_res.status_code == 200
    assert mig_res.json()["count"] >= 3

    scan_res = client.post(
        "/api/v1/database-changes/scan-runtime-ddl",
        json={
            "file_path": "apps/control-plane/app/sample.py",
            "source_code": "db.execute('ALTER TABLE organizations ADD COLUMN x text')",
        },
    )
    assert scan_res.status_code == 200
    assert scan_res.json()["clean"] is False

    role_res = client.post(
        "/api/v1/database-changes/evaluate-role",
        json={
            "role_name": "harborlight_runtime",
            "grants": ["SELECT", "INSERT", "UPDATE", "DELETE"],
            "is_superuser": False,
            "bypass_rls": False,
        },
    )
    assert role_res.status_code == 200
    assert role_res.json()["compliant"] is True
