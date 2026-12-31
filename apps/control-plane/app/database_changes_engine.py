"""PR 1.14 — Database Changes Governance Engine.

Enforces Harborlight & ENVIOR database engineering standards:
- Controlled, versioned migrations with ordering and rollback verification
- Zero runtime DDL in ordinary request handlers
- Restricted runtime database permissions (least privilege, no BYPASSRLS)
- Foreign keys, indexes, uniqueness, check constraints, tenant ownership & forced RLS
- Transaction boundary & concurrent-write safety checks
- Explicit PostgreSQL vs SQLite parity tracking (SQLite never proves Postgres)
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class RollbackSafety(StrEnum):
    REVERSIBLE = "reversible"
    DATA_LOSS_RISK = "data_loss_risk"
    IRREVERSIBLE = "irreversible"


class DialectVerification(StrEnum):
    UNVERIFIED = "unverified"
    SQLITE_ONLY = "sqlite_only"
    POSTGRES_VERIFIED = "postgres_verified"


@dataclass
class MigrationRecord:
    version: str
    name: str
    up_sql: str
    down_sql: str
    checksum: str
    transactional: bool = True
    uses_concurrent_index: bool = False
    has_lock_timeout: bool = True
    rollback_safety: RollbackSafety = RollbackSafety.REVERSIBLE
    dialect_verification: DialectVerification = DialectVerification.SQLITE_ONLY
    applied_at: str = field(default_factory=_utc_now)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["rollback_safety"] = self.rollback_safety.value
        data["dialect_verification"] = self.dialect_verification.value
        return data


@dataclass
class TableGovernanceRecord:
    table_name: str
    tenant_scoped: bool
    has_organization_id: bool
    rls_enabled: bool
    rls_forced: bool
    foreign_keys: list[str] = field(default_factory=list)
    indexes: list[str] = field(default_factory=list)
    unique_constraints: list[str] = field(default_factory=list)
    check_constraints: list[str] = field(default_factory=list)
    dialect_verification: DialectVerification = DialectVerification.POSTGRES_VERIFIED
    violations: list[str] = field(default_factory=list)

    @property
    def compliant(self) -> bool:
        return len(self.violations) == 0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["dialect_verification"] = self.dialect_verification.value
        data["compliant"] = self.compliant
        return data


@dataclass
class RuntimeDDLViolation:
    file_path: str
    line_number: int
    pattern: str
    snippet: str
    severity: str = "high"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RuntimeRoleEvaluation:
    role_name: str
    grants: list[str]
    is_superuser: bool
    bypass_rls: bool
    can_create_schema_objects: bool
    compliant: bool
    violations: list[str]
    evaluated_at: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_FORBIDDEN_RUNTIME_DDL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("CREATE_TABLE", re.compile(r"\bCREATE\s+TABLE\b", re.IGNORECASE)),
    ("ALTER_TABLE", re.compile(r"\bALTER\s+TABLE\b", re.IGNORECASE)),
    ("DROP_TABLE", re.compile(r"\bDROP\s+TABLE\b", re.IGNORECASE)),
    ("CREATE_INDEX", re.compile(r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\b", re.IGNORECASE)),
    ("METADATA_CREATE_ALL", re.compile(r"\bmetadata\.create_all\s*\(", re.IGNORECASE)),
]

_FORBIDDEN_RUNTIME_GRANTS = {
    "CREATE",
    "ALTER",
    "DROP",
    "TRUNCATE",
    "SUPERUSER",
    "BYPASSRLS",
    "CREATEROLE",
    "CREATEDB",
    "ALL",
    "ALL PRIVILEGES",
}


class DatabaseChangesEngine:
    """In-memory governance engine for controlled database changes (PR 1.14)."""

    def __init__(self) -> None:
        self._migrations: list[MigrationRecord] = []
        self._tables: dict[str, TableGovernanceRecord] = {}
        self._ddl_scans: list[dict[str, Any]] = []
        self._role_evaluations: list[RuntimeRoleEvaluation] = []
        self._seed_baseline()

    def _seed_baseline(self) -> None:
        """Seed baseline Harborlight/ENVIOR governance state."""
        self.register_migration(
            version="0001",
            name="init_organizations_and_memberships",
            up_sql=(
                "SET lock_timeout = '5s'; "
                "CREATE TABLE organizations (id UUID PRIMARY KEY, slug TEXT UNIQUE NOT NULL); "
                "CREATE TABLE memberships (id UUID PRIMARY KEY, organization_id UUID NOT NULL "
                "REFERENCES organizations(id), user_id UUID NOT NULL, role TEXT NOT NULL "
                "CHECK (role IN ('admin','staff','volunteer','partner')));"
            ),
            down_sql="DROP TABLE IF EXISTS memberships; DROP TABLE IF EXISTS organizations;",
            transactional=True,
            dialect_verification=DialectVerification.POSTGRES_VERIFIED,
        )
        self.register_migration(
            version="0002",
            name="enable_forced_rls_tenant_tables",
            up_sql=(
                "SET lock_timeout = '5s'; "
                "ALTER TABLE memberships ENABLE ROW LEVEL SECURITY; "
                "ALTER TABLE memberships FORCE ROW LEVEL SECURITY;"
            ),
            down_sql="ALTER TABLE memberships NO FORCE ROW LEVEL SECURITY;",
            transactional=True,
            dialect_verification=DialectVerification.POSTGRES_VERIFIED,
        )
        self.register_migration(
            version="0003",
            name="add_inventory_reservation_indexes",
            up_sql=(
                "CREATE INDEX CONCURRENTLY idx_reservations_org_item "
                "ON inventory_reservations (organization_id, item_id);"
            ),
            down_sql="DROP INDEX CONCURRENTLY IF EXISTS idx_reservations_org_item;",
            transactional=False,
            dialect_verification=DialectVerification.SQLITE_ONLY,
        )

        self.register_table(
            table_name="organizations",
            tenant_scoped=False,
            has_organization_id=False,
            rls_enabled=False,
            rls_forced=False,
            foreign_keys=[],
            indexes=["idx_organizations_slug"],
            unique_constraints=["uq_organizations_slug"],
            check_constraints=["ck_organizations_slug_nonempty"],
            dialect_verification=DialectVerification.POSTGRES_VERIFIED,
        )
        self.register_table(
            table_name="memberships",
            tenant_scoped=True,
            has_organization_id=True,
            rls_enabled=True,
            rls_forced=True,
            foreign_keys=["fk_memberships_organization_id"],
            indexes=["idx_memberships_org_user"],
            unique_constraints=["uq_memberships_org_user"],
            check_constraints=["ck_memberships_role_valid"],
            dialect_verification=DialectVerification.POSTGRES_VERIFIED,
        )
        self.register_table(
            table_name="inventory_reservations",
            tenant_scoped=True,
            has_organization_id=True,
            rls_enabled=True,
            rls_forced=True,
            foreign_keys=["fk_reservations_organization_id", "fk_reservations_item_id"],
            indexes=["idx_reservations_org_item"],
            unique_constraints=[],
            check_constraints=["ck_reservations_qty_positive"],
            dialect_verification=DialectVerification.POSTGRES_VERIFIED,
        )

        self.evaluate_runtime_role(
            role_name="harborlight_app_runtime",
            grants=["SELECT", "INSERT", "UPDATE", "DELETE"],
            is_superuser=False,
            bypass_rls=False,
        )

    def register_migration(
        self,
        *,
        version: str,
        name: str,
        up_sql: str,
        down_sql: str,
        transactional: bool = True,
        dialect_verification: DialectVerification = DialectVerification.SQLITE_ONLY,
    ) -> MigrationRecord:
        clean_version = version.strip()
        if not clean_version:
            raise ValueError("Migration version must be non-empty.")
        if any(m.version == clean_version for m in self._migrations):
            raise ValueError(f"Migration version '{clean_version}' already exists.")
        if self._migrations and clean_version <= self._migrations[-1].version:
            raise ValueError(
                f"Migration version '{clean_version}' is out of order "
                f"(latest is '{self._migrations[-1].version}')."
            )

        uses_concurrent = bool(re.search(r"\bCONCURRENTLY\b", up_sql, re.IGNORECASE))
        has_lock_timeout = bool(re.search(r"\block_timeout\b", up_sql, re.IGNORECASE))
        warnings: list[str] = []

        if uses_concurrent and transactional:
            warnings.append(
                "CONCURRENTLY index operation cannot run inside a transaction block; set transactional=False."
            )
        if not uses_concurrent and not has_lock_timeout:
            warnings.append(
                "Missing lock_timeout guard; concurrent writes may queue behind DDL locks."
            )

        down_clean = down_sql.strip()
        if not down_clean:
            rollback_safety = RollbackSafety.IRREVERSIBLE
            warnings.append("Missing down_sql rollback migration.")
        elif re.search(r"\bDROP\s+(?:TABLE|COLUMN)\b", down_clean, re.IGNORECASE):
            rollback_safety = RollbackSafety.DATA_LOSS_RISK
        else:
            rollback_safety = RollbackSafety.REVERSIBLE

        if dialect_verification != DialectVerification.POSTGRES_VERIFIED:
            warnings.append(
                "Not yet verified on PostgreSQL (SQLite behavior does not prove PostgreSQL correctness)."
            )

        checksum = hashlib.sha256(f"{clean_version}:{name}:{up_sql}".encode()).hexdigest()[:16]
        record = MigrationRecord(
            version=clean_version,
            name=name.strip(),
            up_sql=up_sql,
            down_sql=down_sql,
            checksum=checksum,
            transactional=transactional,
            uses_concurrent_index=uses_concurrent,
            has_lock_timeout=has_lock_timeout,
            rollback_safety=rollback_safety,
            dialect_verification=dialect_verification,
            warnings=warnings,
        )
        self._migrations.append(record)
        return record

    def mark_migration_postgres_verified(self, version: str) -> MigrationRecord:
        for migration in self._migrations:
            if migration.version == version:
                migration.dialect_verification = DialectVerification.POSTGRES_VERIFIED
                migration.warnings = [
                    w for w in migration.warnings if "Not yet verified on PostgreSQL" not in w
                ]
                return migration
        raise KeyError(f"Migration '{version}' not found.")

    def list_migrations(self) -> list[dict[str, Any]]:
        return [m.to_dict() for m in self._migrations]

    def scan_runtime_ddl(self, *, file_path: str, source_code: str) -> dict[str, Any]:
        """Scan request-handler code for forbidden runtime DDL statements."""
        violations: list[RuntimeDDLViolation] = []
        for idx, line in enumerate(source_code.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for pattern_name, regex in _FORBIDDEN_RUNTIME_DDL_PATTERNS:
                if regex.search(line):
                    violations.append(
                        RuntimeDDLViolation(
                            file_path=file_path,
                            line_number=idx,
                            pattern=pattern_name,
                            snippet=stripped[:140],
                        )
                    )
        result = {
            "file_path": file_path,
            "clean": len(violations) == 0,
            "violation_count": len(violations),
            "violations": [v.to_dict() for v in violations],
            "scanned_at": _utc_now(),
        }
        self._ddl_scans.append(result)
        return result

    def evaluate_runtime_role(
        self,
        *,
        role_name: str,
        grants: list[str],
        is_superuser: bool = False,
        bypass_rls: bool = False,
    ) -> RuntimeRoleEvaluation:
        normalized_grants = sorted({g.strip().upper() for g in grants if g.strip()})
        violations: list[str] = []
        if is_superuser:
            violations.append("Runtime DB role must not be SUPERUSER.")
        if bypass_rls:
            violations.append("Runtime DB role must not have BYPASSRLS.")
        forbidden_found = [g for g in normalized_grants if g in _FORBIDDEN_RUNTIME_GRANTS]
        can_create_schema_objects = any(
            g in {"CREATE", "ALTER", "DROP", "ALL", "ALL PRIVILEGES"} for g in forbidden_found
        )
        for g in forbidden_found:
            violations.append(f"Forbidden runtime grant detected: {g}.")

        evaluation = RuntimeRoleEvaluation(
            role_name=role_name.strip(),
            grants=normalized_grants,
            is_superuser=is_superuser,
            bypass_rls=bypass_rls,
            can_create_schema_objects=can_create_schema_objects,
            compliant=len(violations) == 0,
            violations=violations,
        )
        self._role_evaluations.append(evaluation)
        return evaluation

    def register_table(
        self,
        *,
        table_name: str,
        tenant_scoped: bool,
        has_organization_id: bool,
        rls_enabled: bool,
        rls_forced: bool,
        foreign_keys: list[str] | None = None,
        indexes: list[str] | None = None,
        unique_constraints: list[str] | None = None,
        check_constraints: list[str] | None = None,
        dialect_verification: DialectVerification = DialectVerification.POSTGRES_VERIFIED,
    ) -> TableGovernanceRecord:
        fks = list(foreign_keys or [])
        idxs = list(indexes or [])
        uniques = list(unique_constraints or [])
        checks = list(check_constraints or [])

        violations: list[str] = []
        if tenant_scoped:
            if not has_organization_id:
                violations.append(
                    "Tenant-scoped table must have an explicit organization_id column."
                )
            if not rls_enabled:
                violations.append("Tenant-scoped table must enable PostgreSQL RLS.")
            if not rls_forced:
                violations.append("Tenant-scoped table must enforce FORCE ROW LEVEL SECURITY.")
            if not fks:
                violations.append(
                    "Tenant-scoped table should define a foreign key to organizations."
                )
        if not idxs:
            violations.append("Table should define at least one index for query/FK performance.")
        if dialect_verification != DialectVerification.POSTGRES_VERIFIED:
            violations.append(
                "Table constraints/RLS must be verified on PostgreSQL, not SQLite alone."
            )

        record = TableGovernanceRecord(
            table_name=table_name.strip(),
            tenant_scoped=tenant_scoped,
            has_organization_id=has_organization_id,
            rls_enabled=rls_enabled,
            rls_forced=rls_forced,
            foreign_keys=fks,
            indexes=idxs,
            unique_constraints=uniques,
            check_constraints=checks,
            dialect_verification=dialect_verification,
            violations=violations,
        )
        self._tables[record.table_name] = record
        return record

    def list_tables(self) -> list[dict[str, Any]]:
        return [t.to_dict() for t in self._tables.values()]

    def summary(self) -> dict[str, Any]:
        total_migrations = len(self._migrations)
        postgres_verified_migrations = sum(
            1
            for m in self._migrations
            if m.dialect_verification == DialectVerification.POSTGRES_VERIFIED
        )
        migrations_with_warnings = sum(1 for m in self._migrations if m.warnings)

        tables = list(self._tables.values())
        compliant_tables = sum(1 for t in tables if t.compliant)
        tenant_tables = [t for t in tables if t.tenant_scoped]
        forced_rls_tables = sum(1 for t in tenant_tables if t.rls_enabled and t.rls_forced)

        latest_role = self._role_evaluations[-1].to_dict() if self._role_evaluations else None
        ddl_violations_total = sum(scan["violation_count"] for scan in self._ddl_scans)

        return {
            "pr": "PR 1.14",
            "title": "Database changes governance",
            "total_migrations": total_migrations,
            "postgres_verified_migrations": postgres_verified_migrations,
            "sqlite_only_migrations": total_migrations - postgres_verified_migrations,
            "migrations_with_warnings": migrations_with_warnings,
            "total_tables": len(tables),
            "compliant_tables": compliant_tables,
            "tenant_tables": len(tenant_tables),
            "forced_rls_tables": forced_rls_tables,
            "runtime_ddl_scans": len(self._ddl_scans),
            "runtime_ddl_violations": ddl_violations_total,
            "latest_role_evaluation": latest_role,
            "postgres_parity_enforced": True,
            "generated_at": _utc_now(),
        }


_ENGINE: DatabaseChangesEngine | None = None


def get_database_changes_engine() -> DatabaseChangesEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = DatabaseChangesEngine()
    return _ENGINE
