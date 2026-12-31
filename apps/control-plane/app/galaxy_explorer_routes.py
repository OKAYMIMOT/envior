"""FastAPI Control Plane API routes for P6-04 Software Galaxy & DNA Explorer."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capability_routes import CapabilityRecord
from app.db import get_db
from app.intelligence_routes import RepositoryRecord, SoftwareDnaRecord
from packages.foundry_ui.software_galaxy import (
    NodeKind,
    OverlayMode,
    SoftwareGalaxyService,
)
from packages.network_orchestration.software_dna_explorer import L3_VERIFIED_CAPABILITIES

router = APIRouter(prefix="/api/v1/galaxy", tags=["software-galaxy-dna-explorer"])
DbSession = Annotated[Session, Depends(get_db)]


def _build_galaxy_from_db(
    db: Session, *, include_compatibility: bool = True
) -> SoftwareGalaxyService:
    """Hydrate SoftwareGalaxyService directly from real SQLAlchemy catalog tables."""
    repos = db.scalars(select(RepositoryRecord).order_by(RepositoryRecord.created_at.desc())).all()
    caps = db.scalars(select(CapabilityRecord).order_by(CapabilityRecord.created_at.desc())).all()
    dna_rows = db.scalars(
        select(SoftwareDnaRecord).order_by(SoftwareDnaRecord.created_at.desc())
    ).all()

    dna_by_repo_id: dict[str, dict[str, Any]] = {}
    for row in dna_rows:
        if row.repository_id not in dna_by_repo_id:
            try:
                parsed = json.loads(row.dna_json or "{}")
                if isinstance(parsed, dict):
                    dna_by_repo_id[row.repository_id] = parsed
            except json.JSONDecodeError:
                dna_by_repo_id[row.repository_id] = {}

    repo_dicts: list[dict[str, Any]] = [
        {
            "id": r.id,
            "name": r.name,
            "source_url": r.source_url,
            "local_path": r.local_path,
            "commit_sha": r.commit_sha,
            "license": r.license,
            "status": r.status,
        }
        for r in repos
    ]

    cap_dicts: list[dict[str, Any]] = []
    for c in caps:
        try:
            contract = json.loads(c.contract_json or "{}")
            if not isinstance(contract, dict):
                contract = {}
        except json.JSONDecodeError:
            contract = {}
        cap_dicts.append(
            {
                "id": c.id,
                "name": c.name,
                "version": c.version,
                "level": c.level,
                "summary": c.summary,
                "source_repo": c.source_repo,
                "source_commit": c.source_commit,
                "license": c.license,
                "maturity": c.maturity,
                "tests_passed": c.tests_passed,
                "critical_findings": c.critical_findings,
                "quarantined": c.quarantined,
                "quarantine_reason": c.quarantine_reason,
                "contract": contract,
            }
        )

    return SoftwareGalaxyService.build_from_catalog(
        repositories=repo_dicts,
        capabilities=cap_dicts,
        dna_by_repo_id=dna_by_repo_id,
        include_compatibility_edges=include_compatibility,
    )


@router.get("/capabilities/l3")
def list_reused_l3_capabilities() -> dict[str, Any]:
    """Return the canonical L3-verified ENVIOR capabilities reused by P6-04."""
    return {
        "count": len(L3_VERIFIED_CAPABILITIES),
        "capabilities": list(L3_VERIFIED_CAPABILITIES),
    }


@router.get("/graph")
def get_galaxy_graph(
    db: DbSession,
    kind: NodeKind | None = Query(default=None),
    repository_id: str | None = Query(default=None),
    language: str | None = Query(default=None),
    framework: str | None = Query(default=None),
    maturity: str | None = Query(default=None),
    license_name: str | None = Query(default=None, alias="license"),
    validated: bool | None = Query(default=None),
    query: str | None = Query(default=None),
    overlay: OverlayMode = Query(default="all"),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """Return a filtered, paginated Software Galaxy graph backed by real catalog records."""
    service = _build_galaxy_from_db(db, include_compatibility=(overlay != "dependency"))
    graph = service.get_graph(
        kind=kind,
        repository_id=repository_id,
        language=language,
        framework=framework,
        maturity=maturity,
        license_name=license_name,
        validated=validated,
        query=query,
        overlay=overlay,
        limit=limit,
        offset=offset,
    )
    return graph.model_dump(mode="json")


@router.get("/search")
def search_galaxy_nodes(
    db: DbSession,
    q: str = Query(default=""),
    kind: NodeKind | None = Query(default=None),
    language: str | None = Query(default=None),
    framework: str | None = Query(default=None),
    maturity: str | None = Query(default=None),
    license_name: str | None = Query(default=None, alias="license"),
    validated: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Search Software Galaxy catalog nodes and return available filter facets."""
    service = _build_galaxy_from_db(db, include_compatibility=False)
    matches = service.search_nodes(
        q,
        kind=kind,
        language=language,
        framework=framework,
        maturity=maturity,
        license_name=license_name,
        validated=validated,
        limit=limit,
    )
    return {
        "query": q,
        "count": len(matches),
        "nodes": [n.model_dump(mode="json") for n in matches],
        "facets": service.get_facets().model_dump(mode="json"),
    }


@router.get("/compare")
def compare_galaxy_nodes(
    db: DbSession,
    left_id: str = Query(..., min_length=1),
    right_id: str = Query(..., min_length=1),
) -> dict[str, Any]:
    """Compare two catalog nodes side-by-side across stack, dependencies, compatibility, and DNA."""
    service = _build_galaxy_from_db(db, include_compatibility=True)
    try:
        comparison = service.compare_nodes(left_id, right_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return comparison.model_dump(mode="json")


@router.get("/nodes/{node_id}/impact")
def get_node_impact(
    node_id: str,
    db: DbSession,
    max_depth: int = Query(default=4, ge=1, le=10),
) -> dict[str, Any]:
    """Compute upstream and downstream impact visualization data for a selected node."""
    service = _build_galaxy_from_db(db, include_compatibility=False)
    try:
        report = service.compute_impact(node_id, max_depth=max_depth)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return report.model_dump(mode="json")


@router.get("/nodes/{node_id}")
def inspect_galaxy_node(node_id: str, db: DbSession) -> dict[str, Any]:
    """Return source evidence, DNA profile, and provenance-backed edges for a selected node."""
    service = _build_galaxy_from_db(db, include_compatibility=True)
    try:
        inspection = service.inspect_node(node_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return inspection.model_dump(mode="json")
