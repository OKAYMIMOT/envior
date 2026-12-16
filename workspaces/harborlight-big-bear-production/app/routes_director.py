"""FastAPI API routes for Director Dashboard and Reconciled Reports (PR 1.14 / Roadmap 7.2)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Response

from app.director_reports import (
    DEFAULT_TIMEZONE,
    CommExceptionFact,
    DirectorAuditEntry,
    DirectorDashboardReport,
    DirectorReportError,
    DirectorRole,
    DistributionFact,
    DonationFact,
    InventorySnapshotFact,
    MetricDefinition,
    ReconciliationReport,
    ReferralFact,
    RequestFact,
    VisitFact,
    VolunteerShiftFact,
    WriteOffFact,
    director_report_service,
)

router = APIRouter(prefix="/api/v1/director", tags=["director-reports"])


def _default_dates(start_date: Optional[date], end_date: Optional[date]) -> tuple[date, date]:
    today = date.today()
    e = end_date or today
    s = start_date or (e - timedelta(days=30))
    return s, e


@router.get("/metrics-catalog", response_model=List[MetricDefinition])
def get_metrics_catalog() -> List[MetricDefinition]:
    """Return full metric semantics, formulas, timezones, and source systems."""
    return director_report_service.list_metric_catalog()


@router.get("/dashboard", response_model=DirectorDashboardReport)
def get_director_dashboard(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    timezone: str = Query(default=DEFAULT_TIMEZONE),
) -> DirectorDashboardReport:
    """Return the reconciled director dashboard report for the specified date window and timezone."""
    s, e = _default_dates(start_date, end_date)
    try:
        return director_report_service.generate_dashboard(start_date=s, end_date=e, tz_name=timezone)
    except DirectorReportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/reconciliation", response_model=ReconciliationReport)
def get_reconciliation(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    timezone: str = Query(default=DEFAULT_TIMEZONE),
) -> ReconciliationReport:
    """Reconcile director dashboard aggregates against underlying source records."""
    s, e = _default_dates(start_date, end_date)
    try:
        report = director_report_service.generate_dashboard(start_date=s, end_date=e, tz_name=timezone)
        return report.reconciliation
    except DirectorReportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/export")
def export_director_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    timezone: str = Query(default=DEFAULT_TIMEZONE),
    export_format: str = Query(default="json", alias="format"),
    actor_id: str = Query(default="anonymous"),
    actor_role: DirectorRole = Query(default=DirectorRole.VIEWER),
) -> Response:
    """Role-restricted (director/admin), privacy-minimized JSON or CSV report export."""
    s, e = _default_dates(start_date, end_date)
    try:
        content_type, body = director_report_service.export_report(
            start_date=s,
            end_date=e,
            actor_id=actor_id,
            actor_role=actor_role,
            export_format=export_format,
            tz_name=timezone,
        )
    except DirectorReportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    ext = "csv" if export_format == "csv" else "json"
    headers = {
        "Content-Disposition": f'attachment; filename="harborlight-director-report-{s.isoformat()}-to-{e.isoformat()}.{ext}"'
    }
    return Response(content=body, media_type=content_type, headers=headers)


@router.get("/audit", response_model=List[DirectorAuditEntry])
def list_director_audit() -> List[DirectorAuditEntry]:
    """Return immutable audit log of director report export attempts."""
    return director_report_service.list_audit()


# --- Source-record ingestion endpoints (for operational integration & reproducible tests) ---
@router.post("/records/requests", response_model=RequestFact, status_code=201)
def record_request_fact(fact: RequestFact) -> RequestFact:
    return director_report_service.add_request(fact)


@router.post("/records/visits", response_model=VisitFact, status_code=201)
def record_visit_fact(fact: VisitFact) -> VisitFact:
    return director_report_service.add_visit(fact)


@router.post("/records/distributions", response_model=DistributionFact, status_code=201)
def record_distribution_fact(fact: DistributionFact) -> DistributionFact:
    return director_report_service.add_distribution(fact)


@router.post("/records/inventory", response_model=InventorySnapshotFact, status_code=201)
def record_inventory_fact(fact: InventorySnapshotFact) -> InventorySnapshotFact:
    return director_report_service.upsert_inventory(fact)


@router.post("/records/write-offs", response_model=WriteOffFact, status_code=201)
def record_write_off_fact(fact: WriteOffFact) -> WriteOffFact:
    return director_report_service.add_write_off(fact)


@router.post("/records/donations", response_model=DonationFact, status_code=201)
def record_donation_fact(fact: DonationFact) -> DonationFact:
    return director_report_service.add_donation(fact)


@router.post("/records/volunteer-shifts", response_model=VolunteerShiftFact, status_code=201)
def record_volunteer_shift_fact(fact: VolunteerShiftFact) -> VolunteerShiftFact:
    return director_report_service.add_volunteer_shift(fact)


@router.post("/records/referrals", response_model=ReferralFact, status_code=201)
def record_referral_fact(fact: ReferralFact) -> ReferralFact:
    return director_report_service.add_referral(fact)


@router.post("/records/comm-exceptions", response_model=CommExceptionFact, status_code=201)
def record_comm_exception_fact(fact: CommExceptionFact) -> CommExceptionFact:
    return director_report_service.add_comm_exception(fact)
