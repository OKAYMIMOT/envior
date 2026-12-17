"""FastAPI routes for PR QA-29 — USDA, TEFAP and Compliance Support."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Response

from app.compliance_models import (
    CivilRightsTrainingCreate,
    CivilRightsTrainingRecord,
    ComplianceNotice,
    DistributionRecord,
    DistributionRecordCreate,
    HouseholdDocumentationCreate,
    HouseholdDocumentationRecord,
    MonthlyComplianceReport,
    NoticeVerifyRequest,
    ProgramCode,
    ProgramDetermination,
    ProgramDeterminationUpdate,
    ProgramInventoryTag,
    ProgramInventoryTagCreate,
    RequirementMapping,
)
from app.compliance_service import compliance_service

router = APIRouter(prefix="/api/v1/compliance", tags=["compliance-qa29"])


@router.get("/programs", response_model=List[ProgramDetermination])
def list_programs() -> List[ProgramDetermination]:
    return compliance_service.list_programs()


@router.put("/programs/{program_code}", response_model=ProgramDetermination)
def update_program(
    program_code: ProgramCode, payload: ProgramDeterminationUpdate
) -> ProgramDetermination:
    return compliance_service.update_program_determination(program_code, payload)


@router.get("/requirements", response_model=List[RequirementMapping])
def list_requirements(
    program_code: Optional[ProgramCode] = Query(default=None),
) -> List[RequirementMapping]:
    return compliance_service.list_requirement_mappings(program_code)


@router.get("/retention")
def get_retention_policy() -> Dict[str, Any]:
    return compliance_service.get_retention_policy()


@router.post("/distributions", response_model=DistributionRecord, status_code=201)
def record_distribution(payload: DistributionRecordCreate) -> DistributionRecord:
    try:
        return compliance_service.record_distribution(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/distributions", response_model=List[DistributionRecord])
def list_distributions(
    program_code: Optional[ProgramCode] = Query(default=None),
    period: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
) -> List[DistributionRecord]:
    return compliance_service.list_distributions(program_code=program_code, period=period)


@router.post("/household-docs", response_model=HouseholdDocumentationRecord, status_code=201)
def record_household_doc(
    payload: HouseholdDocumentationCreate,
) -> HouseholdDocumentationRecord:
    try:
        return compliance_service.record_household_doc(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/household-docs", response_model=List[HouseholdDocumentationRecord])
def list_household_docs(
    program_code: Optional[ProgramCode] = Query(default=None),
) -> List[HouseholdDocumentationRecord]:
    return compliance_service.list_household_docs(program_code=program_code)


@router.get("/notices", response_model=List[ComplianceNotice])
def list_notices(
    program_code: Optional[ProgramCode] = Query(default=None),
) -> List[ComplianceNotice]:
    return compliance_service.list_notices(program_code=program_code)


@router.post("/notices/{notice_id}/verify", response_model=ComplianceNotice)
def verify_notice(notice_id: str, payload: NoticeVerifyRequest) -> ComplianceNotice:
    try:
        return compliance_service.verify_notice(
            notice_id=notice_id,
            posted_location=payload.posted_location,
            verified_by=payload.verified_by,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/training", response_model=CivilRightsTrainingRecord, status_code=201)
def record_training(payload: CivilRightsTrainingCreate) -> CivilRightsTrainingRecord:
    try:
        return compliance_service.record_civil_rights_training(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/training", response_model=List[CivilRightsTrainingRecord])
def list_training(
    active_on: Optional[date] = Query(default=None),
) -> List[CivilRightsTrainingRecord]:
    return compliance_service.list_civil_rights_training(active_on=active_on)


@router.post("/inventory-tags", response_model=ProgramInventoryTag, status_code=201)
def tag_inventory(payload: ProgramInventoryTagCreate) -> ProgramInventoryTag:
    try:
        return compliance_service.tag_program_inventory(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/inventory-tags", response_model=List[ProgramInventoryTag])
def list_inventory_tags(
    program_code: Optional[ProgramCode] = Query(default=None),
) -> List[ProgramInventoryTag]:
    return compliance_service.list_program_inventory(program_code=program_code)


@router.get("/reports/monthly", response_model=MonthlyComplianceReport)
def get_monthly_report(
    program_code: ProgramCode = Query(...),
    period: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
) -> MonthlyComplianceReport:
    return compliance_service.generate_monthly_report(program_code=program_code, period=period)


@router.get("/audit-export")
def export_audit(
    program_code: Optional[ProgramCode] = Query(default=None),
    period: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    format: str = Query(default="json", pattern=r"^(json|csv)$"),
) -> Any:
    if format == "csv":
        csv_data = compliance_service.export_audit_csv(program_code=program_code, period=period)
        return Response(
            content=csv_data,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="compliance_audit.csv"'},
        )
    return compliance_service.export_audit_json(program_code=program_code, period=period)
