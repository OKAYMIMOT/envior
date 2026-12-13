"""Phase 2: Persistent async Job lifecycle, cancellation, logs, and reproducibility metadata."""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from app.auth import require_permission
from app.db import Base, get_db
from app.models import AuditEvent
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Integer, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from packages.common_models.rbac import Permission, Role

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])
DbSession = Annotated[Session, Depends(get_db)]
DeployRole = Annotated[Role, Depends(require_permission(Permission.ENV_DEPLOY))]

VALID_JOB_STATUSES = {"QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"}


def _utcnow() -> datetime:
    return datetime.now(UTC)


class JobRecord(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED")
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    image_digest: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    logs: Mapped[str] = mapped_column(Text, nullable=False, default="")
    artifact_refs_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True, index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    checkpoint_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class JobCreate(BaseModel):
    job_type: str = Field(min_length=2, max_length=64)
    target: str = Field(default="", max_length=255)
    commit_sha: str = Field(default="", max_length=64)
    image_digest: str = Field(default="", max_length=128)
    idempotency_key: str | None = Field(default=None, max_length=128)
    max_attempts: int = Field(default=3, ge=1, le=20)


def _serialize_job(job: JobRecord) -> dict[str, Any]:
    return {
        "id": job.id,
        "job_type": job.job_type,
        "target": job.target,
        "status": job.status,
        "commit_sha": job.commit_sha,
        "image_digest": job.image_digest,
        "logs": job.logs,
        "artifact_refs": json.loads(job.artifact_refs_json or "[]"),
        "idempotency_key": job.idempotency_key,
        "attempt_count": job.attempt_count,
        "max_attempts": job.max_attempts,
        "checkpoint": json.loads(job.checkpoint_json or "{}"),
        "last_error": job.last_error,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }


def _dispatch_to_sqs(job: JobRecord) -> str | None:
    """Enqueue a job to AWS SQS when ENVIOR_JOBS_QUEUE_URL is configured."""
    queue_url = os.environ.get("ENVIOR_JOBS_QUEUE_URL", "")
    if not queue_url:
        return None
    import boto3

    client = boto3.client("sqs", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    resp = client.send_message(
        QueueUrl=queue_url,
        MessageBody=json.dumps(
            {
                "job_id": job.id,
                "job_type": job.job_type,
                "target": job.target,
                "commit_sha": job.commit_sha,
            }
        ),
    )
    return str(resp.get("MessageId", ""))


@router.post("", status_code=status.HTTP_201_CREATED)
def create_job(payload: JobCreate, db: DbSession, _role: DeployRole) -> dict[str, Any]:
    """Create and persist a new async job, dispatching to SQS when configured."""
    if payload.idempotency_key:
        existing = db.scalar(select(JobRecord).where(JobRecord.idempotency_key == payload.idempotency_key))
        if existing is not None:
            return _serialize_job(existing)

    job = JobRecord(
        job_type=payload.job_type,
        target=payload.target,
        status="QUEUED",
        commit_sha=payload.commit_sha,
        image_digest=payload.image_digest,
        idempotency_key=payload.idempotency_key,
        max_attempts=payload.max_attempts,
        logs=f"[{_utcnow().isoformat()}] Job queued: {payload.job_type} ({payload.target})\n",
    )
    db.add(job)
    db.flush()
    msg_id = _dispatch_to_sqs(job)
    if msg_id:
        job.logs += f"[{_utcnow().isoformat()}] Dispatched to SQS message_id={msg_id}\n"
    db.add(
        AuditEvent(
            actor="system",
            action=f"job.created.{payload.job_type}",
            resource_type="job",
            resource_id=job.id,
        )
    )
    db.commit()
    db.refresh(job)
    return _serialize_job(job)


@router.post("/{job_id}/resume")
def resume_job(job_id: str, db: DbSession, _role: DeployRole) -> dict[str, Any]:
    """Resume an interrupted or failed job if attempts remain."""
    job = db.get(JobRecord, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status in {"SUCCEEDED", "CANCELLED"}:
        raise HTTPException(status_code=409, detail=f"Cannot resume job in state {job.status}.")
    if job.attempt_count >= job.max_attempts:
        raise HTTPException(status_code=409, detail="Job has exhausted max_attempts.")
    job.status = "QUEUED"
    job.updated_at = _utcnow()
    job.logs += f"[{job.updated_at.isoformat()}] Job resumed.\n"
    msg_id = _dispatch_to_sqs(job)
    if msg_id:
        job.logs += f"[{_utcnow().isoformat()}] Re-dispatched to SQS message_id={msg_id}\n"
    db.add(
        AuditEvent(
            actor="system",
            action="job.resumed",
            resource_type="job",
            resource_id=job.id,
        )
    )
    db.commit()
    db.refresh(job)
    return _serialize_job(job)


@router.get("")
def list_jobs(
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status_filter: str | None = Query(default=None, alias="status"),
    job_type: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List persisted jobs with pagination and optional status/type filter."""
    stmt = select(JobRecord).order_by(JobRecord.created_at.desc())
    if status_filter:
        stmt = stmt.where(JobRecord.status == status_filter)
    if job_type:
        stmt = stmt.where(JobRecord.job_type == job_type)
    return [_serialize_job(j) for j in db.scalars(stmt.offset(offset).limit(limit))]


@router.get("/{job_id}")
def get_job(job_id: str, db: DbSession) -> dict[str, Any]:
    """Inspect a persisted job, its logs, and artifact references."""
    job = db.get(JobRecord, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return _serialize_job(job)


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str, db: DbSession, _role: DeployRole) -> dict[str, Any]:
    """Cancel a QUEUED or RUNNING job."""
    job = db.get(JobRecord, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status in {"SUCCEEDED", "FAILED", "CANCELLED"}:
        raise HTTPException(status_code=409, detail=f"Cannot cancel job in state {job.status}.")
    job.status = "CANCELLED"
    job.updated_at = _utcnow()
    job.logs += f"[{job.updated_at.isoformat()}] Job cancelled.\n"
    db.add(
        AuditEvent(
            actor="system",
            action="job.cancelled",
            resource_type="job",
            resource_id=job.id,
        )
    )
    db.commit()
    db.refresh(job)
    return _serialize_job(job)


@router.post("/{job_id}/resume")
def resume_job(job_id: str, db: DbSession, _role: DeployRole) -> dict[str, Any]:
    """Resume an interrupted or failed job if attempts remain."""
    job = db.get(JobRecord, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status in {"SUCCEEDED", "CANCELLED"}:
        raise HTTPException(status_code=409, detail=f"Cannot resume job in state {job.status}.")
    if job.attempt_count >= job.max_attempts:
        raise HTTPException(status_code=409, detail="Job has exhausted max_attempts.")
    job.status = "QUEUED"
    job.updated_at = _utcnow()
    job.logs += f"[{job.updated_at.isoformat()}] Job resumed.\n"
    msg_id = _dispatch_to_sqs(job)
    if msg_id:
        job.logs += f"[{_utcnow().isoformat()}] Re-dispatched to SQS message_id={msg_id}\n"
    db.add(
        AuditEvent(
            actor="system",
            action="job.resumed",
            resource_type="job",
            resource_id=job.id,
        )
    )
    db.commit()
    db.refresh(job)
    return _serialize_job(job)
