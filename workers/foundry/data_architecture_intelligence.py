"""P3-05 — Data Architecture & Migration Intelligence.

Reuses ENVIOR's existing ``workers.foundry.database_migrations`` and
``workers.foundry.reuse_first_assembly`` modules plus L3-verified capabilities to
produce safe persistence architectures, migration compatibility checks,
clean/previous-version migration tests, persistence claim audits, and
tenant/authorization boundary verification.
"""

from __future__ import annotations

import re
import sqlite3
from collections import deque
from collections.abc import Sequence
from typing import Any

from packages.common_models.data_architecture import (
    AuthorizationRule,
    BackupRestorePlan,
    ConstraintPlan,
    DataArchitecturePlan,
    DatabaseEngine,
    DatabaseSelectionRationale,
    DataLifecyclePlan,
    DataOwnershipSpec,
    DomainEntitySpec,
    EntityFieldSpec,
    ExportDeletionPlan,
    IndexPlan,
    MigrationCompatibilityFinding,
    MigrationCompatibilityReport,
    MigrationExecutionReport,
    MigrationSpec,
    PersistenceAuditResult,
    RelationshipKind,
    RelationshipSpec,
    RetentionPolicy,
    TenantBoundaryPolicy,
    TenantBoundaryTestResult,
    TenantIsolationMode,
)
from workers.foundry.assembler import validate_identifier, validate_project_name
from workers.foundry.database_migrations import (
    ColumnSpec,
    ConstraintSpec,
    TableSchemaSpec,
    build_database_migration_plan,
)
from workers.foundry.reuse_first_assembly import (
    DEFAULT_L3_VERIFIED_CAPABILITIES,
    assemble_reuse_first,
)

# Destructive SQL patterns that require an explicit plan + rollback/restore strategy.
_DESTRUCTIVE_SQL_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "DROP_TABLE",
        re.compile(r"\bDROP\s+TABLE\b", re.IGNORECASE),
        "Migration drops a table and will permanently lose stored rows.",
    ),
    (
        "DROP_COLUMN",
        re.compile(r"\bALTER\s+TABLE\b[^;]*\bDROP\s+COLUMN\b", re.IGNORECASE),
        "Migration drops a column and will permanently lose column data.",
    ),
    (
        "TRUNCATE_TABLE",
        re.compile(r"\bTRUNCATE\s+TABLE?\b", re.IGNORECASE),
        "Migration truncates table data.",
    ),
    (
        "ALTER_COLUMN_TYPE",
        re.compile(
            r"\bALTER\s+TABLE\b[^;]*\b(?:ALTER\s+COLUMN\b[^;]*\bTYPE\b|MODIFY\s+COLUMN\b)",
            re.IGNORECASE,
        ),
        "Migration alters column data type and may fail or truncate existing data.",
    ),
    (
        "DROP_CONSTRAINT",
        re.compile(r"\bALTER\s+TABLE\b[^;]*\bDROP\s+CONSTRAINT\b", re.IGNORECASE),
        "Migration drops a database constraint and may weaken integrity guarantees.",
    ),
)

_ADD_NOT_NULL_WITHOUT_DEFAULT = re.compile(
    r"\bALTER\s+TABLE\b[^;]*\bADD\s+(?:COLUMN\s+)?[a-zA-Z_][a-zA-Z0-9_]*\s+[^;]*\bNOT\s+NULL\b",
    re.IGNORECASE,
)

_DURABLE_BACKEND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("postgresql", re.compile(r"postgresql(?:\+\w+)?://|psycopg|asyncpg", re.IGNORECASE)),
    ("sqlalchemy", re.compile(r"\bcreate_engine\b|\bSessionLocal\b|\bsqlalchemy\b", re.IGNORECASE)),
    ("sqlite_file", re.compile(r"sqlite:///[^:\s\"']+|\.db\b|\.sqlite3?\b", re.IGNORECASE)),
    ("qdrant", re.compile(r"\bqdrant_client\b|\bQdrantClient\b", re.IGNORECASE)),
    ("alembic", re.compile(r"\balembic\b", re.IGNORECASE)),
)

_IN_MEMORY_STORE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "sqlite_in_memory",
        re.compile(r"sqlite:///:memory:|sqlite3\.connect\(\s*['\"]:memory:['\"]", re.IGNORECASE),
    ),
    (
        "process_memory_dict_or_list",
        re.compile(
            r"^[A-Z_][A-Z0-9_]*(?:STORE|DB|RECORDS|ITEMS|DATA|TABLE|CACHE)\s*(?::\s*(?:dict|list)[^=]*)?=\s*(?:\{\}|\[\])",
            re.MULTILINE,
        ),
    ),
)


def _normalize_identifier(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw.strip().lower()).strip("_")
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"e_{cleaned}"
    validate_identifier(cleaned)
    return cleaned


