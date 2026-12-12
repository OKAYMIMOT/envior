"""Operational readiness, security, audit, quota, backup/restore, and telemetry routes (PR 1.16)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.discovery_core.security_ops import (
    AuditLogStore,
    BackupManager,
    QuotaManager,
    TelemetryCollector,
    run_security_self_check,
)


class BackupRequest(BaseModel):
    stores_payload: dict[str, Any] = Field(default_factory=dict)


class RestoreRequest(BaseModel):
    bundle: dict[str, Any]


def build_ops_router(
    *,
    audit_store: AuditLogStore,
    quota_manager: QuotaManager,
    backup_manager: BackupManager,
    telemetry: TelemetryCollector,
) -> APIRouter:
    """Create the `/api/v1/ops` router for PR 1.16."""
    router = APIRouter(prefix="/api/v1/ops", tags=["ops"])

    @router.get("/telemetry")
    def get_telemetry() -> dict[str, Any]:
        return telemetry.snapshot()

    @router.get("/security-report")
    def get_security_report() -> dict[str, Any]:
        return run_security_self_check()

    @router.get("/audit")
    def list_audit_events(
        tenant_id: str | None = Query(default=None),
        action: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> list[dict[str, Any]]:
        events = audit_store.query(tenant_id=tenant_id, action=action, limit=limit)
        return [
            {
                "event_id": e.event_id,
                "timestamp": e.timestamp.isoformat(),
                "actor": e.actor,
                "tenant_id": e.tenant_id,
                "action": e.action,
                "resource": e.resource,
                "status": e.status,
                "details": e.details,
            }
            for e in events
        ]

    @router.post("/audit/purge")
    def purge_expired_audit_events() -> dict[str, int]:
        purged = audit_store.purge_expired()
        return {"purged_count": purged}

    @router.get("/quotas/{tenant_id}")
    def get_tenant_quota(tenant_id: str) -> dict[str, Any]:
        q = quota_manager.get_or_create(tenant_id)
        return {
            "tenant_id": tenant_id,
            "max_requests": q.max_requests,
            "used_requests": q.used_requests,
            "max_storage_bytes": q.max_storage_bytes,
            "used_storage_bytes": q.used_storage_bytes,
            "max_records": q.max_records,
            "used_records": q.used_records,
        }

    @router.post("/backup")
    def create_backup(body: BackupRequest) -> dict[str, Any]:
        bundle = backup_manager.create_backup(body.stores_payload)
        audit_store.record(
            actor="system",
            tenant_id="default",
            action="backup.create",
            resource=bundle["backup_id"],
        )
        return bundle

    @router.post("/restore")
    def restore_backup(body: RestoreRequest) -> dict[str, Any]:
        try:
            result = backup_manager.restore_backup(body.bundle)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        audit_store.record(
            actor="system",
            tenant_id="default",
            action="backup.restore",
            resource=result["backup_id"],
        )
        return result

    return router
