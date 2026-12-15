"""FastAPI Control Plane API routes for UI-16 — Capability Explorer.

Reads live capabilities from the authoritative `capabilities` table
(`app.capability_routes.CapabilityRecord`), evaluates deterministic
compatibility & maturity evidence, supports multi-capability comparison,
attaches capabilities to project Blueprints with explicit provenance, and
serves a Stitch-ready HTML view at `/api/v1/ux/capability-explorer/ui`.
"""

from __future__ import annotations

from typing import Annotated, Any

from app.capability_routes import CapabilityRecord, _serialize_cap
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditEvent
from packages.common_models.capability_explorer import (
    AttachBlueprintCapabilityRequest,
    CapabilityCompareRequest,
    CapabilityExplorerDetail,
    CompatibilityOutcome,
    PriorProjectUsageRecord,
)
from packages.common_models.intelligence_environment import (
    IntelligenceExperienceMode,
    MaturityLevel,
)
from packages.foundry_ui.capability_explorer import (
    CapabilityExplorerPolicyError,
    CapabilityExplorerStore,
    build_capability_detail,
    compare_capabilities,
    filter_capabilities,
    render_capability_explorer_html,
)
from packages.foundry_ui.intelligence_environment import (
    L3_VERIFIED_CAPABILITIES,
    MATURITY_DEFINITIONS,
)

router = APIRouter(
    prefix="/api/v1/ux/capability-explorer",
    tags=["ux-capability-explorer"],
)

DbSession = Annotated[Session, Depends(get_db)]

_STORE = CapabilityExplorerStore()


def get_capability_explorer_store() -> CapabilityExplorerStore:
    """Return the active in-process CapabilityExplorerStore."""
    return _STORE


def reset_capability_explorer_store() -> None:
    """Reset the in-process CapabilityExplorerStore (used in tests)."""
    global _STORE
    _STORE = CapabilityExplorerStore()


def _build_target_stack(
    target_language: str | None = None,
    target_database: str | None = None,
    target_auth: str | None = None,
    target_framework: str | None = None,
) -> dict[str, str]:
    stack: dict[str, str] = {}
    if target_language:
        stack["language"] = target_language
    if target_database:
        stack["database"] = target_database
    if target_auth:
        stack["auth"] = target_auth
    if target_framework:
        stack["framework"] = target_framework
    return stack


def _load_all_details(
    db: Session,
    *,
    target_stack: dict[str, str] | None = None,
) -> list[CapabilityExplorerDetail]:
    rows = list(
        db.scalars(select(CapabilityRecord).order_by(CapabilityRecord.created_at.desc()))
    )
    store = get_capability_explorer_store()
    details: list[CapabilityExplorerDetail] = []
    for row in rows:
        serialized = _serialize_cap(row)
        serialized["tests_passed"] = row.tests_passed
        serialized["critical_findings"] = row.critical_findings
        details.append(
            build_capability_detail(
                serialized,
                target_stack=target_stack,
                prior_usage=store.get_prior_usage(row.id),
            )
        )
    return details


def _load_detail_by_id(
    db: Session,
    capability_id: str,
    *,
    target_stack: dict[str, str] | None = None,
) -> CapabilityExplorerDetail:
    row = db.get(CapabilityRecord, capability_id)
    if row is None:
        row = db.scalar(
            select(CapabilityRecord).where(CapabilityRecord.name == capability_id)
        )
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=f"Capability '{capability_id}' not found.",
        )
    serialized = _serialize_cap(row)
    serialized["tests_passed"] = row.tests_passed
    serialized["critical_findings"] = row.critical_findings
    return build_capability_detail(
        serialized,
        target_stack=target_stack,
        prior_usage=get_capability_explorer_store().get_prior_usage(row.id),
    )