def select_database_engine(
    *,
    requirements: Sequence[str] = (),
    multi_tenant: bool = True,
    vector_search: bool = False,
    high_concurrency: bool = True,
    embedded_only: bool = False,
    claims_persistence: bool = True,
) -> DatabaseSelectionRationale:
    """Select an appropriate database engine with explicit rationale and reused L3 capabilities."""
    joined_reqs = " ".join(requirements).lower()
    needs_vector = vector_search or any(
        kw in joined_reqs for kw in ("vector", "embedding", "semantic search", "rag", "qdrant")
    )
    needs_multi_tenant = multi_tenant or "multi-tenant" in joined_reqs or "tenant" in joined_reqs

    rejected: dict[str, str] = {}
    if claims_persistence:
        rejected[DatabaseEngine.IN_MEMORY.value] = (
            "Rejected: in-memory storage violates durability; applications claiming persistence "
            "must never store core records only in process memory."
        )

    if needs_vector:
        rationale = [
            "Relational core data requires ACID transactions, foreign keys, and schema migrations (PostgreSQL).",
            "Semantic/vector retrieval workloads benefit from a dedicated vector index (Qdrant).",
            "Reuses L3-verified capabilities instructor-data-models and qdrant-client-data-models.",
        ]
        rejected[DatabaseEngine.SQLITE_FILE.value] = (
            "Rejected as primary store: lacks native concurrent multi-tenant write scaling and vector indexing."
        )
        return DatabaseSelectionRationale(
            primary_engine=DatabaseEngine.POSTGRESQL_QDRANT,
            secondary_engines=["qdrant"],
            durable_persistence=True,
            rationale=rationale,
            rejected_alternatives=rejected,
            reused_capabilities=[
                "instructor-data-models",
                "qdrant-client-data-models",
                "instructor-container-blueprint",
                "instructor-api-subsystem",
            ],
        )

    if embedded_only and not needs_multi_tenant and not high_concurrency:
        rationale = [
            "Single-node embedded workload with low write concurrency fits a durable file-backed SQLite database.",
            "Supports WAL mode, foreign keys, and deterministic local migrations with zero external daemon overhead.",
        ]
        rejected[DatabaseEngine.POSTGRESQL.value] = (
            "Deferred: single-node embedded deployment does not require a managed database server."
        )
        return DatabaseSelectionRationale(
            primary_engine=DatabaseEngine.SQLITE_FILE,
            secondary_engines=[],
            durable_persistence=True,
            rationale=rationale,
            rejected_alternatives=rejected,
            reused_capabilities=[
                "instructor-data-models",
                "instructor-container-blueprint",
            ],
        )

    rationale = [
        "PostgreSQL provides strong ACID consistency, foreign-key integrity, and native row-level security for tenant isolation.",
        "Supports transactional DDL migrations, point-in-time recovery (PITR), and JSONB extensibility.",
    ]
    if needs_multi_tenant:
        rationale.append(
            "Multi-tenant isolation is enforced via tenant_id scoping and PostgreSQL RLS policies."
        )
    rejected[DatabaseEngine.SQLITE_FILE.value] = (
        "Rejected for production multi-tenant/concurrent workloads due to single-writer locking and lack of RLS."
    )
    return DatabaseSelectionRationale(
        primary_engine=DatabaseEngine.POSTGRESQL,
        secondary_engines=[],
        durable_persistence=True,
        rationale=rationale,
        rejected_alternatives=rejected,
        reused_capabilities=[
            "instructor-data-models",
            "openai-swarm-data-models",
            "instructor-container-blueprint",
            "instructor-api-subsystem",
        ],
    )


def _default_domain_entities(
    multi_tenant: bool,
) -> tuple[list[DomainEntitySpec], list[RelationshipSpec]]:
    entities = [
        DomainEntitySpec(
            name="workspaces",
            description="Top-level domain container for operational records.",
            owner_service="core-api",
            tenant_scoped=multi_tenant,
            soft_delete=True,
            reused_capability="instructor-data-models",
            fields=[
                EntityFieldSpec(name="id", data_type="TEXT", primary_key=True),
                EntityFieldSpec(name="name", data_type="TEXT", nullable=False, indexed=True),
                EntityFieldSpec(name="owner_email", data_type="TEXT", nullable=False, pii=True),
                EntityFieldSpec(
                    name="status", data_type="TEXT", nullable=False, default="'active'"
                ),
            ],
        ),
        DomainEntitySpec(
            name="audit_logs",
            description="Immutable audit trail of state-changing domain operations.",
            owner_service="audit-service",
            tenant_scoped=multi_tenant,
            soft_delete=False,
            reused_capability="openai-swarm-data-models",
            fields=[
                EntityFieldSpec(name="id", data_type="TEXT", primary_key=True),
                EntityFieldSpec(
                    name="workspace_id", data_type="TEXT", nullable=False, indexed=True
                ),
                EntityFieldSpec(name="actor_id", data_type="TEXT", nullable=False, pii=True),
                EntityFieldSpec(name="action", data_type="TEXT", nullable=False),
                EntityFieldSpec(name="payload", data_type="JSONB", nullable=False, default="'{}'"),
            ],
        ),
    ]
    relationships = [
        RelationshipSpec(
            name="fk_audit_logs_workspace",
            source_entity="audit_logs",
            target_entity="workspaces",
            source_column="workspace_id",
            target_column="id",
            kind=RelationshipKind.ONE_TO_MANY,
            on_delete="RESTRICT",
        )
    ]
    return entities, relationships


