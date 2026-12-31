"""Phase 6: Engineering Memory API routes (evidence-backed, contradiction-preserving)."""

from __future__ import annotations

import json
import os
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Boolean, DateTime, Float, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.auth import require_permission
from app.db import Base, get_db
from app.models import AuditEvent
from packages.common_models.engineering_memory import (
    MemoryEntryCreate,
    MemoryType,
    ReusabilityScope,
)
from packages.common_models.identity_memory import (
    IDENTITY_MEMORY_TYPE,
    build_identity_memory_record,
    load_envior_identity_context,
)
from packages.common_models.rbac import Permission, Role
from workers.intelligence.memory_lifecycle import (
    EngineeringMemoryLifecycle,
    run_memory_lifecycle_benchmark,
)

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


VALID_SCOPES = {"shared", "private_project", "private_user"}
HIGH_CONFIDENCE_THRESHOLD = 0.5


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
    memory_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="engineering_lesson"
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="agent")
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="shared")
    outcome_links_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MemoryCreate(BaseModel):
    category: str
    title: str = Field(min_length=3, max_length=200)
    summary: str = Field(min_length=3)
    evidence_refs: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    reviewed: bool = False
    memory_type: str = Field(default="engineering_lesson", min_length=1, max_length=64)
    source: str = Field(default="agent", min_length=1, max_length=64)
    scope: str = Field(default="shared")
    outcome_links: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None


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
        "memory_type": rec.memory_type,
        "source": rec.source,
        "scope": rec.scope,
        "outcome_links": json.loads(rec.outcome_links_json or "[]"),
        "expires_at": rec.expires_at.isoformat() if rec.expires_at else None,
        "revalidated_at": rec.revalidated_at.isoformat() if rec.revalidated_at else None,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
    }


def ensure_identity_memory_seeded(db: Session) -> tuple[dict[str, Any], bool]:
    """Idempotently persist ENVIOR's People, Process & Technology constitution in DB."""
    spec = build_identity_memory_record()
    stmt = (
        select(EngineeringMemoryRecord)
        .where(EngineeringMemoryRecord.memory_type == IDENTITY_MEMORY_TYPE)
        .where(EngineeringMemoryRecord.scope == "shared")
        .where(EngineeringMemoryRecord.status == "ACTIVE")
        .order_by(EngineeringMemoryRecord.created_at.desc())
    )
    existing = db.scalars(stmt).first()
    if existing is not None:
        changed = False
        if existing.summary != spec["summary"]:
            existing.summary = spec["summary"]
            changed = True
        ev_json = json.dumps(spec["evidence_refs"])
        if existing.evidence_refs_json != ev_json:
            existing.evidence_refs_json = ev_json
            changed = True
        out_json = json.dumps(spec["outcome_links"])
        if existing.outcome_links_json != out_json:
            existing.outcome_links_json = out_json
            changed = True
        if not existing.reviewed or existing.confidence < 1.0:
            existing.reviewed = True
            existing.confidence = 1.0
            changed = True
        if changed:
            existing.revalidated_at = _utcnow()
            db.add(
                AuditEvent(
                    actor="system",
                    action="memory.identity.refreshed",
                    resource_type="engineering_memory",
                    resource_id=existing.id,
                )
            )
            db.commit()
            db.refresh(existing)
        return _serialize(existing), False

    rec = EngineeringMemoryRecord(
        category=spec["category"],
        title=spec["title"],
        summary=spec["summary"],
        evidence_refs_json=json.dumps(spec["evidence_refs"]),
        confidence=spec["confidence"],
        reviewed=spec["reviewed"],
        memory_type=spec["memory_type"],
        source=spec["source"],
        scope=spec["scope"],
        outcome_links_json=json.dumps(spec["outcome_links"]),
        revalidated_at=_utcnow(),
    )
    db.add(rec)
    db.flush()
    db.add(
        AuditEvent(
            actor="system",
            action="memory.identity.seeded",
            resource_type="engineering_memory",
            resource_id=rec.id,
        )
    )
    db.commit()
    db.refresh(rec)
    return _serialize(rec), True


