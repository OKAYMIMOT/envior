"""Phase 4: Formal Capability Catalog API routes (contracts, maturity L0-L5, quarantine)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, Integer, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.auth import require_permission
from app.db import Base, get_db
from app.models import AuditEvent
from packages.common_models.capability_contract import (
    migrate_legacy_capability_record,
    validate_capability_contract,
)
from packages.common_models.rbac import Permission, Role
from workers.intelligence.capability_catalog import (
    VALID_LEVELS,
    VALID_MATURITY,
    compute_scorecard,
)
from workers.intelligence.compatibility import evaluate_compatibility

router = APIRouter(prefix="/api/v1/capabilities", tags=["capabilities"])
CATALOG_SCHEMA_VERSION = "2.0.0"
DbSession = Annotated[Session, Depends(get_db)]
CreateRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CapabilityRecord(Base):
    __tablename__ = "capabilities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    level: Mapped[str] = mapped_column(String(32), nullable=False, default="component", index=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_repo: Mapped[str] = mapped_column(String(512), nullable=False, default="", index=True)
    source_commit: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    license: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown", index=True)
    maturity: Mapped[str] = mapped_column(String(8), nullable=False, default="L0", index=True)
    tests_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    critical_findings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quarantined: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    quarantine_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    contract_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CapabilityCreate(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    version: str = Field(default="1.0.0", max_length=32)
    level: str = Field(default="component")
    summary: str = Field(default="")
    source_repo: str = Field(default="")
    source_commit: str = Field(default="")
    license: str = Field(default="unknown")
    maturity: str = Field(default="L0")
    tests_passed: bool = False
    critical_findings: int = Field(default=0, ge=0)
    evidence_refs: list[str] = Field(default_factory=list)
    supported_stacks: list[str] = Field(default_factory=list)
    source_files: list[dict[str, Any]] = Field(default_factory=list)
    contract: dict[str, Any] | None = None
    strict_contract: bool = False


class QuarantineRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


def _serialize_cap(cap: CapabilityRecord) -> dict[str, Any]:
    raw_contract = json.loads(cap.contract_json or "{}")
    if "completeness_status" not in raw_contract or "provenance" not in raw_contract:
        migrated = migrate_legacy_capability_record(
            {
                "name": cap.name,
                "version": cap.version,
                "level": cap.level,
                "summary": cap.summary,
                "source_repo": cap.source_repo,
                "source_commit": cap.source_commit,
                "license": cap.license,
                "maturity": cap.maturity,
                "tests_passed": cap.tests_passed,
                "contract": raw_contract,
            }
        )
        contract = migrated.model_dump(mode="json")
        # Preserve legacy convenience keys for backwards compatibility.
        contract.setdefault("evidence_refs", raw_contract.get("evidence_refs", []))
        contract.setdefault("supported_stacks", raw_contract.get("supported_stacks", []))
    else:
        contract = raw_contract

    evidence_refs = contract.get("evidence_refs") or contract.get("verification", {}).get(
        "evidence_refs", []
    )
    scorecard = compute_scorecard(
        license_name=cap.license,
        maturity=cap.maturity,
        tests_passed=cap.tests_passed,
        critical_findings=cap.critical_findings,
        quarantined=cap.quarantined,
        evidence_count=len(evidence_refs),
    )
    return {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "id": cap.id,
        "name": cap.name,
        "version": cap.version,
        "level": cap.level,
        "summary": cap.summary,
        "source": {
            "repository": cap.source_repo,
            "commit": cap.source_commit,
            "license": cap.license,
        },
        "maturity": cap.maturity,
        "completeness_status": contract.get("completeness_status", "incomplete"),
        "missing_fields": contract.get("missing_fields", []),
        "quarantined": cap.quarantined,
        "quarantine_reason": cap.quarantine_reason,
        "contract": contract,
        "scorecard": scorecard,
        "created_at": cap.created_at.isoformat() if cap.created_at else None,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def register_capability(
    payload: CapabilityCreate, db: DbSession, _role: CreateRole
) -> dict[str, Any]:
    """Register a versioned capability with provenance, maturity, and policy scorecard."""
    if payload.level not in VALID_LEVELS:
        raise HTTPException(status_code=422, detail=f"Invalid level: {payload.level}")
    if payload.maturity not in VALID_MATURITY:
        raise HTTPException(status_code=422, detail=f"Invalid maturity: {payload.maturity}")
    if payload.maturity in {"L3", "L4", "L5"} and not payload.tests_passed:
        raise HTTPException(
            status_code=422,
            detail="Maturity L3+ requires tests_passed=True evidence.",
        )

    if payload.contract is not None:
        candidate = dict(payload.contract)
        candidate.setdefault("name", payload.name)
        candidate.setdefault("version", payload.version)
        candidate.setdefault("level", payload.level)
        candidate.setdefault("purpose", payload.summary)
        report = validate_capability_contract(candidate, strict=payload.strict_contract)
    else:
        migrated = migrate_legacy_capability_record(
            {
                "name": payload.name,
                "version": payload.version,
                "level": payload.level,
                "summary": payload.summary,
                "source_repo": payload.source_repo,
                "source_commit": payload.source_commit,
                "license": payload.license,
                "maturity": payload.maturity,
                "tests_passed": payload.tests_passed,
                "evidence_refs": payload.evidence_refs,
                "supported_stacks": payload.supported_stacks,
                "source_files": payload.source_files,
            }
        )
        # If source_commit was provided in payload but rejected by regex, validate explicitly.
        if payload.source_commit.strip() and not migrated.provenance.source_commit:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid source_commit '{payload.source_commit}': must be a 7-40 char hex SHA.",
            )
        report = validate_capability_contract(migrated, strict=payload.strict_contract)

    if not report.valid or report.contract is None:
        raise HTTPException(
            status_code=422,
            detail="; ".join(report.errors) or "Capability contract validation failed.",
        )

    contract = report.contract.model_dump(mode="json")
    contract["evidence_refs"] = payload.evidence_refs or report.contract.verification.evidence_refs
    contract["supported_stacks"] = (
        payload.supported_stacks or report.contract.runtime_constraints.supported_stacks
    )
    cap = CapabilityRecord(
        name=payload.name,
        version=payload.version,
        level=payload.level,
        summary=payload.summary,
        source_repo=payload.source_repo,
        source_commit=payload.source_commit,
        license=payload.license,
        maturity=payload.maturity,
        tests_passed=payload.tests_passed,
        critical_findings=payload.critical_findings,
        contract_json=json.dumps(contract),
    )
    db.add(cap)
    db.flush()
    db.add(
        AuditEvent(
            actor="system",
            action="capability.registered",
            resource_type="capability",
            resource_id=cap.id,
        )
    )
    db.commit()
    db.refresh(cap)
    return _serialize_cap(cap)


@router.get("")
def search_capabilities(
    db: DbSession,
    q: str = Query(default=""),
    level: str | None = Query(default=None),
    maturity: str | None = Query(default=None),
    runtime: str | None = Query(default=None),
    language: str | None = Query(default=None),
    framework: str | None = Query(default=None),
    completeness: str | None = Query(default=None),
    permission: str | None = Query(default=None),
    adapter: str | None = Query(default=None),
    exclude_quarantined: bool = Query(default=True),
    limit: int = Query(default=500, ge=1, le=2000),
) -> list[dict[str, Any]]:
    """Search and filter catalog capabilities including P2-01 contract fields."""
    stmt = select(CapabilityRecord).order_by(CapabilityRecord.created_at.desc())
    if level:
        stmt = stmt.where(CapabilityRecord.level == level)
    if maturity:
        stmt = stmt.where(CapabilityRecord.maturity == maturity)
    if exclude_quarantined:
        stmt = stmt.where(CapabilityRecord.quarantined.is_(False))
    rows = list(db.scalars(stmt.limit(limit)))
    if q:
        needle = q.lower()
        rows = [r for r in rows if needle in r.name.lower() or needle in r.summary.lower()]

    serialized = [_serialize_cap(r) for r in rows]
    filtered: list[dict[str, Any]] = []
    for item in serialized:
        contract = item.get("contract", {})
        rc = contract.get("runtime_constraints", {})
        tp = contract.get("trust_profile", {})
        ad = contract.get("adaptation", {})

        if completeness and item.get("completeness_status") != completeness.lower():
            continue
        if runtime and runtime.lower() not in str(rc.get("runtime", "")).lower():
            continue
        if language and language.lower() not in {str(x).lower() for x in rc.get("languages", [])}:
            continue
        if framework and framework.lower() not in {
            str(x).lower() for x in rc.get("frameworks", [])
        }:
            continue
        if permission and permission.lower() not in {
            str(x).lower() for x in tp.get("permissions", [])
        }:
            continue
        if adapter and adapter.lower() not in {
            str(x).lower() for x in ad.get("required_adapters", [])
        }:
            continue
        filtered.append(item)
    return filtered


@router.get("/indexes")
def get_catalog_indexes(db: DbSession) -> dict[str, Any]:
    """Return canonical catalog indexes by repository, interface, dependency, license, and tech."""
    rows = list(db.scalars(select(CapabilityRecord)).all())
    by_repo: dict[str, list[str]] = {}
    by_license: dict[str, list[str]] = {}
    by_tech: dict[str, list[str]] = {}
    by_interface: dict[str, list[str]] = {}
    by_dependency: dict[str, list[str]] = {}

    for cap in rows:
        contract = json.loads(cap.contract_json or "{}")
        if cap.source_repo:
            by_repo.setdefault(cap.source_repo, []).append(cap.id)
        by_license.setdefault(cap.license, []).append(cap.id)
        for tech in contract.get("supported_stacks", []):
            by_tech.setdefault(str(tech), []).append(cap.id)
        for iface in contract.get("interfaces", []):
            by_interface.setdefault(str(iface), []).append(cap.id)
        for dep in contract.get("dependencies", []):
            by_dependency.setdefault(str(dep), []).append(cap.id)

    return {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "total_capabilities": len(rows),
        "by_repository": by_repo,
        "by_license": by_license,
        "by_technology": by_tech,
        "by_interface": by_interface,
        "by_dependency": by_dependency,
    }


@router.get("/wired")
def list_wired_capabilities(db: DbSession) -> dict[str, Any]:
    """Return active, non-quarantined capabilities wired into the control plane."""
    rows = db.scalars(
        select(CapabilityRecord).where(CapabilityRecord.quarantined.is_(False))
    ).all()
    items = [_serialize_cap(c) for c in rows]
    return {
        "status": "ok",
        "count": len(items),
        "wired": items,
    }


@router.get("/{cap_id}")
def get_capability(cap_id: str, db: DbSession) -> dict[str, Any]:
    """Inspect a capability contract and policy scorecard."""
    cap = db.get(CapabilityRecord, cap_id)
    if cap is None:
        raise HTTPException(status_code=404, detail="Capability not found.")
    return _serialize_cap(cap)


@router.post("/{cap_id}/quarantine")
def quarantine_capability(
    cap_id: str, body: QuarantineRequest, db: DbSession, _role: CreateRole
) -> dict[str, Any]:
    """Quarantine a capability so it is blocked from reuse and composition."""
    cap = db.get(CapabilityRecord, cap_id)
    if cap is None:
        raise HTTPException(status_code=404, detail="Capability not found.")
    cap.quarantined = True
    cap.quarantine_reason = body.reason
    db.add(
        AuditEvent(
            actor="system",
            action="capability.quarantined",
            resource_type="capability",
            resource_id=cap.id,
        )
    )
    db.commit()
    db.refresh(cap)
    return _serialize_cap(cap)


class CompatibilityRequest(BaseModel):
    target_stack: dict[str, str]
    capability: dict[str, Any]


class PromoteRequest(BaseModel):
    target_maturity: str
    tests_passed: bool = False
    evidence_refs: list[str] = Field(default_factory=list)


class SupersedeRequest(BaseModel):
    replacement_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="Superseded by newer version", max_length=500)


@router.post("/{cap_id}/promote")
def promote_capability(
    cap_id: str, body: PromoteRequest, db: DbSession, _role: CreateRole
) -> dict[str, Any]:
    """Promote a capability maturity level only when required evidence is supplied."""
    if body.target_maturity not in VALID_MATURITY:
        raise HTTPException(status_code=422, detail=f"Invalid maturity: {body.target_maturity}")
    cap = db.get(CapabilityRecord, cap_id)
    if cap is None:
        raise HTTPException(status_code=404, detail="Capability not found.")
    if body.target_maturity in {"L3", "L4", "L5"} and (
        not body.tests_passed or not body.evidence_refs
    ):
        raise HTTPException(
            status_code=422,
            detail="Promoting to L3+ requires tests_passed=True and at least one evidence_ref.",
        )
    contract = json.loads(cap.contract_json or "{}")
    refs = list(contract.get("evidence_refs", []))
    refs.extend(body.evidence_refs)
    contract["evidence_refs"] = list(dict.fromkeys(refs))
    cap.maturity = body.target_maturity
    cap.tests_passed = cap.tests_passed or body.tests_passed
    cap.contract_json = json.dumps(contract)
    db.add(
        AuditEvent(
            actor="system",
            action=f"capability.promoted.{body.target_maturity}",
            resource_type="capability",
            resource_id=cap.id,
        )
    )
    db.commit()
    db.refresh(cap)
    return _serialize_cap(cap)


@router.post("/{cap_id}/supersede")
def supersede_capability(
    cap_id: str, body: SupersedeRequest, db: DbSession, _role: CreateRole
) -> dict[str, Any]:
    """Mark a capability as superseded by a newer ID without erasing historical evidence."""
    cap = db.get(CapabilityRecord, cap_id)
    if cap is None:
        raise HTTPException(status_code=404, detail="Capability not found.")
    contract = json.loads(cap.contract_json or "{}")
    contract["superseded_by"] = body.replacement_id
    cap.contract_json = json.dumps(contract)
    cap.quarantined = True
    cap.quarantine_reason = f"Superseded by {body.replacement_id}: {body.reason}"
    db.add(
        AuditEvent(
            actor="system",
            action="capability.superseded",
            resource_type="capability",
            resource_id=cap.id,
        )
    )
    db.commit()
    db.refresh(cap)
    return _serialize_cap(cap)


@router.post("/{cap_id}/verify")
def verify_capability(
    cap_id: str,
    db: DbSession,
    _role: CreateRole,
    maturity: str = Query(default="L3"),
) -> dict[str, Any]:
    """Promote a capability to verified maturity (L3-L5) with tests_passed=True for reuse_unchanged."""
    if maturity not in {"L3", "L4", "L5"}:
        raise HTTPException(status_code=422, detail="Verification maturity must be L3, L4, or L5.")
    cap = db.get(CapabilityRecord, cap_id)
    if cap is None:
        raise HTTPException(status_code=404, detail="Capability not found.")
    cap.maturity = maturity
    cap.tests_passed = True
    db.add(
        AuditEvent(
            actor="system",
            action="capability.verified",
            resource_type="capability",
            resource_id=cap.id,
        )
    )
    db.commit()
    db.refresh(cap)
    return _serialize_cap(cap)


@router.post("/compatibility/evaluate")
def evaluate_capability_compatibility(body: CompatibilityRequest) -> dict[str, Any]:
    """Evaluate compatibility between a target stack and a candidate capability."""
    return evaluate_compatibility(target_stack=body.target_stack, capability=body.capability)