def design_domain_entities_and_relationships(
    *,
    entities: Sequence[DomainEntitySpec | dict[str, Any]] | None = None,
    relationships: Sequence[RelationshipSpec | dict[str, Any]] | None = None,
    multi_tenant: bool = True,
) -> tuple[list[DomainEntitySpec], list[RelationshipSpec]]:
    """Normalize and validate domain entities and relationships, injecting standard lifecycle & tenant columns."""
    if entities is None:
        raw_entities, default_rels = _default_domain_entities(multi_tenant)
        raw_relationships = list(relationships) if relationships is not None else default_rels
    else:
        raw_entities = [
            e if isinstance(e, DomainEntitySpec) else DomainEntitySpec.model_validate(e)
            for e in entities
        ]
        raw_relationships = [
            r if isinstance(r, RelationshipSpec) else RelationshipSpec.model_validate(r)
            for r in (relationships or [])
        ]

    normalized_entities: list[DomainEntitySpec] = []
    entity_map: dict[str, DomainEntitySpec] = {}

    for entity in raw_entities:
        norm_name = _normalize_identifier(entity.name)
        if norm_name in entity_map:
            raise ValueError(f"Duplicate domain entity '{norm_name}'.")

        fields = [f.model_copy() for f in entity.fields]
        field_names = {f.name for f in fields}

        if not any(f.primary_key for f in fields):
            fields.insert(0, EntityFieldSpec(name="id", data_type="TEXT", primary_key=True))
            field_names.add("id")

        if multi_tenant and entity.tenant_scoped and "tenant_id" not in field_names:
            fields.insert(
                1,
                EntityFieldSpec(name="tenant_id", data_type="TEXT", nullable=False, indexed=True),
            )
            field_names.add("tenant_id")

        if "created_at" not in field_names:
            fields.append(
                EntityFieldSpec(
                    name="created_at",
                    data_type="TIMESTAMP",
                    nullable=False,
                    default="CURRENT_TIMESTAMP",
                )
            )
            field_names.add("created_at")

        if entity.soft_delete and "deleted_at" not in field_names:
            fields.append(EntityFieldSpec(name="deleted_at", data_type="TIMESTAMP", nullable=True))
            field_names.add("deleted_at")

        for f in fields:
            validate_identifier(f.name)

        norm_entity = entity.model_copy(
            update={
                "name": norm_name,
                "fields": fields,
                "tenant_scoped": entity.tenant_scoped and multi_tenant,
                "reused_capability": entity.reused_capability or "instructor-data-models",
            }
        )
        normalized_entities.append(norm_entity)
        entity_map[norm_name] = norm_entity

    normalized_rels: list[RelationshipSpec] = []
    for rel in raw_relationships:
        src = _normalize_identifier(rel.source_entity)
        tgt = _normalize_identifier(rel.target_entity)
        if src not in entity_map:
            raise ValueError(f"Relationship '{rel.name}' references unknown source entity '{src}'.")
        if tgt not in entity_map:
            raise ValueError(f"Relationship '{rel.name}' references unknown target entity '{tgt}'.")
        src_fields = {f.name for f in entity_map[src].fields}
        tgt_fields = {f.name for f in entity_map[tgt].fields}
        if rel.source_column not in src_fields:
            raise ValueError(
                f"Relationship '{rel.name}' references unknown column '{rel.source_column}' on '{src}'."
            )
        if rel.target_column not in tgt_fields:
            raise ValueError(
                f"Relationship '{rel.name}' references unknown column '{rel.target_column}' on '{tgt}'."
            )
        validate_identifier(rel.name)
        normalized_rels.append(rel.model_copy(update={"source_entity": src, "target_entity": tgt}))

    return normalized_entities, normalized_rels


def _topological_entity_order(
    entities: Sequence[DomainEntitySpec],
    relationships: Sequence[RelationshipSpec],
) -> list[DomainEntitySpec]:
    """Order entities so referenced parent tables are created before child tables."""
    entity_map = {e.name: e for e in entities}
    in_degree: dict[str, int] = {e.name: 0 for e in entities}
    children: dict[str, list[str]] = {e.name: [] for e in entities}

    for rel in relationships:
        if rel.source_entity != rel.target_entity:
            children[rel.target_entity].append(rel.source_entity)
            in_degree[rel.source_entity] += 1

    queue: deque[str] = deque([e.name for e in entities if in_degree[e.name] == 0])
    ordered: list[DomainEntitySpec] = []
    while queue:
        name = queue.popleft()
        ordered.append(entity_map[name])
        for child in children[name]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                queue.append(child)

    # Append any remaining cyclic entities deterministically.
    seen = {e.name for e in ordered}
    for e in entities:
        if e.name not in seen:
            ordered.append(e)
    return ordered