@router.get("/identity")
def get_identity_constitution(db: DbSession) -> dict[str, Any]:
    """Return ENVIOR's authoritative People, Process & Technology constitution and DB link."""
    ctx = load_envior_identity_context()
    stmt = (
        select(EngineeringMemoryRecord)
        .where(EngineeringMemoryRecord.memory_type == IDENTITY_MEMORY_TYPE)
        .where(EngineeringMemoryRecord.scope == "shared")
        .where(EngineeringMemoryRecord.status == "ACTIVE")
        .order_by(EngineeringMemoryRecord.created_at.desc())
    )
    existing = db.scalars(stmt).first()
    return {
        "title": ctx.title,
        "version": ctx.version,
        "sha256": ctx.sha256,
        "source_path": ctx.source_path,
        "loaded_from_file": ctx.loaded_from_file,
        "pillars": ctx.pillars,
        "prompt_digest": ctx.prompt_digest,
        "full_markdown": ctx.full_markdown,
        "evidence_refs": ctx.evidence_refs,
        "outcome_links": ctx.outcome_links,
        "persisted": existing is not None,
        "memory_record": _serialize(existing) if existing is not None else None,
    }


@router.post("/seed-identity", status_code=status.HTTP_200_OK)
def seed_identity_constitution(db: DbSession, _role: CreateRole) -> dict[str, Any]:
    """Idempotently persist or refresh ENVIOR's Identity Constitution in Engineering Memory."""
    ctx = load_envior_identity_context()
    record, created = ensure_identity_memory_seeded(db)
    return {
        "seeded": True,
        "created": created,
        "record": record,
        "identity": {
            "title": ctx.title,
            "version": ctx.version,
            "sha256": ctx.sha256,
            "source_path": ctx.source_path,
            "loaded_from_file": ctx.loaded_from_file,
            "pillars": ctx.pillars,
        },
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_memory(payload: MemoryCreate, db: DbSession, _role: CreateRole) -> dict[str, Any]:
    """Store an evidence-backed engineering memory record."""
    if payload.category not in VALID_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"Invalid category: {payload.category}")
    if payload.scope not in VALID_SCOPES:
        raise HTTPException(status_code=422, detail=f"Invalid scope: {payload.scope}")
    if payload.reviewed and not payload.evidence_refs:
        raise HTTPException(
            status_code=422, detail="Reviewed memory records require at least one evidence_ref."
        )
    if not payload.evidence_refs and payload.confidence > HIGH_CONFIDENCE_THRESHOLD:
        raise HTTPException(
            status_code=422,
            detail="Unsupported claims without evidence_refs cannot be promoted to high-confidence memory.",
        )
    rec = EngineeringMemoryRecord(
        category=payload.category,
        title=payload.title,
        summary=payload.summary,
        evidence_refs_json=json.dumps(payload.evidence_refs),
        confidence=payload.confidence,
        reviewed=payload.reviewed,
        memory_type=payload.memory_type,
        source=payload.source,
        scope=payload.scope,
        outcome_links_json=json.dumps(payload.outcome_links),
        expires_at=payload.expires_at,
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
    include_private: bool = Query(default=False),
    scope: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    """Search engineering memory records. Excludes private scopes by default."""
    stmt = select(EngineeringMemoryRecord).order_by(EngineeringMemoryRecord.created_at.desc())
    if category:
        stmt = stmt.where(EngineeringMemoryRecord.category == category)
    if status_filter:
        stmt = stmt.where(EngineeringMemoryRecord.status == status_filter)
    if scope is not None:
        stmt = stmt.where(EngineeringMemoryRecord.scope == scope)
    elif not include_private:
        stmt = stmt.where(EngineeringMemoryRecord.scope == "shared")
    rows = list(db.scalars(stmt.limit(limit)))
    if q:
        needle = q.lower()
        rows = [r for r in rows if needle in r.title.lower() or needle in r.summary.lower()]
    return [_serialize(r) for r in rows]


@router.get("/export")
def export_memory_records(
    db: DbSession,
    include_private: bool = Query(default=False),
) -> dict[str, Any]:
    """Export engineering memory entries and linked evidence (shared-only by default)."""
    stmt = select(EngineeringMemoryRecord).order_by(EngineeringMemoryRecord.created_at.desc())
    if not include_private:
        stmt = stmt.where(EngineeringMemoryRecord.scope == "shared")
    rows = list(db.scalars(stmt))
    return {
        "exported_at": _utcnow().isoformat(),
        "include_private": include_private,
        "total_entries": len(rows),
        "entries": [_serialize(r) for r in rows],
    }


@router.get("/audit")
def audit_memory_records(
    db: DbSession,
    stale_days: int = Query(default=90, ge=1, le=3650),
) -> dict[str, Any]:
    """Run P0-03 engineering memory quality audit and produce a dry-run cleanup report."""
    now = _utcnow()
    stale_cutoff = now - timedelta(days=stale_days)
    rows = list(db.scalars(select(EngineeringMemoryRecord)))

    by_title: dict[tuple[str, str], list[str]] = defaultdict(list)
    contradictions: list[dict[str, Any]] = []
    stale_entries: list[dict[str, Any]] = []
    unsupported_entries: list[dict[str, Any]] = []
    shared_count = 0
    private_count = 0

    for rec in rows:
        if rec.scope == "shared":
            shared_count += 1
        else:
            private_count += 1
        by_title[(rec.category, " ".join(rec.title.lower().split()))].append(rec.id)
        if rec.status == "CONTRADICTED":
            contradictions.append({"id": rec.id, "title": rec.title, "retained": True})

        expires = rec.expires_at
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        checked = rec.revalidated_at or rec.created_at
        if checked is not None and checked.tzinfo is None:
            checked = checked.replace(tzinfo=UTC)

        if expires is not None and expires <= now:
            stale_entries.append({"id": rec.id, "reason": "expired"})
        elif checked is not None and checked < stale_cutoff:
            stale_entries.append({"id": rec.id, "reason": f"older_than_{stale_days}_days"})

        evidence = json.loads(rec.evidence_refs_json or "[]")
        outcomes = json.loads(rec.outcome_links_json or "[]")
        reasons: list[str] = []
        if not evidence:
            reasons.append("missing_evidence_refs")
        if rec.reviewed and not outcomes:
            reasons.append("reviewed_without_outcome_links")
        if rec.confidence > HIGH_CONFIDENCE_THRESHOLD and not evidence:
            reasons.append("high_confidence_without_evidence")
        if reasons:
            unsupported_entries.append({"id": rec.id, "reasons": reasons})

    duplicates = [
        {"category": k[0], "normalized_title": k[1], "ids": ids}
        for k, ids in by_title.items()
        if len(ids) > 1
    ]

    dry_run_actions: list[dict[str, Any]] = []
    for dup in duplicates:
        dry_run_actions.append({"action": "deduplicate_candidate", "ids": dup["ids"]})
    for item in stale_entries:
        dry_run_actions.append({"action": "revalidate_or_archive_stale", **item})
    for item in unsupported_entries:
        dry_run_actions.append({"action": "demote_unsupported", **item})
    for item in contradictions:
        dry_run_actions.append({"action": "review_contradiction", "id": item["id"]})

    return {
        "audited_at": now.isoformat(),
        "total_entries": len(rows),
        "shared_entries": shared_count,
        "private_entries": private_count,
        "duplicates": duplicates,
        "contradictions": contradictions,
        "stale_entries": stale_entries,
        "unsupported_entries": unsupported_entries,
        "dry_run_cleanup": {
            "destructive": False,
            "total_recommended_actions": len(dry_run_actions),
            "actions": dry_run_actions,
        },
    }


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


# ---------------------------------------------------------------------------
# P2-07: Engineering Memory Lifecycle API Endpoints
# ---------------------------------------------------------------------------


def _get_lifecycle_store() -> EngineeringMemoryLifecycle:
    db_path = Path(os.environ.get("ENVIOR_MEMORY_LIFECYCLE_DB", "data/memory_lifecycle.db"))
    return EngineeringMemoryLifecycle(db_path)


class LifecycleCorrectRequest(BaseModel):
    summary: str | None = None
    typed_payload: dict[str, Any] | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    outcome_links: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    reusability: ReusabilityScope | None = None
    applicable_conditions: list[str] | None = None
    reason: str = Field(default="Corrected engineering memory", min_length=1)
    actor: str = "engineer"


class LifecycleFeedbackRequest(BaseModel):
    outcome_ref: str = Field(min_length=1)
    helped: bool
    rework_avoided: int = Field(default=0, ge=0)
    cost_saved_usd: float = Field(default=0.0, ge=0.0)
    notes: str = ""
    actor: str = "evaluator"


class LifecycleRevalidateRequest(BaseModel):
    evidence_refs: list[str] = Field(default_factory=list)
    outcome_links: list[str] = Field(default_factory=list)
    extend_days: int = Field(default=90, ge=1, le=3650)
    actor: str = "verifier"


@router.post("/lifecycle", status_code=status.HTTP_201_CREATED)
def write_lifecycle_memory(payload: dict[str, Any], _role: CreateRole) -> dict[str, Any]:
    """Write a typed, evidence-backed engineering memory entry."""
    store = _get_lifecycle_store()
    try:
        spec = MemoryEntryCreate.model_validate(payload)
        entry = store.write_memory(spec)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return entry.model_dump()


@router.get("/lifecycle/retrieve")
def retrieve_lifecycle_memory(
    q: str = Query(default=""),
    memory_type: MemoryType | None = Query(default=None),
    project_id: str | None = Query(default=None),
    include_private: bool = Query(default=False),
    include_expired: bool = Query(default=False),
    verified_only: bool = Query(default=False),
    limit: int = Query(default=10, ge=1, le=100),
) -> list[dict[str, Any]]:
    """Retrieve ranked memories with confidence, evidence, and score breakdown."""
    store = _get_lifecycle_store()
    hits = store.retrieve(
        q,
        memory_type=memory_type,
        project_id=project_id,
        include_private=include_private,
        include_expired=include_expired,
        verified_only=verified_only,
        limit=limit,
    )
    return [h.model_dump() for h in hits]


@router.post("/lifecycle/{memory_id}/correct")
def correct_lifecycle_memory(
    memory_id: str, payload: LifecycleCorrectRequest, _role: CreateRole
) -> dict[str, Any]:
    """Correct a memory entry by creating a new version while preserving full history."""
    store = _get_lifecycle_store()
    try:
        corrected = store.correct_memory(
            memory_id,
            summary=payload.summary,
            typed_payload=payload.typed_payload,
            evidence_refs=payload.evidence_refs,
            outcome_links=payload.outcome_links,
            confidence=payload.confidence,
            reusability=payload.reusability,
            applicable_conditions=payload.applicable_conditions,
            reason=payload.reason,
            actor=payload.actor,
        )
    except ValueError as exc:
        code = 404 if "not found" in str(exc).lower() else 422
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    return corrected.model_dump()


@router.get("/lifecycle/{memory_id}/history")
def get_lifecycle_memory_history(memory_id: str) -> list[dict[str, Any]]:
    """Return the complete version history chain for a memory entry."""
    store = _get_lifecycle_store()
    try:
        chain = store.get_history(memory_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [item.model_dump() for item in chain]


@router.post("/lifecycle/{memory_id}/feedback")
def record_lifecycle_feedback(
    memory_id: str, payload: LifecycleFeedbackRequest, _role: CreateRole
) -> dict[str, Any]:
    """Record downstream outcome feedback for a retrieved memory."""
    store = _get_lifecycle_store()
    try:
        updated = store.record_outcome_feedback(
            memory_id,
            outcome_ref=payload.outcome_ref,
            helped=payload.helped,
            rework_avoided=payload.rework_avoided,
            cost_saved_usd=payload.cost_saved_usd,
            notes=payload.notes,
            actor=payload.actor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return updated.model_dump()


@router.post("/lifecycle/{memory_id}/revalidate")
def revalidate_lifecycle_memory(
    memory_id: str, payload: LifecycleRevalidateRequest, _role: CreateRole
) -> dict[str, Any]:
    """Revalidate a memory entry and extend its expiry window."""
    store = _get_lifecycle_store()
    try:
        updated = store.revalidate_memory(
            memory_id,
            evidence_refs=payload.evidence_refs,
            outcome_links=payload.outcome_links,
            extend_days=payload.extend_days,
            actor=payload.actor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return updated.model_dump()


@router.post("/lifecycle/consolidate")
def consolidate_lifecycle_memories(_role: CreateRole) -> dict[str, Any]:
    """Consolidate duplicate active memories while retaining superseded history."""
    store = _get_lifecycle_store()
    merged = store.consolidate_duplicates()
    return {"consolidated_groups": len(merged), "results": merged}


@router.get("/lifecycle/benchmark")
def benchmark_lifecycle_memory() -> dict[str, Any]:
    """Run held-out benchmark evaluating engineering memory impact on task performance and rework."""
    bench_db = Path(
        os.environ.get("ENVIOR_MEMORY_BENCHMARK_DB", "data/memory_lifecycle_benchmark.db")
    )
    if bench_db.exists():
        bench_db.unlink()
    return run_memory_lifecycle_benchmark(bench_db)
