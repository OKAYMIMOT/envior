"""Pydantic models for PR QA-35 — Reporting and Management Dashboard."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class ReportRole(str, Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    COORDINATOR = "coordinator"
    VOLUNTEER = "volunteer"
    VIEWER = "viewer"


AUTHORIZED_EXPORT_ROLES = {
    ReportRole.ADMIN,
    ReportRole.MANAGER,
    ReportRole.COORDINATOR,
}


class ReportType(str, Enum):
    DASHBOARD = "dashboard"
    HOUSEHOLDS = "households"
    DISTRIBUTIONS = "distributions"
    ASSISTANCE_REQUESTS = "assistance_requests"
    INVENTORY = "inventory"
    DONATIONS = "donations"
    VOLUNTEERS = "volunteers"
    FOOD_WASTE = "food_waste"
    REFERRALS = "referrals"
    OUTSTANDING_TASKS = "outstanding_tasks"


class DateRangeMeta(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class HouseholdReport(BaseModel):
    total_households: int = 0
    total_individuals: int = 0
    total_adults: int = 0
    total_children: int = 0
    total_seniors: int = 0
    average_household_size: float = 0.0
    by_zip_code: Dict[str, int] = Field(default_factory=dict)
    by_language: Dict[str, int] = Field(default_factory=dict)


class DistributionReport(BaseModel):
    total_events: int = 0
    total_packages: int = 0
    completed_packages: int = 0
    pending_packages: int = 0
    cancelled_packages: int = 0
    packages_with_shortages: int = 0
    unique_households_served: int = 0
    total_units_distributed: float = 0.0
    by_status: Dict[str, int] = Field(default_factory=dict)


class AssistanceRequestReport(BaseModel):
    total_requests: int = 0
    pending_requests: int = 0
    approved_requests: int = 0
    denied_requests: int = 0
    missing_info_requests: int = 0
    by_status: Dict[str, int] = Field(default_factory=dict)
    by_intake_method: Dict[str, int] = Field(default_factory=dict)


class InventoryReport(BaseModel):
    total_lots: int = 0
    active_lots: int = 0
    quarantined_lots: int = 0
    recalled_lots: int = 0
    total_quantity_on_hand: float = 0.0
    total_quantity_reserved: float = 0.0
    total_quantity_damaged: float = 0.0
    by_category: Dict[str, float] = Field(default_factory=dict)
    by_status: Dict[str, int] = Field(default_factory=dict)


class DonationReportSummary(BaseModel):
    total_donors: int = 0
    total_donations: int = 0
    monetary_total_usd: float = 0.0
    in_kind_donations_count: int = 0
    total_in_kind_items: int = 0
    by_type: Dict[str, int] = Field(default_factory=dict)
    by_source: Dict[str, int] = Field(default_factory=dict)
    by_status: Dict[str, int] = Field(default_factory=dict)


class VolunteerReport(BaseModel):
    total_personnel: int = 0
    active_volunteers: int = 0
    active_staff: int = 0
    total_shifts: int = 0
    total_attendance_records: int = 0
    total_hours_logged: float = 0.0
    training_reminders_count: int = 0


class FoodWasteReport(BaseModel):
    total_damaged_units: float = 0.0
    affected_lots_count: int = 0
    quarantined_lots_count: int = 0
    recalled_lots_count: int = 0
    waste_movements_count: int = 0
    by_category_damaged_units: Dict[str, float] = Field(default_factory=dict)


class ReferralReport(BaseModel):
    total_partners: int = 0
    total_referrals: int = 0
    open_referrals: int = 0
    closed_referrals: int = 0
    overdue_follow_ups: int = 0
    by_category: Dict[str, int] = Field(default_factory=dict)
    by_urgency: Dict[str, int] = Field(default_factory=dict)
    by_status: Dict[str, int] = Field(default_factory=dict)


class OutstandingTaskItem(BaseModel):
    task_id: str
    domain: str
    priority: str
    summary: str
    status: str


class OutstandingTasksReport(BaseModel):
    total_outstanding: int = 0
    pending_assistance_requests: int = 0
    incomplete_distribution_packages: int = 0
    open_referrals: int = 0
    quarantined_or_recalled_lots: int = 0
    training_reminders: int = 0
    items: List[OutstandingTaskItem] = Field(default_factory=list)


class ManagementDashboardReport(BaseModel):
    generated_at: datetime
    date_range: DateRangeMeta
    households: HouseholdReport
    distributions: DistributionReport
    assistance_requests: AssistanceRequestReport
    inventory: InventoryReport
    donations: DonationReportSummary
    volunteers: VolunteerReport
    food_waste: FoodWasteReport
    referrals: ReferralReport
    outstanding_tasks: OutstandingTasksReport