@router.get("/capabilities/l3")
def list_reused_l3_capabilities() -> dict[str, dict[str, str]]:
    """Return the 8 L3-verified ENVIOR capabilities reused by UI-16 Capability Explorer."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/maturity-definitions")
def list_maturity_definitions() -> list[dict[str, Any]]:
    """Return documented L0-L5 maturity definitions and required evidence gates."""
    return [d.model_dump(mode="json") for d in MATURITY_DEFINITIONS]


@router.get("")
def explore_capabilities(
    db: DbSession,
    q: str = Query(default="", max_length=240),
    maturity: MaturityLevel | None = Query(default=None),
    license: str | None = Query(default=None, max_length=64),
    language: str | None = Query(default=None, max_length=64),
    framework: str | None = Query(default=None, max_length=64),
    level: str | None = Query(default=None, max_length=32),
    min_quality_score: float | None = Query(default=None, ge=0.0, le=100.0),
    has_evidence: bool | None = Query(default=None),
    security_clean: bool | None = Query(default=None),
    include_quarantined: bool = Query(default=False),
    compatibility_outcome: CompatibilityOutcome | None = Query(default=None),
    target_language: str | None = Query(default=None, max_length=64),
    target_database: str | None = Query(default=None, max_length=64),
    target_auth: str | None = Query(default=None, max_length=64),
    target_framework: str | None = Query(default=None, max_length=64),
    mode: IntelligenceExperienceMode = Query(default=IntelligenceExperienceMode.BUILDER),
    project_id: str | None = Query(default=None, max_length=128),
) -> dict[str, Any]:
    """Search and filter capabilities by goal, interface, stack, maturity, license, security, and evidence."""
    target_stack = _build_target_stack(
        target_language=target_language,
        target_database=target_database,
        target_auth=target_auth,
        target_framework=target_framework,
    )
    details = _load_all_details(db, target_stack=target_stack)
    result = filter_capabilities(
        details,
        query=q,
        maturity=maturity,
        license_filter=license,
        language=language,
        framework=framework,
        level=level,
        min_quality_score=min_quality_score,
        has_evidence=has_evidence,
        security_clean=security_clean,
        include_quarantined=include_quarantined,
        compatibility_outcome=compatibility_outcome,
        mode=mode,
        active_project_id=project_id,
    )
    return result.model_dump(mode="json")


@router.get("/ui", response_class=HTMLResponse)
def render_capability_explorer_ui(
    db: DbSession,
    q: str = Query(default="", max_length=240),
    maturity: MaturityLevel | None = Query(default=None),
    include_quarantined: bool = Query(default=False),
    mode: IntelligenceExperienceMode = Query(default=IntelligenceExperienceMode.BUILDER),
    project_id: str | None = Query(default=None, max_length=128),
) -> HTMLResponse:
    """Serve the dark-first UI-16 Capability Explorer HTML view for Google Stitch Canvas."""
    details = _load_all_details(db)
    result = filter_capabilities(
        details,
        query=q,
        maturity=maturity,
        include_quarantined=include_quarantined,
        mode=mode,
        active_project_id=project_id,
    )
    return HTMLResponse(content=render_capability_explorer_html(result))


@router.post("/compare")
def compare_selected_capabilities(
    payload: CapabilityCompareRequest,
    db: DbSession,
) -> dict[str, Any]:
    """Compare 2 to 6 capabilities side-by-side with compatibility and policy warnings."""
    details = [
        _load_detail_by_id(db, cap_id, target_stack=payload.target_stack)
        for cap_id in payload.capability_ids
    ]
    try:
        comparison = compare_capabilities(details, target_stack=payload.target_stack)
    except CapabilityExplorerPolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return comparison.model_dump(mode="json")


@router.post("/attach-blueprint", status_code=201)
def attach_capability_to_project_blueprint(
    payload: AttachBlueprintCapabilityRequest,
    db: DbSession,
) -> dict[str, Any]:
    """Attach a capability to a project's Blueprint with explicit provenance and audit logging."""
    detail = _load_detail_by_id(
        db,
        payload.capability_id,
        target_stack=payload.target_stack,
    )
    try:
        attached = get_capability_explorer_store().attach_to_blueprint(detail, payload)
    except CapabilityExplorerPolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.add(
        AuditEvent(
            actor=payload.actor,
            action="capability.attached_to_blueprint",
            resource_type="blueprint_node",
            resource_id=f"{payload.project_id}:{payload.architecture_node_id}:{detail.card.capability_id}",
        )
    )
    db.commit()
    return attached.model_dump(mode="json")


@router.get("/projects/{project_id}/attachments")
def list_project_blueprint_attachments(project_id: str) -> list[dict[str, Any]]:
    """List all Blueprint capability attachments recorded for a project."""
    attachments = get_capability_explorer_store().list_project_attachments(project_id)
    return [a.model_dump(mode="json") for a in attachments]


@router.post("/{capability_id}/usage", status_code=201)
def record_capability_prior_usage(
    capability_id: str,
    payload: PriorProjectUsageRecord,
    db: DbSession,
) -> dict[str, Any]:
    """Record a prior project usage and verification outcome for a capability."""
    detail = _load_detail_by_id(db, capability_id)
    record = get_capability_explorer_store().record_prior_usage(
        detail.card.capability_id, payload
    )
    return record.model_dump(mode="json")


@router.get("/{capability_id}")
def get_capability_detail(
    capability_id: str,
    db: DbSession,
    target_language: str | None = Query(default=None, max_length=64),
    target_database: str | None = Query(default=None, max_length=64),
    target_auth: str | None = Query(default=None, max_length=64),
    target_framework: str | None = Query(default=None, max_length=64),
) -> dict[str, Any]:
    """Inspect a capability's exact source files, commit, interfaces, dependencies, tests, usage, and compatibility."""
    target_stack = _build_target_stack(
        target_language=target_language,
        target_database=target_database,
        target_auth=target_auth,
        target_framework=target_framework,
    )
    detail = _load_detail_by_id(db, capability_id, target_stack=target_stack)
    return detail.model_dump(mode="json")
