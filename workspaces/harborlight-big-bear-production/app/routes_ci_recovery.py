"""API routes for PR 1.28 — PR 01: CI recovery and security gate."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.ci_recovery_gate import (
    DispositionType,
    StageStatus,
    ci_recovery_gate_service,
    verify_gemini_transport_config,
)
from app.security_transport import DEFAULT_TIMEOUT_SECONDS, UnsafeTransportError

router = APIRouter(prefix="/api/v1/ci-recovery", tags=["ci-recovery"])


class StageUpdateRequest(BaseModel):
    status: StageStatus
    commit_sha: str | None = Field(default=None, max_length=64)
    workflow_url: str | None = Field(default=None, max_length=512)
    duration_seconds: float | None = Field(default=None, ge=0.0)
    detail: str = Field(default="", max_length=1000)


class FindingCreateRequest(BaseModel):
    finding_id: str = Field(..., min_length=1, max_length=64)
    rule_id: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=200)
    root_cause: str = Field(..., min_length=1, max_length=500)
    disposition: DispositionType
    justification: str = Field(..., min_length=1, max_length=500)
    evidence_ref: str = Field(..., min_length=1, max_length=500)


class GeminiTransportVerifyRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=128)
    timeout_seconds: float = Field(default=DEFAULT_TIMEOUT_SECONDS)
    api_key_in_header: bool = True
    ai_enabled: bool = True
    sample_payload: dict[str, Any] | None = None


@router.get("/status")
def get_ci_recovery_status() -> dict[str, Any]:
    return ci_recovery_gate_service.get_status()


@router.get("/scan")
def run_ci_static_scan() -> dict[str, Any]:
    findings = ci_recovery_gate_service.run_static_scan()
    return {
        "clean": len(findings) == 0,
        "finding_count": len(findings),
        "bandit_b310_clean": not any(f.rule_id == "B310" for f in findings),
        "findings": [
            {
                "rule_id": f.rule_id,
                "severity": f.severity,
                "file_path": f.file_path,
                "line": f.line,
                "message": f.message,
            }
            for f in findings
        ],
    }


@router.post("/stages/{stage_id}")
def update_ci_stage(stage_id: str, payload: StageUpdateRequest) -> dict[str, Any]:
    try:
        stage = ci_recovery_gate_service.record_stage(
            stage_id=stage_id,
            status=payload.status,
            commit_sha=payload.commit_sha,
            workflow_url=payload.workflow_url,
            duration_seconds=payload.duration_seconds,
            detail=payload.detail,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "stage_id": stage.stage_id,
        "name": stage.name,
        "status": stage.status,
        "commit_sha": stage.commit_sha,
        "workflow_url": stage.workflow_url,
        "duration_seconds": stage.duration_seconds,
        "detail": stage.detail,
        "updated_at": stage.updated_at,
    }


@router.post("/findings")
def record_ci_finding(payload: FindingCreateRequest) -> dict[str, Any]:
    try:
        record = ci_recovery_gate_service.record_finding(
            finding_id=payload.finding_id,
            rule_id=payload.rule_id,
            title=payload.title,
            root_cause=payload.root_cause,
            disposition=payload.disposition,
            justification=payload.justification,
            evidence_ref=payload.evidence_ref,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "finding_id": record.finding_id,
        "rule_id": record.rule_id,
        "title": record.title,
        "root_cause": record.root_cause,
        "disposition": record.disposition,
        "justification": record.justification,
        "evidence_ref": record.evidence_ref,
        "recorded_at": record.recorded_at,
    }


@router.post("/gemini-transport/verify")
def verify_gemini_transport(payload: GeminiTransportVerifyRequest) -> dict[str, Any]:
    try:
        return verify_gemini_transport_config(
            model=payload.model,
            timeout_seconds=payload.timeout_seconds,
            api_key_in_header=payload.api_key_in_header,
            sample_payload=payload.sample_payload,
            ai_enabled=payload.ai_enabled,
        )
    except UnsafeTransportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
