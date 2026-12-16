"""API routes for PR 1.21 — 9.3 Backup, restore, and disaster recovery."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.backup_dr import (
    BackupCredential,
    BackupIntegrityError,
    CredentialPolicyError,
    DatabasePayload,
    EnvironmentIsolationError,
    EnvironmentName,
    ObjectFileEntry,
    backup_dr_service,
)

router = APIRouter(prefix="/api/v1/backup-dr", tags=["backup-dr"])


class PolicyUpdateRequest(BaseModel):
    rpo_minutes: int | None = Field(default=None, ge=5, le=1440)
    rto_minutes: int | None = Field(default=None, ge=5, le=2880)
    restore_owner: str | None = None
    escalation_contacts: list[str] | None = None
    backup_schedule: str | None = None
    retention_days: int | None = Field(default=None, ge=7, le=3650)
    versioning_enabled: bool | None = None
    actor: str = "director"


class CreateBackupRequest(BaseModel):
    source_environment: EnvironmentName = "production"
    credential: BackupCredential
    kms_key_id: str = "kms://harborlight/prod-backup-key-v1"
    encrypted: bool = True
    database: DatabasePayload | None = None
    files: list[ObjectFileEntry] = Field(default_factory=list)
    simulate_failure: str | None = None
    actor: str = "backup_service"


class RestoreDrillRequest(BaseModel):
    backup_id: str
    target_environment: EnvironmentName = "isolated_restore_drill"
    credential: BackupCredential | None = None
    operator: str = "Big Bear Operations Lead"
    simulated_elapsed_seconds: float = Field(default=42.5, ge=0.0)


class RollbackRequest(BaseModel):
    from_backup_id: str
    to_backup_id: str
    target_environment: EnvironmentName = "isolated_restore_drill"
    operator: str = "Big Bear Operations Lead"


@router.get("/policy")
def get_dr_policy() -> dict[str, Any]:
    return backup_dr_service.get_policy().model_dump()


@router.put("/policy")
def update_dr_policy(payload: PolicyUpdateRequest) -> dict[str, Any]:
    updates = payload.model_dump(exclude={"actor"}, exclude_none=True)
    updated = backup_dr_service.update_policy(updates, actor=payload.actor)
    return updated.model_dump()


@router.get("/backups")
def list_backups() -> dict[str, Any]:
    items = [b.model_dump() for b in backup_dr_service.backups.values()]
    return {"count": len(items), "backups": items}


@router.post("/backups", status_code=201)
def create_backup(payload: CreateBackupRequest) -> dict[str, Any]:
    try:
        record = backup_dr_service.create_backup(
            source_environment=payload.source_environment,
            credential=payload.credential,
            kms_key_id=payload.kms_key_id,
            encrypted=payload.encrypted,
            database=payload.database,
            files=payload.files,
            simulate_failure=payload.simulate_failure,
            actor=payload.actor,
        )
        return record.model_dump()
    except CredentialPolicyError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except BackupIntegrityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/backups/{backup_id}/verify")
def verify_backup(backup_id: str, actor: str = "verifier") -> dict[str, Any]:
    try:
        record = backup_dr_service.verify_backup(backup_id, actor=actor)
        return record.model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/restore-drills")
def list_restore_drills() -> dict[str, Any]:
    return {"count": len(backup_dr_service.drills), "drills": [d.model_dump() for d in backup_dr_service.drills]}


@router.post("/restore-drills", status_code=201)
def run_restore_drill(payload: RestoreDrillRequest) -> dict[str, Any]:
    try:
        report = backup_dr_service.run_restore_drill(
            backup_id=payload.backup_id,
            target_environment=payload.target_environment,
            credential=payload.credential,
            operator=payload.operator,
            simulated_elapsed_seconds=payload.simulated_elapsed_seconds,
        )
        return report.model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (EnvironmentIsolationError, CredentialPolicyError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/rollback", status_code=201)
def run_rollback(payload: RollbackRequest) -> dict[str, Any]:
    try:
        report = backup_dr_service.run_rollback(
            from_backup_id=payload.from_backup_id,
            to_backup_id=payload.to_backup_id,
            target_environment=payload.target_environment,
            operator=payload.operator,
        )
        return report.model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except EnvironmentIsolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/monitoring")
def get_backup_monitoring() -> dict[str, Any]:
    return backup_dr_service.get_monitoring_summary()
