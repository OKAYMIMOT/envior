"""FastAPI routes for PR QA-38 — Production Security and Privacy Governance."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query

from app.security_models import (
    DataDeletionRequest,
    DataDeletionRequestCreate,
    DataRetentionPolicyRecord,
    FindingSeverity,
    FindingStatus,
    IndependentReviewCreate,
    IndependentReviewSignoff,
    SecurityAuditEntry,
    SecurityControlDomain,
    SecurityFinding,
    SecurityFindingCreate,
    SecurityFindingResolve,
    SecurityGovernanceSummary,
    SecurityScanCreate,
    SecurityScanRecord,
    SensitiveDataRedactionRequest,
    SensitiveDataRedactionResult,
)
from app.security_service import (
    SecurityNotFoundError,
    SecurityPermissionError,
    security_service,
)

router = APIRouter(prefix="/api/v1/security", tags=["security-governance"])


def _actor_and_role(
    x_actor: str | None,
    x_role: str | None,
) -> tuple[str, str]:
    actor = (x_actor or "security-operator").strip() or "security-operator"
    role = (x_role or "readonly").strip().lower()
    return actor, role


@router.get("/readiness", response_model=SecurityGovernanceSummary)
def get_release_readiness(
    x_role: str | None = Header(default="readonly"),
) -> SecurityGovernanceSummary:
    _, role = _actor_and_role(None, x_role)
    try:
        return security_service.evaluate_release_readiness(role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/findings", response_model=list[SecurityFinding])
def list_findings(
    severity: FindingSeverity | None = Query(default=None),
    status: FindingStatus | None = Query(default=None),
    domain: SecurityControlDomain | None = Query(default=None),
    x_role: str | None = Header(default="readonly"),
) -> list[SecurityFinding]:
    _, role = _actor_and_role(None, x_role)
    try:
        return security_service.list_findings(
            role=role, severity=severity, status=status, domain=domain
        )
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/findings", response_model=SecurityFinding, status_code=201)
def create_finding(
    payload: SecurityFindingCreate,
    x_actor: str | None = Header(default="security-operator"),
    x_role: str | None = Header(default="staff"),
) -> SecurityFinding:
    actor, role = _actor_and_role(x_actor, x_role)
    try:
        return security_service.create_finding(payload=payload, actor=actor, role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/findings/{finding_id}/resolve", response_model=SecurityFinding)
def resolve_finding(
    finding_id: str,
    payload: SecurityFindingResolve,
    x_actor: str | None = Header(default="security-officer"),
    x_role: str | None = Header(default="admin"),
) -> SecurityFinding:
    actor, role = _actor_and_role(x_actor, x_role)
    try:
        return security_service.resolve_finding(
            finding_id=finding_id, payload=payload, actor=actor, role=role
        )
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except SecurityNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/retention-policies", response_model=list[DataRetentionPolicyRecord])
def list_retention_policies(
    x_role: str | None = Header(default="readonly"),
) -> list[DataRetentionPolicyRecord]:
    _, role = _actor_and_role(None, x_role)
    try:
        return security_service.list_retention_policies(role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/deletion-requests", response_model=list[DataDeletionRequest])
def list_deletion_requests(
    x_role: str | None = Header(default="readonly"),
) -> list[DataDeletionRequest]:
    _, role = _actor_and_role(None, x_role)
    try:
        return security_service.list_deletion_requests(role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/deletion-requests", response_model=DataDeletionRequest, status_code=201)
def create_deletion_request(
    payload: DataDeletionRequestCreate,
    x_actor: str | None = Header(default="case-manager"),
    x_role: str | None = Header(default="staff"),
) -> DataDeletionRequest:
    actor, role = _actor_and_role(x_actor, x_role)
    try:
        return security_service.create_deletion_request(payload=payload, actor=actor, role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/deletion-requests/{request_id}/approve", response_model=DataDeletionRequest)
def approve_deletion_request(
    request_id: str,
    x_actor: str | None = Header(default="security-officer"),
    x_role: str | None = Header(default="admin"),
) -> DataDeletionRequest:
    actor, role = _actor_and_role(x_actor, x_role)
    try:
        return security_service.approve_deletion_request(
            request_id=request_id, actor=actor, role=role
        )
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except SecurityNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/redact", response_model=SensitiveDataRedactionResult)
def redact_sensitive_data(
    payload: SensitiveDataRedactionRequest,
    x_actor: str | None = Header(default="staff-operator"),
    x_role: str | None = Header(default="staff"),
) -> SensitiveDataRedactionResult:
    actor, role = _actor_and_role(x_actor, x_role)
    try:
        return security_service.redact_sensitive_data(text=payload.text, actor=actor, role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/scans", response_model=list[SecurityScanRecord])
def list_scans(
    x_role: str | None = Header(default="readonly"),
) -> list[SecurityScanRecord]:
    _, role = _actor_and_role(None, x_role)
    try:
        return security_service.list_scans(role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/scans", response_model=SecurityScanRecord, status_code=201)
def record_scan(
    payload: SecurityScanCreate,
    x_actor: str | None = Header(default="security-officer"),
    x_role: str | None = Header(default="admin"),
) -> SecurityScanRecord:
    actor, role = _actor_and_role(x_actor, x_role)
    try:
        return security_service.record_scan(payload=payload, actor=actor, role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/reviews", response_model=list[IndependentReviewSignoff])
def list_reviews(
    x_role: str | None = Header(default="readonly"),
) -> list[IndependentReviewSignoff]:
    _, role = _actor_and_role(None, x_role)
    try:
        return security_service.list_independent_reviews(role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/reviews", response_model=IndependentReviewSignoff, status_code=201)
def record_review(
    payload: IndependentReviewCreate,
    x_actor: str | None = Header(default="security-officer"),
    x_role: str | None = Header(default="admin"),
) -> IndependentReviewSignoff:
    actor, role = _actor_and_role(x_actor, x_role)
    try:
        return security_service.record_independent_review(payload=payload, actor=actor, role=role)
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/audit")
def get_security_audit(
    x_role: str | None = Header(default="readonly"),
) -> dict[str, object]:
    _, role = _actor_and_role(None, x_role)
    try:
        entries, chain_valid = security_service.list_audit_log(role=role)
        return {
            "chain_valid": chain_valid,
            "count": len(entries),
            "entries": [e.model_dump(mode="json") for e in entries],
        }
    except SecurityPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
