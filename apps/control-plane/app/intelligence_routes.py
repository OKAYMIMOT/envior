"""Phase 3: Repository registration, ingestion, and Software DNA API routes."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from app.auth import require_permission
from app.capability_routes import CapabilityRecord
from app.db import Base, SessionLocal, get_db
from app.models import AuditEvent
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from packages.common_models.rbac import Permission, Role
from workers.intelligence.dna_analyzer import ANALYZER_VERSION, analyze_repository
from workers.intelligence.extractor import extract_capabilities_from_dna
from workers.intelligence.repo_fetcher import staged_repo_clone, validate_git_url

router = APIRouter(prefix="/api/v1", tags=["software-intelligence"])
DbSession = Annotated[Session, Depends(get_db)]
CreateRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class RepositoryRecord(Base):
    __tablename__ = "repositories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    source_url: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    local_path: Mapped[str] = mapped_column(String(512), nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False, default="HEAD")
    license: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="REGISTERED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class SoftwareDnaRecord(Base):
    __tablename__ = "software_dna_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    repository_id: Mapped[str] = mapped_column(ForeignKey("repositories.id"), nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    analyzer_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dna_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RepositoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    local_path: str = Field(default="", max_length=512)
    source_url: str = Field(default="", max_length=512)
    commit_sha: str = Field(default="HEAD", max_length=64)


def _serialize_repo(repo: RepositoryRecord) -> dict[str, Any]:
    return {
        "id": repo.id,
        "name": repo.name,
        "source_url": repo.source_url,
        "local_path": repo.local_path,
        "commit_sha": repo.commit_sha,
        "license": repo.license,
        "status": repo.status,
        "created_at": repo.created_at.isoformat() if repo.created_at else None,
    }


@router.post("/repositories", status_code=status.HTTP_201_CREATED)
def register_repository(
    payload: RepositoryCreate, db: DbSession, _role: CreateRole
) -> dict[str, Any]:
    """Register a repository with a local path or safe HTTPS source_url."""
    if not payload.local_path and not payload.source_url:
        raise HTTPException(
            status_code=422, detail="Either local_path or source_url must be provided."
        )
    if payload.source_url and not payload.local_path:
        try:
            validate_git_url(payload.source_url)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    repo = RepositoryRecord(
        name=payload.name,
        source_url=payload.source_url,
        local_path=payload.local_path,
        commit_sha=payload.commit_sha,
        status="REGISTERED",
    )
    db.add(repo)
    db.flush()
    db.add(
        AuditEvent(
            actor="system",
            action="repository.registered",
            resource_type="repository",
            resource_id=repo.id,
        )
    )
    db.commit()
    db.refresh(repo)
    return _serialize_repo(repo)


@router.get("/repositories")
def list_repositories(
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    """List registered repositories."""
    stmt = select(RepositoryRecord).order_by(RepositoryRecord.created_at.desc())
    return [_serialize_repo(r) for r in db.scalars(stmt.offset(offset).limit(limit))]


@router.post("/repositories/{repo_id}/analyze")
def analyze_registered_repository(repo_id: str, db: DbSession, _role: CreateRole) -> dict[str, Any]:
    """Analyze a registered repository and persist evidence-linked Software DNA (cached by SHA)."""
    repo = db.get(RepositoryRecord, repo_id)
    if repo is None:
        raise HTTPException(status_code=404, detail="Repository not found.")

    cached = db.scalar(
        select(SoftwareDnaRecord).where(
            SoftwareDnaRecord.repository_id == repo.id,
            SoftwareDnaRecord.commit_sha == repo.commit_sha,
            SoftwareDnaRecord.analyzer_version == ANALYZER_VERSION,
        )
    )
    if cached is not None:
        return {
            "repository_id": repo.id,
            "commit_sha": cached.commit_sha,
            "analyzer_version": cached.analyzer_version,
            "cached": True,
            "dna": json.loads(cached.dna_json),
        }

    try:
        if repo.local_path:
            dna = analyze_repository(
                Path(repo.local_path),
                name=repo.name,
                source_url=repo.source_url,
                commit_sha=repo.commit_sha,
            )
        else:
            with staged_repo_clone(repo.source_url) as (cloned_dir, resolved_sha):
                repo.commit_sha = resolved_sha
                dna = analyze_repository(
                    cloned_dir,
                    name=repo.name,
                    source_url=repo.source_url,
                    commit_sha=resolved_sha,
                )
    except (ValueError, Exception) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    repo.license = str(dna["identity"]["license"])
    repo.status = "ANALYZED"
    record = SoftwareDnaRecord(
        repository_id=repo.id,
        commit_sha=repo.commit_sha,
        analyzer_version=ANALYZER_VERSION,
        dna_json=json.dumps(dna),
    )
    db.add(record)
    db.add(
        AuditEvent(
            actor="system",
            action="repository.analyzed",
            resource_type="repository",
            resource_id=repo.id,
        )
    )
    db.commit()
    return {
        "repository_id": repo.id,
        "commit_sha": record.commit_sha,
        "analyzer_version": record.analyzer_version,
        "cached": False,
        "dna": dna,
    }


@router.get("/software-dna/{repo_id}")
def get_software_dna(repo_id: str, db: DbSession) -> dict[str, Any]:
    """Retrieve the latest persisted Software DNA for a repository."""
    record = db.scalar(
        select(SoftwareDnaRecord)
        .where(SoftwareDnaRecord.repository_id == repo_id)
        .order_by(SoftwareDnaRecord.created_at.desc())
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Software DNA not found for repository.")
    return {
        "repository_id": repo_id,
        "commit_sha": record.commit_sha,
        "analyzer_version": record.analyzer_version,
        "dna": json.loads(record.dna_json),
    }


@router.post("/repositories/{repo_id}/extract-capabilities", status_code=status.HTTP_201_CREATED)
def extract_repository_capabilities(
    repo_id: str, db: DbSession, _role: CreateRole
) -> dict[str, Any]:
    """Extract candidate capabilities from persisted Software DNA into the Capability Catalog."""
    record = db.scalar(
        select(SoftwareDnaRecord)
        .where(SoftwareDnaRecord.repository_id == repo_id)
        .order_by(SoftwareDnaRecord.created_at.desc())
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Analyze repository before extracting.")

    dna = json.loads(record.dna_json)
    candidates = extract_capabilities_from_dna(dna)
    created_ids: list[str] = []
    for item in candidates:
        cap = CapabilityRecord(
            name=item["name"],
            level=item["level"],
            summary=item["summary"],
            source_repo=item["source_repo"],
            source_commit=item["source_commit"],
            license=item["license"],
            maturity=item["maturity"],
            tests_passed=False,
            contract_json=json.dumps(
                {
                    "evidence_refs": item["evidence_refs"],
                    "supported_stacks": item["supported_stacks"],
                }
            ),
        )
        db.add(cap)
        db.flush()
        created_ids.append(cap.id)
    db.commit()
    return {
        "repository_id": repo_id,
        "extracted_count": len(created_ids),
        "capability_ids": created_ids,
    }


def _run_background_analysis(repo_id: str, auto_extract: bool = True) -> None:
    """Execute repository clone, DNA analysis, and optional capability extraction in background."""
    db = SessionLocal()
    try:
        repo = db.get(RepositoryRecord, repo_id)
        if repo is None:
            return
        if repo.local_path:
            dna = analyze_repository(
                Path(repo.local_path),
                name=repo.name,
                source_url=repo.source_url,
                commit_sha=repo.commit_sha,
            )
        else:
            with staged_repo_clone(repo.source_url) as (cloned_dir, resolved_sha):
                repo.commit_sha = resolved_sha
                dna = analyze_repository(
                    cloned_dir,
                    name=repo.name,
                    source_url=repo.source_url,
                    commit_sha=resolved_sha,
                )
        repo.license = str(dna["identity"]["license"])
        repo.status = "ANALYZED"
        db.add(
            SoftwareDnaRecord(
                repository_id=repo.id,
                commit_sha=repo.commit_sha,
                analyzer_version=ANALYZER_VERSION,
                dna_json=json.dumps(dna),
            )
        )
        if auto_extract:
            for item in extract_capabilities_from_dna(dna):
                db.add(
                    CapabilityRecord(
                        name=item["name"],
                        level=item["level"],
                        summary=item["summary"],
                        source_repo=item["source_repo"],
                        source_commit=item["source_commit"],
                        license=item["license"],
                        maturity=item["maturity"],
                        tests_passed=False,
                        contract_json=json.dumps(
                            {
                                "evidence_refs": item["evidence_refs"],
                                "supported_stacks": item["supported_stacks"],
                            }
                        ),
                    )
                )
        db.commit()
    except Exception:
        repo = db.get(RepositoryRecord, repo_id)
        if repo is not None:
            repo.status = "FAILED"
            db.commit()
    finally:
        db.close()


@router.post("/repositories/{repo_id}/analyze-async", status_code=status.HTTP_202_ACCEPTED)
def analyze_repository_async(
    repo_id: str,
    background_tasks: BackgroundTasks,
    db: DbSession,
    _role: CreateRole,
    auto_extract: bool = Query(default=True),
) -> dict[str, Any]:
    """Queue repository analysis in the background so large repos never hit gateway timeouts."""
    repo = db.get(RepositoryRecord, repo_id)
    if repo is None:
        raise HTTPException(status_code=404, detail="Repository not found.")
    repo.status = "ANALYZING"
    db.commit()
    background_tasks.add_task(_run_background_analysis, repo_id, auto_extract)
    return {
        "repository_id": repo.id,
        "status": "ANALYZING",
        "auto_extract": auto_extract,
    }