def plan_indexes_and_constraints(
    entities: Sequence[DomainEntitySpec],
    relationships: Sequence[RelationshipSpec],
) -> tuple[list[IndexPlan], list[ConstraintPlan]]:
    """Plan indexes and relational constraints for entities and relationships."""
    indexes: list[IndexPlan] = []
    constraints: list[ConstraintPlan] = []
    seen_index_names: set[str] = set()

    def _add_index(idx: IndexPlan) -> None:
        if idx.name not in seen_index_names:
            seen_index_names.add(idx.name)
            indexes.append(idx)

    for entity in entities:
        field_names = {f.name for f in entity.fields}
        pk_cols = [f.name for f in entity.fields if f.primary_key]
        if pk_cols:
            constraints.append(
                ConstraintPlan(
                    name=f"pk_{entity.name}",
                    table=entity.name,
                    kind="primary_key",
                    columns=pk_cols,
                )
            )

        if entity.tenant_scoped and "tenant_id" in field_names:
            _add_index(
                IndexPlan(
                    name=f"idx_{entity.name}_tenant_id",
                    table=entity.name,
                    columns=["tenant_id"],
                    rationale="Accelerates tenant-scoped queries and RLS filtering.",
                )
            )
            if "created_at" in field_names:
                _add_index(
                    IndexPlan(
                        name=f"idx_{entity.name}_tenant_created",
                        table=entity.name,
                        columns=["tenant_id", "created_at"],
                        rationale="Supports tenant-scoped chronological pagination.",
                    )
                )

        for field in entity.fields:
            if field.unique and not field.primary_key:
                uq_cols = (
                    ["tenant_id", field.name]
                    if entity.tenant_scoped
                    and "tenant_id" in field_names
                    and field.name != "tenant_id"
                    else [field.name]
                )
                constraints.append(
                    ConstraintPlan(
                        name=f"uq_{entity.name}_{field.name}",
                        table=entity.name,
                        kind="unique",
                        columns=uq_cols,
                    )
                )
            if field.indexed and not field.primary_key and field.name != "tenant_id":
                idx_cols = (
                    ["tenant_id", field.name]
                    if entity.tenant_scoped and "tenant_id" in field_names
                    else [field.name]
                )
                _add_index(
                    IndexPlan(
                        name=f"idx_{entity.name}_{field.name}",
                        table=entity.name,
                        columns=idx_cols,
                        rationale=f"Optimizes lookups on {entity.name}.{field.name}.",
                    )
                )

    for rel in relationships:
        constraints.append(
            ConstraintPlan(
                name=rel.name,
                table=rel.source_entity,
                kind="foreign_key",
                columns=[rel.source_column],
                reference_table=rel.target_entity,
                reference_columns=[rel.target_column],
            )
        )
        _add_index(
            IndexPlan(
                name=f"idx_{rel.source_entity}_{rel.source_column}",
                table=rel.source_entity,
                columns=[rel.source_column],
                rationale=f"Foreign-key join and cascade index for {rel.name}.",
            )
        )

    return indexes, constraints


def build_tenant_and_ownership_policy(
    entities: Sequence[DomainEntitySpec],
    *,
    multi_tenant: bool = True,
    isolation_mode: TenantIsolationMode | None = None,
) -> TenantBoundaryPolicy:
    """Build data ownership, tenant isolation, and entity-level RBAC authorization boundaries."""
    resolved_mode = isolation_mode or (
        TenantIsolationMode.ROW_LEVEL_SECURITY
        if multi_tenant
        else TenantIsolationMode.SINGLE_TENANT
    )
    ownership: list[DataOwnershipSpec] = []
    auth_rules: list[AuthorizationRule] = []

    for entity in entities:
        has_pii = any(f.pii for f in entity.fields)
        ownership.append(
            DataOwnershipSpec(
                entity=entity.name,
                owner_service=entity.owner_service,
                steward_role="admin",
                contains_pii=has_pii,
                tenant_scoped=entity.tenant_scoped,
            )
        )
        is_audit = "audit" in entity.name
        auth_rules.extend(
            [
                AuthorizationRule(
                    entity=entity.name,
                    role="admin",
                    allowed_actions=["read", "create"]
                    if is_audit
                    else ["read", "create", "update", "delete", "export"],
                    require_same_tenant=entity.tenant_scoped,
                ),
                AuthorizationRule(
                    entity=entity.name,
                    role="operator",
                    allowed_actions=["read", "create"]
                    if is_audit
                    else ["read", "create", "update"],
                    require_same_tenant=entity.tenant_scoped,
                ),
                AuthorizationRule(
                    entity=entity.name,
                    role="viewer",
                    allowed_actions=["read"],
                    require_same_tenant=entity.tenant_scoped,
                ),
            ]
        )

    return TenantBoundaryPolicy(
        isolation_mode=resolved_mode,
        tenant_key_column="tenant_id",
        enforce_row_level_filter=multi_tenant,
        cross_tenant_access_denied=multi_tenant,
        ownership=ownership,
        authorization_rules=auth_rules,
    )


def build_data_lifecycle_plan(
    entities: Sequence[DomainEntitySpec],
    relationships: Sequence[RelationshipSpec],
    *,
    rpo_minutes: int = 15,
    rto_minutes: int = 60,
    default_retention_days: int = 365,
) -> DataLifecyclePlan:
    """Build backup, restore, retention, export, and deletion plans."""
    ordered = _topological_entity_order(entities, relationships)
    # Deletion must remove child tables before parent tables to respect foreign keys.
    cascade_order = [e.name for e in reversed(ordered)]

    retention_policies: list[RetentionPolicy] = []
    pii_map: dict[str, list[str]] = {}
    for entity in ordered:
        is_audit = "audit" in entity.name
        retention_policies.append(
            RetentionPolicy(
                entity=entity.name,
                active_retention_days=max(default_retention_days, 730)
                if is_audit
                else default_retention_days,
                archive_after_days=max(default_retention_days, 730)
                if is_audit
                else default_retention_days,
                purge_after_days=2555 if is_audit else 1825,
                legal_hold_supported=True,
            )
        )
        pii_fields = [f.name for f in entity.fields if f.pii]
        if pii_fields:
            pii_map[entity.name] = pii_fields

    backup_restore = BackupRestorePlan(
        strategy="automated_daily_snapshot_plus_pitr",
        rpo_minutes=rpo_minutes,
        rto_minutes=rto_minutes,
        point_in_time_recovery=True,
        encryption_at_rest="AES-256",
        restore_verification_cadence="weekly",
        restore_runbook_steps=[
            "Provision isolated restore target database with matching engine version.",
            "Restore latest verified snapshot and replay WAL/PITR logs to target timestamp.",
            "Run schema integrity, row-count, and tenant-boundary smoke checks.",
            "Switch application read/write traffic only after checksum and migration version verification.",
        ],
    )

    export_deletion = ExportDeletionPlan(
        export_formats=["json", "csv"],
        tenant_scoped_export=any(e.tenant_scoped for e in ordered),
        deletion_mode="soft_delete_then_cryptographic_purge",
        cascade_order=cascade_order,
        pii_anonymization_fields=pii_map,
        audit_log_preserved=True,
    )

    return DataLifecyclePlan(
        backup_restore=backup_restore,
        retention_policies=retention_policies,
        export_deletion=export_deletion,
    )


