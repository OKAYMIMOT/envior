"""PR 1.8 — Repository Truth Over Assumptions Control-Plane Routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from workers.intelligence.repo_truth import get_repo_truth_engine

router = APIRouter(prefix="/api/v1/repo-truth", tags=["repo-truth"])


class AuditFeatureRequest(BaseModel):
    feature_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    expected_files: list[str] = Field(default_factory=list)
    expected_tests: list[str] = Field(default_factory=list)
    simulated_markers: list[str] | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class RecordEvidenceRequest(BaseModel):
    kind: str = Field(..., min_length=1)
    target: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    exit_code: int | None = None
    commit_sha: str | None = None


class VerifyClaimRequest(BaseModel):
    claim_type: str = Field(..., min_length=1)
    target: str = Field(..., min_length=1)
    evidence_ids: list[str] | None = None


@router.get("/snapshot")
def get_repo_snapshot() -> dict[str, Any]:
    engine = get_repo_truth_engine()
    return engine.inspect_repository().to_dict()


@router.post("/audit-feature")
def audit_feature(payload: AuditFeatureRequest) -> dict[str, Any]:
    engine = get_repo_truth_engine()
    audit = engine.audit_feature(
        feature_id=payload.feature_id,
        name=payload.name,
        expected_files=payload.expected_files,
        expected_tests=payload.expected_tests,
        simulated_markers=payload.simulated_markers,
        evidence_ids=payload.evidence_ids,
    )
    return audit.to_dict()


@router.post("/evidence")
def record_evidence(payload: RecordEvidenceRequest) -> dict[str, Any]:
    engine = get_repo_truth_engine()
    ev = engine.record_evidence(
        kind=payload.kind,
        target=payload.target,
        summary=payload.summary,
        exit_code=payload.exit_code,
        commit_sha=payload.commit_sha,
    )
    return ev.to_dict()


@router.post("/verify-claim")
def verify_claim(payload: VerifyClaimRequest) -> dict[str, Any]:
    engine = get_repo_truth_engine()
    result = engine.verify_agent_claim(
        claim_type=payload.claim_type,
        target=payload.target,
        evidence_ids=payload.evidence_ids,
    )
    return result.to_dict()


@router.get("/report")
def get_truth_report() -> dict[str, Any]:
    engine = get_repo_truth_engine()
    return engine.get_truth_report()
