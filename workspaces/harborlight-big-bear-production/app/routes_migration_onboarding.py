"""API routes for PR 1.23 — 9.5 Migration and onboarding."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.migration_onboarding import migration_onboarding_service

router = APIRouter(
    prefix="/api/v1/migration-onboarding",
    tags=["migration-onboarding"],
)


class FieldMappingEntryPayload(BaseModel):
    source_column: str
    target_field: str | None = None
    action: str = "map"
    pii_classification: str | None = None
    required: bool = False
    notes: str = ""


class CreateMappingPayload(BaseModel):
    name: str
    source_system: str = "spreadsheet"
    created_by: str = "staff"
    entries: list[FieldMappingEntryPayload] = Field(default_factory=list)


class StageBatchPayload(BaseModel):
    mapping_id: str
    source_name: str
    uploaded_by: str = "staff"
    records: list[dict[str, Any]] = Field(default_factory=list)


class SampleImportPayload(BaseModel):
    sample_size: int = 5
    actor: str = "staff"


class ApproveBatchPayload(BaseModel):
    approved_by: str
    approval_notes: str = ""


class CommitBatchPayload(BaseModel):
    committed_by: str = "staff"


class RollbackBatchPayload(BaseModel):
    rolled_back_by: str = "staff"
    reason: str


class CreateAccountPayload(BaseModel):
    display_name: str
    email: str
    role: str
    created_by: str = "admin"
    mfa_enrolled: bool = False


class CompleteTrainingPayload(BaseModel):
    modules: list[str] = Field(default_factory=list)
    verified_by: str = "admin"
    mfa_enrolled: bool | None = None


class OffboardAccountPayload(BaseModel):
    offboarded_by: str = "admin"
    reason: str


class CompleteHandoverPayload(BaseModel):
    completed_by: str
    evidence_note: str = ""


@router.get("/summary")
def get_summary() -> dict[str, Any]:
    return migration_onboarding_service.get_summary()


@router.post("/mappings", status_code=201)
def create_mapping(payload: CreateMappingPayload) -> dict[str, Any]:
    try:
        entries = [
            e.model_dump(exclude_none=True) for e in payload.entries
        ]
        spec = migration_onboarding_service.create_mapping(
            name=payload.name,
            source_system=payload.source_system,
            created_by=payload.created_by,
            entries=entries,
        )
        return spec.to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/mappings")
def list_mappings() -> list[dict[str, Any]]:
    return [m.to_dict() for m in migration_onboarding_service.mappings.values()]


@router.post("/batches", status_code=201)
def stage_batch(payload: StageBatchPayload) -> dict[str, Any]:
    try:
        batch = migration_onboarding_service.stage_batch(
            mapping_id=payload.mapping_id,
            source_name=payload.source_name,
            uploaded_by=payload.uploaded_by,
            records=payload.records,
        )
        return batch.summary()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/batches")
def list_batches() -> list[dict[str, Any]]:
    return [b.summary() for b in migration_onboarding_service.batches.values()]


@router.post("/batches/{batch_id}/sample-import")
def run_sample_import(batch_id: str, payload: SampleImportPayload) -> dict[str, Any]:
    try:
        return migration_onboarding_service.run_sample_import(
            batch_id,
            sample_size=payload.sample_size,
            actor=payload.actor,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/batches/{batch_id}/approve")
def approve_batch(batch_id: str, payload: ApproveBatchPayload) -> dict[str, Any]:
    try:
        batch = migration_onboarding_service.approve_batch(
            batch_id,
            approved_by=payload.approved_by,
            approval_notes=payload.approval_notes,
        )
        return batch.summary()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/batches/{batch_id}/commit")
def commit_batch(batch_id: str, payload: CommitBatchPayload) -> dict[str, Any]:
    try:
        batch = migration_onboarding_service.commit_batch(
            batch_id,
            committed_by=payload.committed_by,
        )
        return batch.summary()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/batches/{batch_id}/rollback")
def rollback_batch(batch_id: str, payload: RollbackBatchPayload) -> dict[str, Any]:
    try:
        batch = migration_onboarding_service.rollback_batch(
            batch_id,
            rolled_back_by=payload.rolled_back_by,
            reason=payload.reason,
        )
        return batch.summary()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/batches/{batch_id}/export")
def export_batch(batch_id: str) -> dict[str, Any]:
    try:
        return migration_onboarding_service.export_batch_bundle(batch_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/accounts", status_code=201)
def create_account(payload: CreateAccountPayload) -> dict[str, Any]:
    try:
        account = migration_onboarding_service.create_account(
            display_name=payload.display_name,
            email=payload.email,
            role=payload.role,
            created_by=payload.created_by,
            mfa_enrolled=payload.mfa_enrolled,
        )
        return account.to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/accounts")
def list_accounts() -> list[dict[str, Any]]:
    return [a.to_dict() for a in migration_onboarding_service.accounts.values()]


@router.post("/accounts/{user_id}/training")
def complete_training(user_id: str, payload: CompleteTrainingPayload) -> dict[str, Any]:
    try:
        account = migration_onboarding_service.complete_training(
            user_id,
            modules=payload.modules,
            verified_by=payload.verified_by,
            mfa_enrolled=payload.mfa_enrolled,
        )
        return account.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/accounts/{user_id}/offboard")
def offboard_account(user_id: str, payload: OffboardAccountPayload) -> dict[str, Any]:
    try:
        account = migration_onboarding_service.offboard_account(
            user_id,
            offboarded_by=payload.offboarded_by,
            reason=payload.reason,
        )
        return account.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/handover")
def list_handover() -> list[dict[str, Any]]:
    return [h.to_dict() for h in migration_onboarding_service.handover_items.values()]


@router.post("/handover/{item_id}/complete")
def complete_handover(item_id: str, payload: CompleteHandoverPayload) -> dict[str, Any]:
    try:
        item = migration_onboarding_service.complete_handover_item(
            item_id,
            completed_by=payload.completed_by,
            evidence_note=payload.evidence_note,
        )
        return item.to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/audit")
def list_audit() -> list[dict[str, Any]]:
    return list(migration_onboarding_service.audit_log)
