"""FastAPI routes for PR QA-35 — Reporting and Management Dashboard."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import Response

from app.reporting_models import (
    AssistanceRequestReport,
    DistributionReport,
    DonationReportSummary,
    FoodWasteReport,
    HouseholdReport,
    InventoryReport,
    ManagementDashboardReport,
    OutstandingTasksReport,
    ReferralReport,
    ReportType,
    VolunteerReport,
)
from app.reporting_service import reporting_service

router = APIRouter(prefix="/api/v1/reports", tags=["Reporting & Management Dashboard"])


def _validate_date_range(
    start_date: Optional[date], end_date: Optional[date]
) -> None:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=400,
            detail="start_date must be on or before end_date.",
        )


@router.get("/dashboard", response_model=ManagementDashboardReport)
def get_management_dashboard(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> ManagementDashboardReport:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_dashboard_report(start_date, end_date)


@router.get("/households", response_model=HouseholdReport)
def get_households_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> HouseholdReport:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_household_report(start_date, end_date)


@router.get("/distributions", response_model=DistributionReport)
def get_distributions_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> DistributionReport:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_distribution_report(start_date, end_date)


@router.get("/assistance-requests", response_model=AssistanceRequestReport)
def get_assistance_requests_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> AssistanceRequestReport:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_assistance_request_report(start_date, end_date)


@router.get("/inventory", response_model=InventoryReport)
def get_inventory_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> InventoryReport:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_inventory_report(start_date, end_date)


@router.get("/donations", response_model=DonationReportSummary)
def get_donations_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> DonationReportSummary:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_donation_report(start_date, end_date)


@router.get("/volunteers", response_model=VolunteerReport)
def get_volunteers_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> VolunteerReport:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_volunteer_report(start_date, end_date)


@router.get("/food-waste", response_model=FoodWasteReport)
def get_food_waste_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> FoodWasteReport:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_food_waste_report(start_date, end_date)


@router.get("/referrals", response_model=ReferralReport)
def get_referrals_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> ReferralReport:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_referral_report(start_date, end_date)


@router.get("/outstanding-tasks", response_model=OutstandingTasksReport)
def get_outstanding_tasks_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
) -> OutstandingTasksReport:
    _validate_date_range(start_date, end_date)
    return reporting_service.get_outstanding_tasks_report(start_date, end_date)


@router.get("/export/csv")
def export_report_csv(
    report_type: ReportType = Query(default=ReportType.DASHBOARD),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    x_user_role: Optional[str] = Header(default=None, alias="X-User-Role"),
) -> Response:
    _validate_date_range(start_date, end_date)
    try:
        csv_content = reporting_service.export_csv(
            report_type=report_type,
            role_header=x_user_role,
            start_date=start_date,
            end_date=end_date,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    filename = f"harborlight_{report_type.value}_report.csv"
    return Response(
        content=csv_content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export/pdf")
def export_report_pdf(
    report_type: ReportType = Query(default=ReportType.DASHBOARD),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    x_user_role: Optional[str] = Header(default=None, alias="X-User-Role"),
) -> Response:
    _validate_date_range(start_date, end_date)
    try:
        pdf_bytes = reporting_service.export_pdf(
            report_type=report_type,
            role_header=x_user_role,
            start_date=start_date,
            end_date=end_date,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    filename = f"harborlight_{report_type.value}_report.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
