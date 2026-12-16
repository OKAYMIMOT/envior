"""API routes for PR 1.24 — Go-live gates & production release certification."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.go_live_gates import go_live_gate_service


router = APIRouter(prefix="/api/v1/go-live", tags=["go-live-gates"])


class GateEvidenceRequest(BaseModel):
    status: str = Field(..., description="Gate status: pending, passed, or failed")
    evidence_summary: str = Field(default="", description="Evidence supporting the gate status")
    evidence_ref: str = Field(default="", description="Link or path to evidence artifact")
    verified_by: str = Field(..., description="Reviewer or owner recording evidence")
    critical_high_findings_count: int = Field(
        default=0,
        ge=0,
        description="Count of unresolved critical/high security findings (used by security_findings_clear)",
    )


class ReleaseMetadataRequest(BaseModel):
    release_commit_sha: str
    environment: str
    rollback_plan: str
    rollback_owner: str
    incident_owner: str
    recovery_owner: str
    known_limitations: list[str] = Field(default_factory=list)
    recorded_by: str = "release-engineer"


class LeadershipApprovalRequest(BaseModel):
    approver_name: str
    approver_role: str
    signoff_note: str


class AuthorizeGoLiveRequest(BaseModel):
    actor_id: str
    actor_role: str


@router.get("/readiness")
def get_go_live_readiness() -> dict:
    return go_live_gate_service.evaluate_readiness()


@router.post("/gates/{gate_id}")
def record_gate_evidence(gate_id: str, payload: GateEvidenceRequest) -> dict:
    try:
        return go_live_gate_service.record_gate_evidence(
            gate_id=gate_id,
            status=payload.status,
            evidence_summary=payload.evidence_summary,
            evidence_ref=payload.evidence_ref,
            verified_by=payload.verified_by,
            critical_high_findings_count=payload.critical_high_findings_count,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/release-record")
def record_release_metadata(payload: ReleaseMetadataRequest) -> dict:
    try:
        return go_live_gate_service.record_release_metadata(
            release_commit_sha=payload.release_commit_sha,
            environment=payload.environment,
            rollback_plan=payload.rollback_plan,
            rollback_owner=payload.rollback_owner,
            incident_owner=payload.incident_owner,
            recovery_owner=payload.recovery_owner,
            known_limitations=payload.known_limitations,
            recorded_by=payload.recorded_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/leadership-approval")
def record_leadership_approval(payload: LeadershipApprovalRequest) -> dict:
    try:
        return go_live_gate_service.record_leadership_approval(
            approver_name=payload.approver_name,
            approver_role=payload.approver_role,
            signoff_note=payload.signoff_note,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/authorize")
def authorize_go_live(payload: AuthorizeGoLiveRequest) -> dict:
    try:
        return go_live_gate_service.authorize_go_live(
            actor_id=payload.actor_id,
            actor_role=payload.actor_role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/audit")
def get_go_live_audit() -> dict:
    return {"entries": go_live_gate_service.get_audit_log()}


@router.get("/report.md", response_class=PlainTextResponse)
def get_go_live_report_markdown() -> PlainTextResponse:
    return PlainTextResponse(
        content=go_live_gate_service.generate_report_markdown(),
        media_type="text/markdown; charset=utf-8",
    )