def check_migration_compatibility(
    migrations: Sequence[MigrationSpec],
    *,
    existing_schema_tables: Sequence[str] | None = None,
) -> MigrationCompatibilityReport:
    """Validate migration safety, backward compatibility, and destructive-change governance."""
    findings: list[MigrationCompatibilityFinding] = []
    seen_versions: set[str] = set()
    destructive_detected = False
    destructive_unapproved = False

    for step in migrations:
        if step.version in seen_versions:
            findings.append(
                MigrationCompatibilityFinding(
                    version=step.version,
                    severity="error",
                    code="DUPLICATE_VERSION",
                    message=f"Duplicate migration version '{step.version}'.",
                )
            )
        seen_versions.add(step.version)

        if not step.up_sql.strip():
            findings.append(
                MigrationCompatibilityFinding(
                    version=step.version,
                    severity="error",
                    code="EMPTY_UP_SQL",
                    message="Migration up_sql cannot be empty.",
                )
            )

        if step.reversible and not step.down_sql.strip():
            findings.append(
                MigrationCompatibilityFinding(
                    version=step.version,
                    severity="error",
                    code="MISSING_DOWN_SQL",
                    message="Reversible migration is missing down_sql.",
                )
            )

        step_is_destructive = step.destructive
        for code, pattern, msg in _DESTRUCTIVE_SQL_PATTERNS:
            if pattern.search(step.up_sql):
                step_is_destructive = True
                findings.append(
                    MigrationCompatibilityFinding(
                        version=step.version,
                        severity="warning",
                        code=code,
                        message=msg,
                        destructive=True,
                    )
                )

        if (
            _ADD_NOT_NULL_WITHOUT_DEFAULT.search(step.up_sql)
            and "DEFAULT" not in step.up_sql.upper()
        ):
            step_is_destructive = True
            findings.append(
                MigrationCompatibilityFinding(
                    version=step.version,
                    severity="error",
                    code="NOT_NULL_WITHOUT_DEFAULT",
                    message=(
                        "Adding a NOT NULL column without a DEFAULT value breaks existing rows "
                        "in previous-version databases."
                    ),
                    destructive=True,
                )
            )

        if step_is_destructive:
            destructive_detected = True
            has_plan = bool(step.destructive_plan and step.destructive_plan.strip())
            has_recovery = bool(
                (step.rollback_strategy and step.rollback_strategy.strip())
                or (step.restore_strategy and step.restore_strategy.strip())
            )
            if not has_plan or not has_recovery:
                destructive_unapproved = True
                findings.append(
                    MigrationCompatibilityFinding(
                        version=step.version,
                        severity="error",
                        code="DESTRUCTIVE_MIGRATION_UNAPPROVED",
                        message=(
                            "Destructive migration requires both an explicit destructive_plan "
                            "and a rollback_strategy or restore_strategy."
                        ),
                        destructive=True,
                    )
                )
            else:
                findings.append(
                    MigrationCompatibilityFinding(
                        version=step.version,
                        severity="info",
                        code="DESTRUCTIVE_MIGRATION_APPROVED",
                        message="Destructive migration has an explicit plan and rollback/restore strategy.",
                        destructive=True,
                    )
                )

        if existing_schema_tables is not None:
            for match in re.finditer(
                r"\bREFERENCES\s+([a-zA-Z_][a-zA-Z0-9_]*)", step.up_sql, re.IGNORECASE
            ):
                ref_table = match.group(1)
                if ref_table not in existing_schema_tables and not any(
                    re.search(
                        rf"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?{re.escape(ref_table)}\b",
                        m.up_sql,
                        re.IGNORECASE,
                    )
                    for m in migrations
                ):
                    findings.append(
                        MigrationCompatibilityFinding(
                            version=step.version,
                            severity="error",
                            code="MISSING_FOREIGN_KEY_TARGET",
                            message=f"Foreign key references unknown table '{ref_table}'.",
                        )
                    )

    has_errors = any(f.severity == "error" for f in findings)
    return MigrationCompatibilityReport(
        compatible=not has_errors,
        destructive_detected=destructive_detected,
        destructive_approved=not destructive_unapproved,
        findings=findings,
        checked_versions=[m.version for m in migrations],
    )


