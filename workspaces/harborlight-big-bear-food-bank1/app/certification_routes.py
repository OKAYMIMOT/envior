"""FastAPI routes for PR QA-45 — Final Production Readiness Certification."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import PlainTextResponse

from app import certification_service
from app.certification_models import (
    CertificationReportSummary,
    CertificationStatus,
    EvidenceItem,
    EvidenceUpdateRequest,
    ExternalApproval,
    ExternalApprovalUpdate,
    MetadataUpdateRequest,
    OutstandingRisk,
    OutstandingRiskCreate,
    OutstandingRiskUpdate,
    ReadinessDimension,
)

router = APIRouter(prefix="/api/v1/certification", tags=["Certification (QA-45)"])


@router.get("/summary", response_model=CertificationReportSummary)
def get_summary() -> CertificationReportSummary:
    return certification_service.get_certification_summary()


@router.get("/evidence", response_model=list[EvidenceItem])
def list_evidence(
    dimension: ReadinessDimension | None = Query(default=None),
    status_filter: CertificationStatus | None = Query(default=None, alias="status"),
) -> list[EvidenceItem]:
    return certification_service.list_evidence(
        dimension=dimension, status=status_filter
    )


@router.patch("/evidence/{evidence_key}", response_model=EvidenceItem)
def update_evidence(
    evidence_key: str, payload: EvidenceUpdateRequest
) -> EvidenceItem:
    try:
        return certification_service.update_evidence(evidence_key, payload)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get("/risks", response_model=list[OutstandingRisk])
def list_risks() -> list[OutstandingRisk]:
    return certification_service.list_risks()


@router.post(
    "/risks", response_model=OutstandingRisk, status_code=status.HTTP_201_CREATED
)
def create_risk(payload: OutstandingRiskCreate) -> OutstandingRisk:
    return certification_service.create_risk(payload)


@router.patch("/risks/{risk_id}", response_model=OutstandingRisk)
def update_risk(risk_id: str, payload: OutstandingRiskUpdate) -> OutstandingRisk:
    try:
        return certification_service.update_risk(risk_id, payload)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get("/approvals", response_model=list[ExternalApproval])
def list_approvals() -> list[ExternalApproval]:
    return certification_service.list_approvals()


@router.patch("/approvals/{approval_id}", response_model=ExternalApproval)
def update_approval(
    approval_id: str, payload: ExternalApprovalUpdate
) -> ExternalApproval:
    try:
        return certification_service.update_approval(approval_id, payload)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.patch("/metadata", response_model=dict[str, str])
def update_metadata(payload: MetadataUpdateRequest) -> dict[str, str]:
    return certification_service.update_metadata(payload)


@router.get("/report/markdown", response_class=PlainTextResponse)
def get_markdown_report() -> PlainTextResponse:
    return PlainTextResponse(
        content=certification_service.render_markdown_report(),
        media_type="text/markdown; charset=utf-8",
    )
