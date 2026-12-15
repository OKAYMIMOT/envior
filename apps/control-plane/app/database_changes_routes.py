"""PR 1.14 — Database Changes Governance API Routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.database_changes_engine import (
    DialectVerification,
    get_database_changes_engine,
)

router = APIRouter(prefix="/api/v1/database-changes", tags=["database-changes"])


class MigrationRegisterRequest(BaseModel):
    version: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=160)
    up_sql: str = Field(..., min_length=1)
    down_sql: str = Field(default="")
    transactional: bool = Field(default=True)
    dialect_verification: DialectVerification = Field(
        default=DialectVerification.SQLITE_ONLY
    )


class RuntimeDDLScanRequest(BaseModel):
    file_path: str = Field(..., min_length=1, max_length=300)
    source_code: str = Field(...)


class RuntimeRoleEvalRequest(BaseModel):
    role_name: str = Field(..., min_length=1, max_length=120)
    grants: list[str] = Field(default_factory=list)
    is_superuser: bool = Field(default=False)
    bypass_rls: bool = Field(default=False)


class TableGovernanceRequest(BaseModel):
    table_name: str = Field(..., min_length=1, max_length=120)
    tenant_scoped: bool = Field(default=True)
    has_organization_id: bool = Field(default=True)
    rls_enabled: bool = Field(default=True)
    rls_forced: bool = Field(default=True)
    foreign_keys: list[str] = Field(default_factory=list)
    indexes: list[str] = Field(default_factory=list)
    unique_constraints: list[str] = Field(default_factory=list)
    check_constraints: list[str] = Field(default_factory=list)
    dialect_verification: DialectVerification = Field(
        default=DialectVerification.POSTGRES_VERIFIED
    )


@router.get("/summary")
def get_database_changes_summary() -> dict:
    return get_database_changes_engine().summary()


@router.get("/migrations")
def list_database_migrations() -> dict:
    migrations = get_database_changes_engine().list_migrations()
    return {"count": len(migrations), "migrations": migrations}


@router.post("/migrations", status_code=201)
def register_database_migration(payload: MigrationRegisterRequest) -> dict:
    try:
        record = get_database_changes_engine().register_migration(
            version=payload.version,
            name=payload.name,
            up_sql=payload.up_sql,
            down_sql=payload.down_sql,
            transactional=payload.transactional,
            dialect_verification=payload.dialect_verification,
        )
        return record.to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/migrations/{version}/verify-postgres")
def verify_migration_on_postgres(version: str) -> dict:
    try:
        record = get_database_changes_engine().mark_migration_postgres_verified(version)
        return record.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/scan-runtime-ddl")
def scan_runtime_ddl(payload: RuntimeDDLScanRequest) -> dict:
    return get_database_changes_engine().scan_runtime_ddl(
        file_path=payload.file_path,
        source_code=payload.source_code,
    )


@router.post("/evaluate-role")
def evaluate_runtime_role(payload: RuntimeRoleEvalRequest) -> dict:
    evaluation = get_database_changes_engine().evaluate_runtime_role(
        role_name=payload.role_name,
        grants=payload.grants,
        is_superuser=payload.is_superuser,
        bypass_rls=payload.bypass_rls,
    )
    return evaluation.to_dict()


@router.get("/tables")
def list_governed_tables() -> dict:
    tables = get_database_changes_engine().list_tables()
    return {"count": len(tables), "tables": tables}


@router.post("/tables", status_code=201)
def register_governed_table(payload: TableGovernanceRequest) -> dict:
    record = get_database_changes_engine().register_table(
        table_name=payload.table_name,
        tenant_scoped=payload.tenant_scoped,
        has_organization_id=payload.has_organization_id,
        rls_enabled=payload.rls_enabled,
        rls_forced=payload.rls_forced,
        foreign_keys=payload.foreign_keys,
        indexes=payload.indexes,
        unique_constraints=payload.unique_constraints,
        check_constraints=payload.check_constraints,
        dialect_verification=payload.dialect_verification,
    )
    return record.to_dict()