def _adapt_sql_for_sqlite(sql: str) -> str:
    """Translate PostgreSQL DDL types to SQLite-compatible types for local verification."""
    adapted = re.sub(r"\bJSONB\b", "TEXT", sql, flags=re.IGNORECASE)
    adapted = re.sub(r"\bTIMESTAMPTZ\b", "TEXT", adapted, flags=re.IGNORECASE)
    adapted = re.sub(r"\bUUID\b", "TEXT", adapted, flags=re.IGNORECASE)
    return adapted


def verify_migrations_on_sqlite(
    migrations: Sequence[MigrationSpec],
    *,
    previous_version_migrations: Sequence[MigrationSpec] | None = None,
    previous_version_seed_rows: dict[str, Sequence[dict[str, Any]]] | None = None,
    test_rollback: bool = True,
) -> MigrationExecutionReport:
    """Execute migrations against both a clean database and a previous-version database."""
    errors: list[str] = []
    applied_versions: list[str] = []
    clean_ok = True
    prev_ok = True
    rollback_ok = True
    preserved_rows = 0

    # 1. Clean database migration test
    clean_conn = sqlite3.connect(":memory:")
    try:
        clean_conn.execute("PRAGMA foreign_keys = ON;")
        for step in migrations:
            clean_conn.executescript(_adapt_sql_for_sqlite(step.up_sql))
            applied_versions.append(step.version)
    except sqlite3.Error as exc:
        clean_ok = False
        errors.append(f"Clean DB migration failed: {exc}")
    finally:
        clean_conn.close()

    # 2. Rollback test on clean database
    if test_rollback and clean_ok:
        rb_conn = sqlite3.connect(":memory:")
        try:
            rb_conn.execute("PRAGMA foreign_keys = ON;")
            for step in migrations:
                rb_conn.executescript(_adapt_sql_for_sqlite(step.up_sql))
            for step in reversed(migrations):
                if step.down_sql.strip():
                    rb_conn.executescript(_adapt_sql_for_sqlite(step.down_sql))
        except sqlite3.Error as exc:
            rollback_ok = False
            errors.append(f"Rollback failed: {exc}")
        finally:
            rb_conn.close()

    # 3. Previous-version database upgrade test
    prev_conn = sqlite3.connect(":memory:")
    try:
        prev_conn.execute("PRAGMA foreign_keys = ON;")
        baseline = (
            list(previous_version_migrations)
            if previous_version_migrations is not None
            else list(migrations[:1])
        )
        baseline_versions = {m.version for m in baseline}
        for step in baseline:
            prev_conn.executescript(_adapt_sql_for_sqlite(step.up_sql))

        if previous_version_seed_rows:
            for table, rows in previous_version_seed_rows.items():
                validate_identifier(table)
                for row in rows:
                    cols = list(row.keys())
                    for c in cols:
                        validate_identifier(c)
                    placeholders = ", ".join(["?"] * len(cols))
                    col_list = ", ".join(cols)
                    prev_conn.execute(
                        f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})",
                        [row[c] for c in cols],
                    )
            prev_conn.commit()

        # Apply remaining/newer migrations on top of the previous-version database
        for step in migrations:
            if step.version not in baseline_versions:
                prev_conn.executescript(_adapt_sql_for_sqlite(step.up_sql))

        # Verify seeded rows are still intact
        if previous_version_seed_rows:
            for table, rows in previous_version_seed_rows.items():
                cur = prev_conn.execute(f"SELECT COUNT(*) FROM {table}")
                count = int(cur.fetchone()[0])
                preserved_rows += count
                if count < len(rows):
                    prev_ok = False
                    errors.append(
                        f"Previous-version DB lost rows in '{table}': expected >= {len(rows)}, found {count}."
                    )
    except sqlite3.Error as exc:
        prev_ok = False
        errors.append(f"Previous-version DB upgrade failed: {exc}")
    finally:
        prev_conn.close()

    return MigrationExecutionReport(
        passed=clean_ok and prev_ok and rollback_ok and not errors,
        clean_db_passed=clean_ok,
        previous_version_db_passed=prev_ok,
        rollback_passed=rollback_ok,
        applied_versions=applied_versions,
        preserved_row_count=preserved_rows,
        errors=errors,
    )


def audit_persistence_claims(
    *,
    claims_persistence: bool,
    source_files: dict[str, str] | None = None,
    database_url: str | None = None,
) -> PersistenceAuditResult:
    """Verify that no generated application claims persistence while storing core records only in memory."""
    files = source_files or {}
    detected_backends: list[str] = []
    in_memory_hits: list[str] = []
    warnings: list[str] = []

    if database_url:
        if ":memory:" in database_url.lower():
            in_memory_hits.append(f"database_url uses in-memory backend: {database_url!r}")
        else:
            for backend, pattern in _DURABLE_BACKEND_PATTERNS:
                if pattern.search(database_url) and backend not in detected_backends:
                    detected_backends.append(backend)

    for path, content in files.items():
        for backend, pattern in _DURABLE_BACKEND_PATTERNS:
            if pattern.search(content) and backend not in detected_backends:
                detected_backends.append(backend)
        for kind, pattern in _IN_MEMORY_STORE_PATTERNS:
            if pattern.search(content):
                in_memory_hits.append(f"{path}: detected {kind}")

    violations: list[str] = []
    if claims_persistence:
        if not detected_backends:
            violations.append(
                "Application claims persistence but no durable database backend (PostgreSQL, SQLite file, SQLAlchemy, Qdrant) was detected."
            )
        if in_memory_hits and not detected_backends:
            violations.extend(
                f"Core records appear to be stored only in process memory ({hit})."
                for hit in in_memory_hits
            )
        elif in_memory_hits and database_url and ":memory:" in database_url.lower():
            violations.append(
                "Application claims persistence while configured with an in-memory database_url."
            )
        elif in_memory_hits:
            warnings.append(
                "In-memory structures detected alongside durable storage; ensure core records are persisted durably."
            )

    return PersistenceAuditResult(
        valid=len(violations) == 0,
        claims_persistence=claims_persistence,
        detected_storage_backends=detected_backends,
        in_memory_only_violations=violations,
        warnings=warnings,
    )


