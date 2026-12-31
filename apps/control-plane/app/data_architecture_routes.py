"""FastAPI Control Plane routes for P3-05 Data Architecture & Migration Intelligence."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from packages.common_models.data_architecture import (
    DomainEntitySpec,
    MigrationSpec,
    RelationshipSpec,
    TenantIsolationMode,
)
from workers.foundry.data_architecture_intelligence import (
    audit_persistence_claims,
    check_migration_compatibility,
    generate_data_architecture_plan,
    verify_migrations_on_sqlite,
    verify_tenant_and_auth_boundaries,
)

router = APIRouter(prefix="/api/v1/data-architecture", tags=["data-architecture"])


class DataArchitecturePlanRequest(BaseModel):
    """Request payload for generating a data architecture and migration plan."""

    project_name: str = Field(..., min_length=1)
    requirements: list[str] = Field(default_factory=list)
    entities: list[DomainEntitySpec] | None = None
    relationships: list[RelationshipSpec] | None = None
    multi_tenant: bool = True
    vector_search: bool = False
    high_concurrency: bool = True
    embedded_only: bool = False
    isolation_mode: TenantIsolationMode | None = None
    existing_data_assumptions: list[str] = Field(default_factory=list)


class MigrationCompatibilityRequest(BaseModel):
    """Request payload for checking migration compatibility and destructive-change governance."""

    migrations: list[MigrationSpec] = Field(..., min_length=1)
    existing_schema_tables: list[str] | None = None
    run_sqlite_verification: bool = False
    previous_version_migrations: list[MigrationSpec] | None = None
    previous_version_seed_rows: dict[str, list[dict[str, Any]]] | None = None


class PersistenceAuditRequest(BaseModel):
    """Request payload for auditing persistence claims against actual storage implementation."""

    claims_persistence: bool = True
    source_files: dict[str, str] = Field(default_factory=dict)
    database_url: str | None = None


@router.post("/plan", status_code=status.HTTP_201_CREATED)
def create_data_architecture_plan(payload: DataArchitecturePlanRequest) -> dict[str, Any]:
    """Generate a full data architecture, migration, lifecycle, and tenant-boundary plan."""
    try:
        plan = generate_data_architecture_plan(
            payload.project_name,
            requirements=payload.requirements,
            entities=payload.entities,
            relationships=payload.relationships,
            multi_tenant=payload.multi_tenant,
            vector_search=payload.vector_search,
            high_concurrency=payload.high_concurrency,
            embedded_only=payload.embedded_only,
            isolation_mode=payload.isolation_mode,
            existing_data_assumptions=payload.existing_data_assumptions,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    tenant_check = verify_tenant_and_auth_boundaries(plan)
    result = plan.model_dump(mode="json")
    result["tenant_boundary_verification"] = tenant_check.model_dump(mode="json")
    return result


@router.post("/check-migrations")
def check_migrations(payload: MigrationCompatibilityRequest) -> dict[str, Any]:
    """Validate migration compatibility, destructive-change plans, and optional SQLite execution."""
    compat = check_migration_compatibility(
        payload.migrations,
        existing_schema_tables=payload.existing_schema_tables,
    )
    response: dict[str, Any] = {"compatibility": compat.model_dump(mode="json")}
    if payload.run_sqlite_verification:
        exec_report = verify_migrations_on_sqlite(
            payload.migrations,
            previous_version_migrations=payload.previous_version_migrations,
            previous_version_seed_rows=payload.previous_version_seed_rows,
        )
        response["execution"] = exec_report.model_dump(mode="json")
    return response


@router.post("/audit-persistence")
def audit_persistence(payload: PersistenceAuditRequest) -> dict[str, Any]:
    """Audit whether an application's persistence claims match its real storage implementation."""
    audit = audit_persistence_claims(
        claims_persistence=payload.claims_persistence,
        source_files=payload.source_files,
        database_url=payload.database_url,
    )
    return audit.model_dump(mode="json")
