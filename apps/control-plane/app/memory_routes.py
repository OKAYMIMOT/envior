"""Phase 6: Engineering Memory API routes (evidence-backed, contradiction-preserving)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, Float, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import AuditEvent
from packages.common_models.rbac import Permission, Role

router = APIRouter(prefix="/api/v1/engineering-memory", tags=["engineering-memory"])
DbSession = Annotated[Session, Depends(get_db)]
CreateRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]

VALID_CATEGORIES = {
    "repository",
    "software_dna",
    "capability",
    "architecture",
    "execution",
    "failure_repair",
    "project",
    "model_eval",
    "governance",
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


class EngineeringMemoryRecord(Base):
    __tablename__ = "engineering_memory"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_refs_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    reviewed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MemoryCreate(BaseModel):
    category: str
    title: str = Field(min_length=3, max_length=200)
    summary: str = Field(min_length=3)
    evidence_refs: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    reviewed: bool = False


def _serialize(rec: EngineeringMemoryRecord) -> dict[str, Any]:
    return {
        "id": rec.id,
        "category": rec.category,
        "title": rec.title,
        "summary": rec.summary,
        "evidence_refs": json.loads(rec.evidence_refs_json or "[]"),
        "confidence": rec.confidence,
        "status": rec.status,
        "reviewed": rec.reviewed,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_memory(payload: MemoryCreate, db: DbSession, _role: CreateRole) -> dict[str, Any]:
    """Store an evidence-backed engineering memory record."""
    if payload.category not in VALID_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"Invalid category: {payload.category}")
    if payload.reviewed and not payload.evidence_refs:
        raise HTTPException(
            status_code=422, detail="Reviewed memory records require at least one evidence_ref."
        )
    rec = EngineeringMemoryRecord(
        category=payload.category,
        title=payload.title,
        summary=payload.summary,
        evidence_refs_json=json.dumps(payload.evidence_refs),
        confidence=payload.confidence,
        reviewed=payload.reviewed,
    )
    db.add(rec)
    db.flush()
    db.add(
        AuditEvent(
            actor="system",
            action=f"memory.created.{payload.category}",
            resource_type="engineering_memory",
            resource_id=rec.id,
        )
    )
    db.commit()
    db.refresh(rec)
    return _serialize(rec)


@router.get("")
def search_memory(
    db: DbSession,
    q: str = Query(default=""),
    category: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    """Search engineering memory records."""
    stmt = select(EngineeringMemoryRecord).order_by(EngineeringMemoryRecord.created_at.desc())
    if category:
        stmt = stmt.where(EngineeringMemoryRecord.category == category)
    if status_filter:
        stmt = stmt.where(EngineeringMemoryRecord.status == status_filter)
    rows = list(db.scalars(stmt.limit(limit)))
    if q:
        needle = q.lower()
        rows = [r for r in rows if needle in r.title.lower() or needle in r.summary.lower()]
    return [_serialize(r) for r in rows]


@router.post("/{memory_id}/contradict")
def mark_contradicted(memory_id: str, db: DbSession, _role: CreateRole) -> dict[str, Any]:
    """Preserve conflicting evidence by marking a record CONTRADICTED instead of deleting it."""
    rec = db.get(EngineeringMemoryRecord, memory_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Memory record not found.")
    rec.status = "CONTRADICTED"
    db.add(
        AuditEvent(
            actor="system",
            action="memory.contradicted",
            resource_type="engineering_memory",
            resource_id=rec.id,
        )
    )
    db.commit()
    db.refresh(rec)
    return _serialize(rec)