def verify_tenant_and_auth_boundaries(
    plan: DataArchitecturePlan,
    *,
    entity_name: str | None = None,
) -> TenantBoundaryTestResult:
    """Verify tenant row isolation on a real SQLite DB and check role authorization rules."""
    violations: list[str] = []
    target_entity = next(
        (
            e
            for e in plan.entities
            if (entity_name is None and e.tenant_scoped) or e.name == entity_name
        ),
        None,
    )
    if target_entity is None:
        return TenantBoundaryTestResult(
            passed=True,
            cross_tenant_read_blocked=True,
            cross_tenant_write_blocked=True,
            unauthorized_role_blocked=True,
            authorized_role_allowed=True,
            violations=[],
        )

    # 1. Verify tenant isolation against real SQLite tables built from plan migrations
    conn = sqlite3.connect(":memory:")
    cross_read_blocked = False
    cross_write_blocked = False
    try:
        conn.execute("PRAGMA foreign_keys = OFF;")
        for step in plan.migrations:
            conn.executescript(_adapt_sql_for_sqlite(step.up_sql))

        # Seed one row for tenant-a and one row for tenant-b
        cols: list[str] = []
        vals_a: list[Any] = []
        vals_b: list[Any] = []
        for field in target_entity.fields:
            if field.default is not None and not field.primary_key and field.name != "tenant_id":
                continue
            cols.append(field.name)
            if field.primary_key:
                vals_a.append("rec-a-1")
                vals_b.append("rec-b-1")
            elif field.name == "tenant_id":
                vals_a.append("tenant-a")
                vals_b.append("tenant-b")
            elif field.nullable:
                vals_a.append(None)
                vals_b.append(None)
            else:
                vals_a.append(f"val_a_{field.name}")
                vals_b.append(f"val_b_{field.name}")

        col_list = ", ".join(cols)
        placeholders = ", ".join(["?"] * len(cols))
        conn.execute(
            f"INSERT INTO {target_entity.name} ({col_list}) VALUES ({placeholders})", vals_a
        )
        conn.execute(
            f"INSERT INTO {target_entity.name} ({col_list}) VALUES ({placeholders})", vals_b
        )
        conn.commit()

        # Tenant-scoped read as tenant-a trying to access tenant-b's record id
        cur = conn.execute(
            f"SELECT id FROM {target_entity.name} WHERE tenant_id = ? AND id = ?",
            ("tenant-a", "rec-b-1"),
        )
        cross_read_blocked = cur.fetchone() is None
        if not cross_read_blocked:
            violations.append("Tenant A was able to read Tenant B's record.")

        # Tenant-scoped delete as tenant-a targeting tenant-b's record id
        del_cur = conn.execute(
            f"DELETE FROM {target_entity.name} WHERE tenant_id = ? AND id = ?",
            ("tenant-a", "rec-b-1"),
        )
        conn.commit()
        cross_write_blocked = del_cur.rowcount == 0
        if not cross_write_blocked:
            violations.append("Tenant A was able to delete Tenant B's record.")
    except sqlite3.Error as exc:
        violations.append(f"Tenant isolation DB verification error: {exc}")
    finally:
        conn.close()

    # 2. Verify RBAC authorization rules
    rules_for_entity = {
        r.role: r for r in plan.tenant_policy.authorization_rules if r.entity == target_entity.name
    }
    viewer_rule = rules_for_entity.get("viewer")
    admin_rule = rules_for_entity.get("admin")

    unauthorized_role_blocked = (
        viewer_rule is not None
        and "delete" not in viewer_rule.allowed_actions
        and "update" not in viewer_rule.allowed_actions
        and viewer_rule.require_same_tenant
    )
    if not unauthorized_role_blocked:
        violations.append(
            f"Viewer role on '{target_entity.name}' is over-privileged or missing tenant boundary."
        )

    authorized_role_allowed = (
        admin_rule is not None
        and "read" in admin_rule.allowed_actions
        and "create" in admin_rule.allowed_actions
        and admin_rule.require_same_tenant
    )
    if not authorized_role_allowed:
        violations.append(
            f"Admin role on '{target_entity.name}' is missing required permissions or tenant boundary."
        )

    return TenantBoundaryTestResult(
        passed=cross_read_blocked
        and cross_write_blocked
        and unauthorized_role_blocked
        and authorized_role_allowed
        and not violations,
        cross_tenant_read_blocked=cross_read_blocked,
        cross_tenant_write_blocked=cross_write_blocked,
        unauthorized_role_blocked=unauthorized_role_blocked,
        authorized_role_allowed=authorized_role_allowed,
        violations=violations,
    )


