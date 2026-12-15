"""Canonical Pydantic models for P3-05 Data Architecture & Migration Intelligence."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class DatabaseEngine(StrEnum):
    """Supported database engine targets."""

    POSTGRESQL = "postgresql"
    POSTGRESQL_QDRANT = "postgresql+qdrant"
    SQLITE_FILE = "sqlite_file"
    IN_MEMORY = "in_memory"


class TenantIsolationMode(StrEnum):
    """Supported multi-tenant data isolation strategies."""

    SINGLE_TENANT = "single_tenant"
    ROW_LEVEL_SECURITY = "row_level_security"
    SCHEMA_PER_TENANT = "schema_per_tenant"
    DATABASE_PER_TENANT = "database_per_tenant"


class RelationshipKind(StrEnum):
    """Domain entity relationship cardinalities."""

    ONE_TO_ONE = "one_to_one"
    ONE_TO_MANY = "one_to_many"
    MANY_TO_MANY = "many_to_many"


class EntityFieldSpec(BaseModel):
    """Typed field specification on a domain entity."""

    name: str = Field(..., min_length=1)
    data_type: str = Field(..., min_length=1)
    nullable: bool = False
    unique: bool = False
    primary_key: bool = False
    default: str | None = None
    pii: bool = False
    indexed: bool = False


class DomainEntitySpec(BaseModel):
    """Domain entity with ownership, tenancy, and fields."""

    name: str = Field(..., min_length=1)
    description: str = ""
    owner_service: str = "core-api"
    tenant_scoped: bool = True
    soft_delete: bool = True
    fields: list[EntityFieldSpec] = Field(default_factory=list)
    reused_capability: str | None = None


class RelationshipSpec(BaseModel):
    """Typed relationship between two domain entities."""

    name: str = Field(..., min_length=1)
    source_entity: str = Field(..., min_length=1)
    target_entity: str = Field(..., min_length=1)
    source_column: str = Field(..., min_length=1)
    target_column: str = Field(default="id", min_length=1)
    kind: RelationshipKind = RelationshipKind.ONE_TO_MANY
    on_delete: str = "RESTRICT"


class DatabaseSelectionRationale(BaseModel):
    """Justified database selection with trade-offs and reused capabilities."""

    primary_engine: DatabaseEngine
    secondary_engines: list[str] = Field(default_factory=list)
    durable_persistence: bool = True
    rationale: list[str] = Field(default_factory=list)
    rejected_alternatives: dict[str, str] = Field(default_factory=dict)
    reused_capabilities: list[str] = Field(default_factory=list)


class IndexPlan(BaseModel):
    """Planned database index."""

    name: str = Field(..., min_length=1)
    table: str = Field(..., min_length=1)
    columns: list[str] = Field(..., min_length=1)
    unique: bool = False
    index_type: str = "btree"
    rationale: str = ""


class ConstraintPlan(BaseModel):
    """Planned database constraint."""

    name: str = Field(..., min_length=1)
    table: str = Field(..., min_length=1)
    kind: str = Field(..., min_length=1)
    columns: list[str] = Field(..., min_length=1)
    reference_table: str | None = None
    reference_columns: list[str] = Field(default_factory=list)
    check_expression: str | None = None


class AuthorizationRule(BaseModel):
    """Entity-level role authorization rule."""

    entity: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    allowed_actions: list[str] = Field(default_factory=list)
    require_same_tenant: bool = True


class DataOwnershipSpec(BaseModel):
    """Ownership record for a domain entity."""

    entity: str = Field(..., min_length=1)
    owner_service: str = Field(..., min_length=1)
    steward_role: str = "admin"
    contains_pii: bool = False
    tenant_scoped: bool = True


class TenantBoundaryPolicy(BaseModel):
    """Data ownership, tenant isolation, and authorization boundary policy."""

    isolation_mode: TenantIsolationMode
    tenant_key_column: str = "tenant_id"
    enforce_row_level_filter: bool = True
    cross_tenant_access_denied: bool = True
    ownership: list[DataOwnershipSpec] = Field(default_factory=list)
    authorization_rules: list[AuthorizationRule] = Field(default_factory=list)


class BackupRestorePlan(BaseModel):
    """Backup, restore, and disaster recovery plan."""

    strategy: str = "automated_daily_snapshot_plus_pitr"
    rpo_minutes: int = Field(default=15, ge=1)
    rto_minutes: int = Field(default=60, ge=1)
    point_in_time_recovery: bool = True
    encryption_at_rest: str = "AES-256"
    restore_verification_cadence: str = "weekly"
    restore_runbook_steps: list[str] = Field(default_factory=list)


class RetentionPolicy(BaseModel):
    """Data retention policy per entity or data class."""

    entity: str = Field(..., min_length=1)
    active_retention_days: int = Field(default=365, ge=1)
    archive_after_days: int | None = 365
    purge_after_days: int | None = 2555
    legal_hold_supported: bool = True


class ExportDeletionPlan(BaseModel):
    """Tenant-scoped data export and deletion (e.g., GDPR erasure) plan."""

    export_formats: list[str] = Field(default_factory=lambda: ["json", "csv"])
    tenant_scoped_export: bool = True
    deletion_mode: str = "soft_delete_then_cryptographic_purge"
    cascade_order: list[str] = Field(default_factory=list)
    pii_anonymization_fields: dict[str, list[str]] = Field(default_factory=dict)
    audit_log_preserved: bool = True


class DataLifecyclePlan(BaseModel):
    """Combined backup, restore, retention, export, and deletion plan."""

    backup_restore: BackupRestorePlan
    retention_policies: list[RetentionPolicy] = Field(default_factory=list)
    export_deletion: ExportDeletionPlan


class MigrationSpec(BaseModel):
    """Typed migration step with optional destructive plan and rollback/restore metadata."""

    version: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    up_sql: str = Field(..., min_length=1)
    down_sql: str = ""
    reversible: bool = True
    destructive: bool = False
    destructive_plan: str | None = None
    rollback_strategy: str | None = None
    restore_strategy: str | None = None
    data_assumptions: list[str] = Field(default_factory=list)


class MigrationCompatibilityFinding(BaseModel):
    """Individual compatibility or safety finding for a migration."""

    version: str
    severity: str  # "error" | "warning" | "info"
    code: str
    message: str
    destructive: bool = False


class MigrationCompatibilityReport(BaseModel):
    """Result of checking migrations for compatibility and destructive-change safety."""

    compatible: bool
    destructive_detected: bool
    destructive_approved: bool
    findings: list[MigrationCompatibilityFinding] = Field(default_factory=list)
    checked_versions: list[str] = Field(default_factory=list)


class MigrationExecutionReport(BaseModel):
    """Result of executing migrations against clean and previous-version databases."""

    passed: bool
    clean_db_passed: bool
    previous_version_db_passed: bool
    rollback_passed: bool
    applied_versions: list[str] = Field(default_factory=list)
    preserved_row_count: int = 0
    errors: list[str] = Field(default_factory=list)


class PersistenceAuditResult(BaseModel):
    """Audit result verifying persistence claims against actual storage implementation."""

    valid: bool
    claims_persistence: bool
    detected_storage_backends: list[str] = Field(default_factory=list)
    in_memory_only_violations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TenantBoundaryTestResult(BaseModel):
    """Result of testing tenant isolation and role authorization boundaries."""

    passed: bool
    cross_tenant_read_blocked: bool
    cross_tenant_write_blocked: bool
    unauthorized_role_blocked: bool
    authorized_role_allowed: bool
    violations: list[str] = Field(default_factory=list)


class DataArchitecturePlan(BaseModel):
    """Complete P3-05 Data Architecture & Migration Intelligence plan."""

    project_name: str = Field(..., min_length=1)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    database_selection: DatabaseSelectionRationale
    entities: list[DomainEntitySpec] = Field(default_factory=list)
    relationships: list[RelationshipSpec] = Field(default_factory=list)
    indexes: list[IndexPlan] = Field(default_factory=list)
    constraints: list[ConstraintPlan] = Field(default_factory=list)
    migrations: list[MigrationSpec] = Field(default_factory=list)
    tenant_policy: TenantBoundaryPolicy
    lifecycle_plan: DataLifecyclePlan
    compatibility_report: MigrationCompatibilityReport
    reused_capabilities: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
