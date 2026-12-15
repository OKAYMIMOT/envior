"""FastAPI Control Plane API routes for UI-17 — Engineering Memory."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated

from app.auth import require_permission
from app.memory_routes import EngineeringMemoryRecord
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditEvent
from packages.common_models.engineering_memory import OutcomeFeedback
from packages.common_models.engineering_memory_ui import (
    EngineeringMemoryDetail,
    EngineeringMemoryListResponse,
    MemoryContradictionRecord,
    RecordContradictionRequest,
    RecordOutcomeImpactRequest,
    RevalidateMemoryRequest,
)
from packages.common_models.intelligence_environment import (
    IntelligenceExperienceMode,
    MemoryValidationState,
)
from packages.common_models.rbac import Permission, Role
from packages.foundry_ui.engineering_memory_ui import (
    DEFAULT_STALE_DAYS,
    L3_VERIFIED_CAPABILITIES,
    filter_memory_entries,
    project_db_record_to_detail,
    render_engineering_memory_html,
)

router = APIRouter(
    prefix="/api/v1/ux/engineering-memory",
    tags=["ux-engineering-memory"],
)

DbSession = Annotated[Session, Depends(get_db)]
CreateRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]

# Lightweight overlay indexes for counterexamples, applied projects, and outcome feedback
# tied to persisted EngineeringMemoryRecord IDs (resettable in tests).
_CONTRADICTIONS: dict[str, list[MemoryContradictionRecord]] = defaultdict(list)
_APPLIED_PROJECTS: dict[str, list[str]] = defaultdict(list)
_OUTCOME_FEEDBACK: dict[str, list[OutcomeFeedback]] = defaultdict(list)


def reset_engineering_memory_ui_overlays() -> None:
    """Clear in-process contradiction/outcome overlays (used in tests)."""
    _CONTRADICTIONS.clear()
    _APPLIED_PROJECTS.clear()
    _OUTCOME_FEEDBACK.clear()


def _project_record(
    rec: EngineeringMemoryRecord,
    *,
    stale_days: int = DEFAULT_STALE_DAYS,
) -> EngineeringMemoryDetail:
    return project_db_record_to_detail(
        rec,
        contradictions=_CONTRADICTIONS.get(rec.id, []),
        applied_projects=_APPLIED_PROJECTS.get(rec.id, []),
        outcome_feedback=_OUTCOME_FEEDBACK.get(rec.id, []),
        stale_days=stale_days,
    )


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-17 Engineering Memory."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/entries", response_model=EngineeringMemoryListResponse)
def list_engineering_memory_entries(
    db: DbSession,
    q: str = Query(default="", max_length=240),
    validation_state: MemoryValidationState | None = Query(default=None),
    category: str = Query(default="", max_length=64),
    memory_type: str = Query(default="", max_length=64),
    project_id: str | None = Query(default=None, max_length=128),
    only_conflicted_or_stale: bool = Query(default=False),
    changed_outcome_only: bool = Query(default=False),
    include_private: bool = Query(default=False),
    stale_days: int = Query(default=DEFAULT_STALE_DAYS, ge=1, le=3650),
    mode: IntelligenceExperienceMode = Query(default=IntelligenceExperienceMode.BUILDER),
) -> EngineeringMemoryListResponse:
    """Search and filter Engineering Memory with visible uncertainty, conflicts, and staleness."""
    rows = list(
        db.scalars(
            select(EngineeringMemoryRecord).order_by(EngineeringMemoryRecord.created_at.desc())
        )
    )
    details = [_project_record(rec, stale_days=stale_days) for rec in rows]
    return filter_memory_entries(
        details,
        q=q,
        validation_state=validation_state,
        category=category,
        memory_type=memory_type,
        project_id=project_id,
        only_conflicted_or_stale=only_conflicted_or_stale,
        changed_outcome_only=changed_outcome_only,
        include_private=include_private,
        mode=mode,
    )


@router.get("/entries/{memory_id}", response_model=EngineeringMemoryDetail)
def get_engineering_memory_detail(
    memory_id: str,
    db: DbSession,
    stale_days: int = Query(default=DEFAULT_STALE_DAYS, ge=1, le=3650),
) -> EngineeringMemoryDetail:
    """Inspect a single Engineering Memory entry with evidence, contradictions, and limitations."""
    rec = db.get(EngineeringMemoryRecord, memory_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Engineering memory entry not found.")
    return _project_record(rec, stale_days=stale_days)


@router.post("/entries/{memory_id}/contradictions", response_model=EngineeringMemoryDetail)
def record_memory_contradiction(
    memory_id: str,
    payload: RecordContradictionRequest,
    db: DbSession,
    _role: CreateRole,
) -> EngineeringMemoryDetail:
    """Preserve conflicting evidence by recording a counterexample and marking CONTRADICTED."""
    rec = db.get(EngineeringMemoryRecord, memory_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Engineering memory entry not found.")

    contradiction = MemoryContradictionRecord(
        contradiction_id=f"contra-{uuid.uuid4().hex[:10]}",
        counterexample=payload.counterexample.strip(),
        source_project_id=payload.source_project_id.strip(),
        source_run_id=payload.source_run_id.strip(),
        evidence_ref=payload.evidence_ref.strip(),
        actor=payload.actor.strip() or "engineer",
    )
    _CONTRADICTIONS[rec.id].append(contradiction)
    rec.status = "CONTRADICTED"
    db.add(
        AuditEvent(
            actor=contradiction.actor,
            action="memory_ui.contradiction_recorded",
            resource_type="engineering_memory",
            resource_id=rec.id,
        )
    )
    db.commit()
    db.refresh(rec)
    return _project_record(rec)


@router.post("/entries/{memory_id}/outcome-impact", response_model=EngineeringMemoryDetail)
def record_memory_outcome_impact(
    memory_id: str,
    payload: RecordOutcomeImpactRequest,
    db: DbSession,
    _role: CreateRole,
) -> EngineeringMemoryDetail:
    """Record project application and whether the memory changed a future decision or outcome."""
    rec = db.get(EngineeringMemoryRecord, memory_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Engineering memory entry not found.")

    feedback = OutcomeFeedback(
        outcome_ref=payload.outcome_ref.strip(),
        helped=payload.changed_decision,
        rework_avoided=payload.rework_avoided,
        cost_saved_usd=payload.cost_saved_usd,
        notes=payload.notes.strip(),
    )
    _OUTCOME_FEEDBACK[rec.id].append(feedback)
    if payload.project_id.strip() not in _APPLIED_PROJECTS[rec.id]:
        _APPLIED_PROJECTS[rec.id].append(payload.project_id.strip())

    existing_outcomes = json.loads(rec.outcome_links_json or "[]")
    if feedback.outcome_ref not in existing_outcomes:
        existing_outcomes.append(feedback.outcome_ref)
        rec.outcome_links_json = json.dumps(existing_outcomes)

    db.add(
        AuditEvent(
            actor=payload.actor.strip() or "engineer",
            action="memory_ui.outcome_impact_recorded",
            resource_type="engineering_memory",
            resource_id=rec.id,
        )
    )
    db.commit()
    db.refresh(rec)
    return _project_record(rec)


@router.post("/entries/{memory_id}/revalidate", response_model=EngineeringMemoryDetail)
def revalidate_memory_entry(
    memory_id: str,
    payload: RevalidateMemoryRequest,
    db: DbSession,
    _role: CreateRole,
) -> EngineeringMemoryDetail:
    """Revalidate a stale or proposed memory with fresh evidence and extend its expiry window."""
    rec = db.get(EngineeringMemoryRecord, memory_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Engineering memory entry not found.")

    now = datetime.now(UTC)
    existing_ev = json.loads(rec.evidence_refs_json or "[]")
    for ref in payload.evidence_refs:
        cleaned = ref.strip()
        if cleaned and cleaned not in existing_ev:
            existing_ev.append(cleaned)
    rec.evidence_refs_json = json.dumps(existing_ev)

    existing_outcomes = json.loads(rec.outcome_links_json or "[]")
    for ref in payload.outcome_links:
        cleaned = ref.strip()
        if cleaned and cleaned not in existing_outcomes:
            existing_outcomes.append(cleaned)
    rec.outcome_links_json = json.dumps(existing_outcomes)

    rec.revalidated_at = now
    rec.expires_at = now + timedelta(days=payload.extend_days)
    if rec.status != "CONTRADICTED" and existing_ev:
        rec.reviewed = True

    db.add(
        AuditEvent(
            actor=payload.actor.strip() or "verifier",
            action="memory_ui.revalidated",
            resource_type="engineering_memory",
            resource_id=rec.id,
        )
    )
    db.commit()
    db.refresh(rec)
    return _project_record(rec)


@router.get("/ui", response_class=HTMLResponse)
def render_engineering_memory_ui(
    db: DbSession,
    q: str = Query(default="", max_length=240),
    selected_id: str | None = Query(default=None, max_length=128),
    only_conflicted_or_stale: bool = Query(default=False),
    mode: IntelligenceExperienceMode = Query(default=IntelligenceExperienceMode.BUILDER),
) -> HTMLResponse:
    """Serve the dark-first UI-17 Engineering Memory HTML view for Google Stitch Canvas."""
    rows = list(
        db.scalars(
            select(EngineeringMemoryRecord).order_by(EngineeringMemoryRecord.created_at.desc())
        )
    )
    details = [_project_record(rec) for rec in rows]
    listing = filter_memory_entries(
        details,
        q=q,
        only_conflicted_or_stale=only_conflicted_or_stale,
        mode=mode,
    )
    selected: EngineeringMemoryDetail | None = None
    if selected_id:
        selected = next((d for d in details if d.memory_id == selected_id), None)
    elif details:
        selected = details[0]
    return HTMLResponse(content=render_engineering_memory_html(listing, selected=selected))