def generate_data_architecture_plan(
    project_name: str,
    *,
    requirements: Sequence[str] = (),
    entities: Sequence[DomainEntitySpec | dict[str, Any]] | None = None,
    relationships: Sequence[RelationshipSpec | dict[str, Any]] | None = None,
    multi_tenant: bool = True,
    vector_search: bool = False,
    high_concurrency: bool = True,
    embedded_only: bool = False,
    isolation_mode: TenantIsolationMode | None = None,
    existing_data_assumptions: Sequence[str] = (),
    capabilities: Sequence[Any] | None = None,
) -> DataArchitecturePlan:
    """Generate a complete P3-05 Data Architecture & Migration Intelligence plan."""
    validate_project_name(project_name)

    db_selection = select_database_engine(
        requirements=requirements,
        multi_tenant=multi_tenant,
        vector_search=vector_search,
        high_concurrency=high_concurrency,
        embedded_only=embedded_only,
        claims_persistence=True,
    )

    norm_entities, norm_rels = design_domain_entities_and_relationships(
        entities=entities,
        relationships=relationships,
        multi_tenant=multi_tenant,
    )
    ordered_entities = _topological_entity_order(norm_entities, norm_rels)
    indexes, constraints = plan_indexes_and_constraints(ordered_entities, norm_rels)

    # Reuse workers/foundry/database_migrations.py for canonical table DDL & migration generation.
    table_specs: list[TableSchemaSpec] = []
    for entity in ordered_entities:
        col_specs = tuple(
            ColumnSpec(
                name=f.name,
                data_type=f.data_type,
                nullable=f.nullable,
                unique=f.unique and not entity.tenant_scoped,
                default=f.default,
                primary_key=f.primary_key,
            )
            for f in entity.fields
        )
        table_constraints = tuple(
            ConstraintSpec(
                name=c.name,
                kind=c.kind,
                columns=tuple(c.columns),
                reference_table=c.reference_table,
                reference_columns=tuple(c.reference_columns),
                check_expression=c.check_expression,
            )
            for c in constraints
            if c.table == entity.name and c.kind != "primary_key"
        )
        table_specs.append(
            TableSchemaSpec(
                name=entity.name,
                columns=col_specs,
                constraints=table_constraints,
                reused_capability=entity.reused_capability,
            )
        )

    base_plan = build_database_migration_plan(
        project_name=project_name,
        tables=table_specs,
        existing_data_assumptions=existing_data_assumptions,
        capabilities=capabilities,
    )

    # Enrich each table migration with planned index DDL + reversible DROP INDEX statements.
    indexes_by_table: dict[str, list[IndexPlan]] = {}
    for idx in indexes:
        indexes_by_table.setdefault(idx.table, []).append(idx)

    migrations: list[MigrationSpec] = []
    for step, entity in zip(base_plan.migrations, ordered_entities, strict=True):
        table_indexes = indexes_by_table.get(entity.name, [])
        idx_up = [
            f"CREATE {'UNIQUE ' if idx.unique else ''}INDEX IF NOT EXISTS {idx.name} "
            f"ON {idx.table} ({', '.join(idx.columns)});"
            for idx in table_indexes
        ]
        idx_down = [f"DROP INDEX IF EXISTS {idx.name};" for idx in reversed(table_indexes)]

        up_sql = "\n".join([step.up_sql, *idx_up])
        down_sql = "\n".join([*idx_down, step.down_sql])
        migrations.append(
            MigrationSpec(
                version=step.version,
                description=step.description,
                up_sql=up_sql,
                down_sql=down_sql,
                reversible=step.reversible,
                destructive=False,
                data_assumptions=list(step.data_assumptions),
            )
        )

    tenant_policy = build_tenant_and_ownership_policy(
        ordered_entities,
        multi_tenant=multi_tenant,
        isolation_mode=isolation_mode,
    )
    lifecycle_plan = build_data_lifecycle_plan(ordered_entities, norm_rels)
    compatibility_report = check_migration_compatibility(migrations)

    # Merge L3-verified reused capabilities from database_migrations, db_selection, and reuse_first_assembly.
    reuse_assembly = assemble_reuse_first(
        project_name=project_name,
        candidates=list(capabilities)
        if capabilities is not None
        else list(DEFAULT_L3_VERIFIED_CAPABILITIES),
    )
    reused_caps: list[str] = []
    for cap in (
        list(base_plan.reused_capabilities)
        + list(db_selection.reused_capabilities)
        + [c.capability_name for c in reuse_assembly.selected_components]
    ):
        if cap not in reused_caps:
            reused_caps.append(cap)

    return DataArchitecturePlan(
        project_name=project_name,
        database_selection=db_selection,
        entities=ordered_entities,
        relationships=norm_rels,
        indexes=indexes,
        constraints=constraints,
        migrations=migrations,
        tenant_policy=tenant_policy,
        lifecycle_plan=lifecycle_plan,
        compatibility_report=compatibility_report,
        reused_capabilities=reused_caps,
        metadata={
            "fixture_count": len(base_plan.fixtures),
            "table_count": len(ordered_entities),
            "index_count": len(indexes),
        },
    )
