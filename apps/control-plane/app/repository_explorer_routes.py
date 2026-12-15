"""FastAPI Control Plane API routes for UI-15 — Repository Explorer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

from app.auth import require_permission
from app.capability_routes import CapabilityRecord
from app.intelligence_routes import RepositoryRecord, SoftwareDnaRecord
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditEvent
from packages.common_models.rbac import Permission, Role
from packages.common_models.repository_explorer import (
    LicenseComplianceStatus,
    RepositoryAnalysisState,
    RepositoryComparisonResponse,
    RepositoryExplorerDetail,
    RepositoryExplorerListResponse,
    RepositoryReingestRequest,
    RepositoryReingestResponse,
)
from packages.foundry_ui.repository_explorer import (
    L3_VERIFIED_CAPABILITIES,
    build_repository_detail,
    compare_dna_payloads,
    filter_repository_details,
    render_repository_explorer_html,
)
from workers.intelligence.dna_analyzer import ANALYZER_VERSION, analyze_repository
from workers.intelligence.repo_fetcher import staged_repo_clone

router = APIRouter(
    prefix="/api/v1/ux/repository-explorer",
    tags=["ux-repository-explorer"],
)

DbSession = Annotated[Session, Depends(get_db)]
CreateRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def _load_repo_capabilities(db: Session, repo: RepositoryRecord) -> list[CapabilityRecord]:
    """Load capabilities whose source_repo matches the repository name, URL, or ID."""
    matchers = [CapabilityRecord.source_repo == repo.name, CapabilityRecord.source_repo == repo.id]
    if repo.source_url:
        matchers.append(CapabilityRecord.source_repo == repo.source_url)
    return list(
        db.scalars(
            select(CapabilityRecord)
            .where(or_(*matchers))
            .order_by(CapabilityRecord.created_at.desc())
        )
    )


def _load_repo_detail(db: Session, repo: RepositoryRecord) -> RepositoryExplorerDetail:
    snapshots = list(
        db.scalars(
            select(SoftwareDnaRecord)
            .where(SoftwareDnaRecord.repository_id == repo.id)
            .order_by(SoftwareDnaRecord.created_at.desc())
        )
    )
    capabilities = _load_repo_capabilities(db, repo)
    return build_repository_detail(repo, snapshots, capabilities)


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by UI-15 Repository Explorer."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/repositories", response_model=RepositoryExplorerListResponse)
def list_explorer_repositories(
    db: DbSession,
    q: str = Query(default="", max_length=200),
    analysis_state: RepositoryAnalysisState | None = Query(default=None),
    source_host: str = Query(default="", max_length=120),
    language: str = Query(default="", max_length=64),
    framework: str = Query(default="", max_length=64),
    license: str = Query(default="", max_length=64),
    compliance_status: LicenseComplianceStatus | None = Query(default=None),
) -> RepositoryExplorerListResponse:
    """Search and filter repositories, explicitly distinguishing analyzed from discovered."""
    repos = list(db.scalars(select(RepositoryRecord).order_by(RepositoryRecord.created_at.desc())))
    details = [_load_repo_detail(db, repo) for repo in repos]
    return filter_repository_details(
        details,
        q=q,
        analysis_state=analysis_state,
        source_host=source_host,
        language=language,
        framework=framework,
        license_filter=license,
        compliance_status=compliance_status,
    )


@router.get("/repositories/{repo_id}", response_model=RepositoryExplorerDetail)
def get_explorer_repository(repo_id: str, db: DbSession) -> RepositoryExplorerDetail:
    """Retrieve full Repository Explorer detail, provenance history, capabilities, and findings."""
    repo = db.get(RepositoryRecord, repo_id)
    if repo is None:
        raise HTTPException(status_code=404, detail="Repository not found.")
    return _load_repo_detail(db, repo)


@router.post("/repositories/{repo_id}/re-ingest", response_model=RepositoryReingestResponse)
def reingest_repository(
    repo_id: str,
    db: DbSession,
    _role: CreateRole,
    payload: RepositoryReingestRequest | None = None,
) -> RepositoryReingestResponse:
    """Trigger real repository re-ingestion and record a new immutable Software DNA snapshot."""
    repo = db.get(RepositoryRecord, repo_id)
    if repo is None:
        raise HTTPException(status_code=404, detail="Repository not found.")

    force = payload.force if payload is not None else True
    if not force:
        cached = db.scalar(
            select(SoftwareDnaRecord)
            .where(
                SoftwareDnaRecord.repository_id == repo.id,
                SoftwareDnaRecord.commit_sha == repo.commit_sha,
                SoftwareDnaRecord.analyzer_version == ANALYZER_VERSION,
            )
            .order_by(SoftwareDnaRecord.created_at.desc())
        )
        if cached is not None:
            dna_cached = json.loads(cached.dna_json)
            return RepositoryReingestResponse(
                repository_id=repo.id,
                snapshot_id=cached.id,
                commit_sha=cached.commit_sha,
                analyzer_version=cached.analyzer_version,
                analysis_state=RepositoryAnalysisState.ANALYZED,
                cached=True,
                files_scanned=int(dna_cached.get("structure", {}).get("files_scanned", 0)),
            )

    try:
        if repo.local_path:
            local_dir = Path(repo.local_path)
            if not local_dir.exists() or not local_dir.is_dir():
                raise ValueError(f"Local repository path does not exist: {repo.local_path}")
            dna = analyze_repository(
                local_dir,
                name=repo.name,
                source_url=repo.source_url,
                commit_sha=repo.commit_sha,
            )
        elif repo.source_url:
            with staged_repo_clone(repo.source_url) as (cloned_dir, resolved_sha):
                repo.commit_sha = resolved_sha
                dna = analyze_repository(
                    cloned_dir,
                    name=repo.name,
                    source_url=repo.source_url,
                    commit_sha=resolved_sha,
                )
        else:
            raise ValueError("Repository has neither local_path nor source_url for re-ingestion.")
    except (ValueError, Exception) as exc:
        repo.status = "FAILED"
        db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    repo.license = str(dna["identity"]["license"])
    repo.status = "ANALYZED"
    snapshot = SoftwareDnaRecord(
        repository_id=repo.id,
        commit_sha=repo.commit_sha,
        analyzer_version=ANALYZER_VERSION,
        dna_json=json.dumps(dna),
    )
    db.add(snapshot)
    db.flush()
    db.add(
        AuditEvent(
            actor="system",
            action="repository.reingested",
            resource_type="repository",
            resource_id=repo.id,
        )
    )
    db.commit()
    db.refresh(snapshot)

    return RepositoryReingestResponse(
        repository_id=repo.id,
        snapshot_id=snapshot.id,
        commit_sha=snapshot.commit_sha,
        analyzer_version=snapshot.analyzer_version,
        analysis_state=RepositoryAnalysisState.ANALYZED,
        cached=False,
        files_scanned=int(dna.get("structure", {}).get("files_scanned", 0)),
    )


@router.get("/compare", response_model=RepositoryComparisonResponse)
def compare_repositories_or_snapshots(
    db: DbSession,
    left_repo_id: str | None = Query(default=None),
    right_repo_id: str | None = Query(default=None),
    left_snapshot_id: str | None = Query(default=None),
    right_snapshot_id: str | None = Query(default=None),
) -> RepositoryComparisonResponse:
    """Compare either two repositories (latest DNA) or two immutable Software DNA snapshots."""
    if left_snapshot_id and right_snapshot_id:
        left_snap = db.get(SoftwareDnaRecord, left_snapshot_id)
        right_snap = db.get(SoftwareDnaRecord, right_snapshot_id)
        if left_snap is None or right_snap is None:
            raise HTTPException(status_code=404, detail="One or both snapshots were not found.")
        left_dna = json.loads(left_snap.dna_json)
        right_dna = json.loads(right_snap.dna_json)
        return compare_dna_payloads(
            mode="snapshots",
            left_label=f"snapshot:{left_snap.id[:8]}",
            right_label=f"snapshot:{right_snap.id[:8]}",
            left_commit_sha=left_snap.commit_sha,
            right_commit_sha=right_snap.commit_sha,
            left_license=str(left_dna.get("identity", {}).get("license", "unknown")),
            right_license=str(right_dna.get("identity", {}).get("license", "unknown")),
            left_dna=left_dna,
            right_dna=right_dna,
        )

    if left_repo_id and right_repo_id:
        left_repo = db.get(RepositoryRecord, left_repo_id)
        right_repo = db.get(RepositoryRecord, right_repo_id)
        if left_repo is None or right_repo is None:
            raise HTTPException(status_code=404, detail="One or both repositories were not found.")
        left_snap = db.scalar(
            select(SoftwareDnaRecord)
            .where(SoftwareDnaRecord.repository_id == left_repo.id)
            .order_by(SoftwareDnaRecord.created_at.desc())
        )
        right_snap = db.scalar(
            select(SoftwareDnaRecord)
            .where(SoftwareDnaRecord.repository_id == right_repo.id)
            .order_by(SoftwareDnaRecord.created_at.desc())
        )
        left_dna: dict[str, Any] = json.loads(left_snap.dna_json) if left_snap else {}
        right_dna: dict[str, Any] = json.loads(right_snap.dna_json) if right_snap else {}
        return compare_dna_payloads(
            mode="repositories",
            left_label=left_repo.name,
            right_label=right_repo.name,
            left_commit_sha=left_repo.commit_sha,
            right_commit_sha=right_repo.commit_sha,
            left_license=left_repo.license,
            right_license=right_repo.license,
            left_dna=left_dna,
            right_dna=right_dna,
            left_capability_count=len(_load_repo_capabilities(db, left_repo)),
            right_capability_count=len(_load_repo_capabilities(db, right_repo)),
        )

    raise HTTPException(
        status_code=422,
        detail="Provide either (left_repo_id and right_repo_id) or (left_snapshot_id and right_snapshot_id).",
    )


@router.get("/ui", response_class=HTMLResponse)
def repository_explorer_ui(
    db: DbSession,
    q: str = Query(default="", max_length=200),
    repo_id: str | None = Query(default=None),
) -> HTMLResponse:
    """Serve the Stitch-ready server-rendered HTML UI for UI-15 Repository Explorer."""
    repos = list(db.scalars(select(RepositoryRecord).order_by(RepositoryRecord.created_at.desc())))
    details = [_load_repo_detail(db, repo) for repo in repos]
    listing = filter_repository_details(details, q=q)
    selected_detail = next((d for d in details if d.card.repository_id == repo_id), None)
    return HTMLResponse(
        content=render_repository_explorer_html(
            listing,
            selected_detail=selected_detail,
            query=q,
        )
    )
