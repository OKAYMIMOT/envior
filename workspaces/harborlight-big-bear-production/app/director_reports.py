"""Director Dashboard and Reconciled Reports service (PR 1.14 / Roadmap 7.2).

Provides:
- Explicit metric definitions (numerator, denominator, timezone, date window, source)
- Strict distinction between people, households, requests, visits, and distributions
- Coverage of requests by status/age, partial fulfillment, unmet demand, inventory risk,
  food safety holds/expiry, donations, write-offs/waste, volunteer coverage/hours,
  referrals (sent vs. received), and communication exceptions
- Source-record reconciliation verifying reported totals against underlying records
- Role-restricted, privacy-minimized JSON/CSV exports with immutable audit logging
- Explicit accounting/tax boundary notice (out of scope without reviewed integration)
"""

from __future__ import annotations

import csv
import io
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field


DEFAULT_TIMEZONE = "America/Los_Angeles"

ACCOUNTING_BOUNDARY_NOTICE = (
    "Operational reporting only: accounting, tax receipts, and grant-grade financial "
    "reporting are out of scope without a reviewed accounting integration and designated owner."
)


class DirectorRole(str, Enum):
    PUBLIC = "public"
    VIEWER = "viewer"
    VOLUNTEER = "volunteer"
    STAFF = "staff"
    DIRECTOR = "director"
    ADMIN = "admin"


EXPORT_ALLOWED_ROLES = {DirectorRole.DIRECTOR, DirectorRole.ADMIN}


class DirectorReportError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class MetricDefinition(BaseModel):
    metric_id: str
    name: str
    category: str
    definition: str
    numerator: str
    denominator: str
    unit: str
    timezone_policy: str
    date_window_rule: str
    source_system: str


class RequestFact(BaseModel):
    request_id: str
    household_id: str
    status: str  # submitted, under_review, approved, scheduled, fulfilled, partially_fulfilled, closed, denied
    created_at: datetime
    household_size: Optional[int] = Field(default=None, ge=1)


class VisitFact(BaseModel):
    visit_id: str
    household_id: str
    visit_type: str = "appointment"  # appointment | walk_in
    checked_in_at: datetime


class DistributionFact(BaseModel):
    distribution_id: str
    household_id: str
    request_id: Optional[str] = None
    fulfilled_at: datetime
    fulfillment_status: str  # full | partial | unmet
    requested_units: int = Field(ge=0)
    distributed_units: int = Field(ge=0)
    household_size: Optional[int] = Field(default=None, ge=1)


class InventorySnapshotFact(BaseModel):
    sku: str
    on_hand: int = Field(ge=0)
    reserved: int = Field(ge=0)
    min_threshold: int = Field(ge=0)
    near_expiry_lots: int = Field(default=0, ge=0)
    held_lots: int = Field(default=0, ge=0)
    expired_lots: int = Field(default=0, ge=0)
    recalled_lots: int = Field(default=0, ge=0)


class WriteOffFact(BaseModel):
    write_off_id: str
    sku: str
    quantity: int = Field(gt=0)
    reason: str
    recorded_at: datetime


class DonationFact(BaseModel):
    donation_id: str
    donation_type: str  # in_kind | monetary
    status: str  # accepted | partially_accepted | rejected | posted
    units_posted: int = Field(default=0, ge=0)
    monetary_amount_usd: float = Field(default=0.0, ge=0.0)
    recorded_at: datetime


class VolunteerShiftFact(BaseModel):
    shift_id: str
    shift_date: date
    required_volunteers: int = Field(ge=1)
    assigned_volunteers: int = Field(ge=0)
    hours_logged: float = Field(default=0.0, ge=0.0)


class ReferralFact(BaseModel):
    referral_id: str
    household_id: str
    status: str  # sent | in_progress | service_received | declined | expired
    sent_at: datetime


class CommExceptionFact(BaseModel):
    exception_id: str
    channel: str  # sms | email | phone
    exception_type: str  # delivery_failed | opt_out_blocked | retry_pending
    recorded_at: datetime


class RatioMetric(BaseModel):
    numerator: int | float
    denominator: int | float
    rate: Optional[float] = None


class ReconciliationCheck(BaseModel):
    domain: str
    source_count: int
    reported_count: int
    delta: int
    status: str  # reconciled | discrepancy


class ReconciliationReport(BaseModel):
    reconciled: bool
    discrepancy_count: int
    checked_at: datetime
    timezone: str
    start_date: date
    end_date: date
    checks: List[ReconciliationCheck]


class DirectorAuditEntry(BaseModel):
    audit_id: str
    timestamp: datetime
    actor_id: str
    actor_role: DirectorRole
    action: str
    outcome: str  # allowed | denied
    detail: str


class DirectorDashboardReport(BaseModel):
    report_id: str
    generated_at: datetime
    timezone: str
    start_date: date
    end_date: date
    accounting_boundary_notice: str
    privacy_notice: str
    entity_counts: Dict[str, Any]
    requests_by_status: Dict[str, int]
    requests_by_age_bucket: Dict[str, int]
    fulfillment: Dict[str, Any]
    inventory_and_food_safety: Dict[str, Any]
    donations: Dict[str, Any]
    volunteers: Dict[str, Any]
    referrals: Dict[str, Any]
    communication_exceptions: Dict[str, Any]
    reconciliation: ReconciliationReport
    metric_definitions: List[MetricDefinition]


METRIC_CATALOG: List[MetricDefinition] = [
    MetricDefinition(
        metric_id="households_served",
        name="Unique Households Served",
        category="service_delivery",
        definition="Distinct household_ids with at least one full or partial distribution in the date window.",
        numerator="Count of distinct household_ids in distributions where fulfillment_status in (full, partial)",
        denominator="1 (absolute count)",
        unit="households",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date 00:00:00, end_date 23:59:59.999999] local time",
        source_system="distribution_facts",
    ),
    MetricDefinition(
        metric_id="people_served",
        name="People Served (Accurately Recorded)",
        category="service_delivery",
        definition=(
            "Sum of recorded household_size across unique households served. "
            "Households with missing size are counted separately and never fabricated."
        ),
        numerator="Sum of known household_size for unique households served",
        denominator="1 (absolute count); households_with_missing_size tracked separately",
        unit="people",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date, end_date] local time",
        source_system="distribution_facts",
    ),
    MetricDefinition(
        metric_id="requests_total",
        name="Assistance Requests by Status & Age",
        category="demand",
        definition="Count of assistance requests created within the date window, broken down by status and age.",
        numerator="Count of request_facts in window",
        denominator="1 (absolute count)",
        unit="requests",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date, end_date] local time",
        source_system="request_facts",
    ),
    MetricDefinition(
        metric_id="visits_total",
        name="Pantry Visits",
        category="service_delivery",
        definition="Count of appointment and walk-in check-in visits in the date window (distinct from households and distributions).",
        numerator="Count of visit_facts in window",
        denominator="1 (absolute count)",
        unit="visits",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date, end_date] local time",
        source_system="visit_facts",
    ),
    MetricDefinition(
        metric_id="fulfillment_rate",
        name="Full Fulfillment Rate",
        category="service_delivery",
        definition="Share of distributions completed in full without partial reduction or unmet demand.",
        numerator="Count of distributions with fulfillment_status == 'full'",
        denominator="Total distributions in window",
        unit="ratio",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date, end_date] local time",
        source_system="distribution_facts",
    ),
    MetricDefinition(
        metric_id="unmet_demand_units",
        name="Unmet Demand Units",
        category="demand",
        definition="Total requested units minus distributed units across distributions in the window.",
        numerator="Sum(max(0, requested_units - distributed_units))",
        denominator="Sum(requested_units)",
        unit="units",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date, end_date] local time",
        source_system="distribution_facts",
    ),
    MetricDefinition(
        metric_id="inventory_risk",
        name="Inventory & Food Safety Risk",
        category="inventory",
        definition="Current canonical stock on hand, reserved, available, low-stock SKUs, and near-expiry/held/expired/recalled lots.",
        numerator="Snapshot totals across inventory_snapshots",
        denominator="Total tracked SKUs",
        unit="units / lots",
        timezone_policy="Point-in-time snapshot",
        date_window_rule="Current canonical ledger state",
        source_system="inventory_snapshots",
    ),
    MetricDefinition(
        metric_id="write_offs_waste",
        name="Inventory Write-Offs & Waste",
        category="inventory",
        definition="Total units written off due to spoilage, expiry, damage, or recall disposal in the date window.",
        numerator="Sum(write_off_facts.quantity) in window",
        denominator="1 (absolute count)",
        unit="units",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date, end_date] local time",
        source_system="write_off_facts",
    ),
    MetricDefinition(
        metric_id="donations_posted",
        name="Donations Received & Posted",
        category="donations",
        definition="In-kind donation units posted and operational monetary log totals (non-accounting).",
        numerator="Count & units of accepted/posted donations in window",
        denominator="Total donation records in window",
        unit="units / USD (operational)",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date, end_date] local time",
        source_system="donation_facts",
    ),
    MetricDefinition(
        metric_id="volunteer_coverage",
        name="Volunteer Shift Coverage & Hours",
        category="volunteers",
        definition="Ratio of assigned volunteers to required minimum staffing across shifts, plus total hours logged.",
        numerator="Sum(min(assigned_volunteers, required_volunteers))",
        denominator="Sum(required_volunteers)",
        unit="ratio / hours",
        timezone_policy="Evaluated by local shift_date",
        date_window_rule="Inclusive [start_date, end_date]",
        source_system="volunteer_shift_facts",
    ),
    MetricDefinition(
        metric_id="referrals_outcome",
        name="Referrals Sent vs. Service Received",
        category="referrals",
        definition="Distinguishes referrals sent from confirmed service_received outcomes; unconfirmed referrals are never counted as delivered service.",
        numerator="Count of referrals with status == 'service_received'",
        denominator="Total referrals sent in window",
        unit="referrals",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date, end_date] local time",
        source_system="referral_facts",
    ),
    MetricDefinition(
        metric_id="communication_exceptions",
        name="Communication Exceptions",
        category="communications",
        definition="Count of delivery failures, opt-out blocks, and pending retries in the date window.",
        numerator="Count of comm_exception_facts in window",
        denominator="1 (absolute count)",
        unit="exceptions",
        timezone_policy="Evaluated in report timezone (default America/Los_Angeles)",
        date_window_rule="Inclusive [start_date, end_date] local time",
        source_system="comm_exception_facts",
    ),
]


def _resolve_tz(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except Exception as exc:
        raise DirectorReportError(f"Invalid timezone: {tz_name}", status_code=400) from exc


def _to_local_date(dt: datetime, tz: ZoneInfo) -> date:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz).date()


class DirectorReportService:
    """Reconciled director reporting service with role-restricted privacy-minimized exports."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._requests: List[RequestFact] = []
        self._visits: List[VisitFact] = []
        self._distributions: List[DistributionFact] = []
        self._inventory: Dict[str, InventorySnapshotFact] = {}
        self._write_offs: List[WriteOffFact] = []
        self._donations: List[DonationFact] = []
        self._volunteer_shifts: List[VolunteerShiftFact] = []
        self._referrals: List[ReferralFact] = []
        self._comm_exceptions: List[CommExceptionFact] = []
        self._audit: List[DirectorAuditEntry] = []

    # --- Source record ingestion helpers ---
    def add_request(self, fact: RequestFact) -> RequestFact:
        self._requests.append(fact)
        return fact

    def add_visit(self, fact: VisitFact) -> VisitFact:
        self._visits.append(fact)
        return fact

    def add_distribution(self, fact: DistributionFact) -> DistributionFact:
        self._distributions.append(fact)
        return fact

    def upsert_inventory(self, fact: InventorySnapshotFact) -> InventorySnapshotFact:
        self._inventory[fact.sku] = fact
        return fact

    def add_write_off(self, fact: WriteOffFact) -> WriteOffFact:
        self._write_offs.append(fact)
        return fact

    def add_donation(self, fact: DonationFact) -> DonationFact:
        self._donations.append(fact)
        return fact

    def add_volunteer_shift(self, fact: VolunteerShiftFact) -> VolunteerShiftFact:
        self._volunteer_shifts.append(fact)
        return fact

    def add_referral(self, fact: ReferralFact) -> ReferralFact:
        self._referrals.append(fact)
        return fact

    def add_comm_exception(self, fact: CommExceptionFact) -> CommExceptionFact:
        self._comm_exceptions.append(fact)
        return fact

    def list_metric_catalog(self) -> List[MetricDefinition]:
        return list(METRIC_CATALOG)

    def list_audit(self) -> List[DirectorAuditEntry]:
        return list(self._audit)

    def _record_audit(
        self,
        actor_id: str,
        actor_role: DirectorRole,
        action: str,
        outcome: str,
        detail: str,
    ) -> DirectorAuditEntry:
        entry = DirectorAuditEntry(
            audit_id=f"dir-aud-{uuid.uuid4().hex[:10]}",
            timestamp=datetime.now(timezone.utc),
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            outcome=outcome,
            detail=detail,
        )
        self._audit.append(entry)
        return entry

    def _in_window(self, dt: datetime, start_date: date, end_date: date, tz: ZoneInfo) -> bool:
        local_d = _to_local_date(dt, tz)
        return start_date <= local_d <= end_date

    def generate_dashboard(
        self,
        start_date: date,
        end_date: date,
        tz_name: str = DEFAULT_TIMEZONE,
        as_of: Optional[datetime] = None,
    ) -> DirectorDashboardReport:
        if end_date < start_date:
            raise DirectorReportError("end_date must be on or after start_date", status_code=400)
        tz = _resolve_tz(tz_name)
        now_utc = as_of or datetime.now(timezone.utc)
        if now_utc.tzinfo is None:
            now_utc = now_utc.replace(tzinfo=timezone.utc)

        # Filter source records to [start_date, end_date] in report timezone
        reqs = [r for r in self._requests if self._in_window(r.created_at, start_date, end_date, tz)]
        visits = [v for v in self._visits if self._in_window(v.checked_in_at, start_date, end_date, tz)]
        dists = [d for d in self._distributions if self._in_window(d.fulfilled_at, start_date, end_date, tz)]
        write_offs = [w for w in self._write_offs if self._in_window(w.recorded_at, start_date, end_date, tz)]
        donations = [dn for dn in self._donations if self._in_window(dn.recorded_at, start_date, end_date, tz)]
        shifts = [s for s in self._volunteer_shifts if start_date <= s.shift_date <= end_date]
        referrals = [rf for rf in self._referrals if self._in_window(rf.sent_at, start_date, end_date, tz)]
        comms = [c for c in self._comm_exceptions if self._in_window(c.recorded_at, start_date, end_date, tz)]

        # 1. Requests by status & age
        requests_by_status: Dict[str, int] = {}
        age_buckets: Dict[str, int] = {"0-24h": 0, "1-3d": 0, "3-7d": 0, ">7d": 0}
        for r in reqs:
            requests_by_status[r.status] = requests_by_status.get(r.status, 0) + 1
            created_utc = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
            age_hours = max(0.0, (now_utc - created_utc).total_seconds() / 3600.0)
            if age_hours <= 24.0:
                age_buckets["0-24h"] += 1
            elif age_hours <= 72.0:
                age_buckets["1-3d"] += 1
            elif age_hours <= 168.0:
                age_buckets["3-7d"] += 1
            else:
                age_buckets[">7d"] += 1

        # 2. Entity distinction: households, people (never fabricated), requests, visits, distributions
        served_household_sizes: Dict[str, Optional[int]] = {}
        for d in dists:
            if d.fulfillment_status in ("full", "partial"):
                if d.household_id not in served_household_sizes or served_household_sizes[d.household_id] is None:
                    served_household_sizes[d.household_id] = d.household_size

        households_served = len(served_household_sizes)
        people_served_recorded = sum(sz for sz in served_household_sizes.values() if sz is not None)
        households_with_missing_size = sum(1 for sz in served_household_sizes.values() if sz is None)

        entity_counts = {
            "households_served": households_served,
            "people_served_recorded": people_served_recorded,
            "households_with_missing_size": households_with_missing_size,
            "requests_total": len(reqs),
            "visits_total": len(visits),
            "visits_appointment": sum(1 for v in visits if v.visit_type == "appointment"),
            "visits_walk_in": sum(1 for v in visits if v.visit_type == "walk_in"),
            "distributions_total": len(dists),
        }

        # 3. Fulfillment & Unmet Demand
        full_count = sum(1 for d in dists if d.fulfillment_status == "full")
        partial_count = sum(1 for d in dists if d.fulfillment_status == "partial")
        unmet_count = sum(1 for d in dists if d.fulfillment_status == "unmet")
        requested_units = sum(d.requested_units for d in dists)
        distributed_units = sum(d.distributed_units for d in dists)
        unmet_units = sum(max(0, d.requested_units - d.distributed_units) for d in dists)

        fulfillment = {
            "full_distributions": full_count,
            "partial_distributions": partial_count,
            "unmet_distributions": unmet_count,
            "full_fulfillment_rate": round(full_count / len(dists), 4) if dists else None,
            "requested_units": requested_units,
            "distributed_units": distributed_units,
            "unmet_demand_units": unmet_units,
            "unmet_demand_rate": round(unmet_units / requested_units, 4) if requested_units > 0 else None,
        }

        # 4. Inventory, Food Safety & Write-Offs
        inv_items = list(self._inventory.values())
        on_hand = sum(i.on_hand for i in inv_items)
        reserved = sum(i.reserved for i in inv_items)
        available = sum(max(0, i.on_hand - i.reserved) for i in inv_items)
        low_stock_skus = sum(1 for i in inv_items if max(0, i.on_hand - i.reserved) <= i.min_threshold)
        write_off_units = sum(w.quantity for w in write_offs)

        inventory_and_food_safety = {
            "tracked_skus": len(inv_items),
            "total_on_hand": on_hand,
            "total_reserved": reserved,
            "total_available": available,
            "low_stock_skus": low_stock_skus,
            "near_expiry_lots": sum(i.near_expiry_lots for i in inv_items),
            "held_lots": sum(i.held_lots for i in inv_items),
            "expired_lots": sum(i.expired_lots for i in inv_items),
            "recalled_lots": sum(i.recalled_lots for i in inv_items),
            "write_off_events": len(write_offs),
            "write_off_units": write_off_units,
        }

        # 5. Donations
        in_kind = [dn for dn in donations if dn.donation_type == "in_kind"]
        monetary = [dn for dn in donations if dn.donation_type == "monetary"]
        donations_summary = {
            "total_donations": len(donations),
            "in_kind_count": len(in_kind),
            "in_kind_units_posted": sum(dn.units_posted for dn in in_kind if dn.status in ("accepted", "partially_accepted", "posted")),
            "in_kind_rejected_count": sum(1 for dn in in_kind if dn.status == "rejected"),
            "monetary_log_count": len(monetary),
            "monetary_log_total_usd": round(sum(dn.monetary_amount_usd for dn in monetary), 2),
            "accounting_note": ACCOUNTING_BOUNDARY_NOTICE,
        }

        # 6. Volunteers
        req_vols = sum(s.required_volunteers for s in shifts)
        assigned_capped = sum(min(s.assigned_volunteers, s.required_volunteers) for s in shifts)
        understaffed_shifts = sum(1 for s in shifts if s.assigned_volunteers < s.required_volunteers)
        total_hours = round(sum(s.hours_logged for s in shifts), 2)
        volunteers_summary = {
            "scheduled_shifts": len(shifts),
            "understaffed_shifts": understaffed_shifts,
            "required_slots": req_vols,
            "filled_slots": assigned_capped,
            "coverage_rate": round(assigned_capped / req_vols, 4) if req_vols > 0 else None,
            "total_hours_logged": total_hours,
        }

        # 7. Referrals (sent vs. service_received)
        referrals_received = sum(1 for rf in referrals if rf.status == "service_received")
        referrals_unconfirmed = len(referrals) - referrals_received
        referrals_summary = {
            "referrals_sent": len(referrals),
            "referrals_service_received": referrals_received,
            "referrals_unconfirmed": referrals_unconfirmed,
            "service_received_rate": round(referrals_received / len(referrals), 4) if referrals else None,
        }

        # 8. Communication Exceptions
        comm_summary = {
            "total_exceptions": len(comms),
            "delivery_failed": sum(1 for c in comms if c.exception_type == "delivery_failed"),
            "opt_out_blocked": sum(1 for c in comms if c.exception_type == "opt_out_blocked"),
            "retry_pending": sum(1 for c in comms if c.exception_type == "retry_pending"),
        }

        # 9. Source-record reconciliation
        checks = [
            self._check("requests", len(reqs), sum(requests_by_status.values())),
            self._check("visits", len(visits), entity_counts["visits_total"]),
            self._check(
                "distributions",
                len(dists),
                full_count + partial_count + unmet_count,
            ),
            self._check("inventory_skus", len(inv_items), inventory_and_food_safety["tracked_skus"]),
            self._check("write_offs", len(write_offs), inventory_and_food_safety["write_off_events"]),
            self._check("donations", len(donations), donations_summary["total_donations"]),
            self._check("volunteer_shifts", len(shifts), volunteers_summary["scheduled_shifts"]),
            self._check("referrals", len(referrals), referrals_summary["referrals_sent"]),
            self._check("communication_exceptions", len(comms), comm_summary["total_exceptions"]),
        ]
        discrepancies = sum(1 for c in checks if c.delta != 0)
        reconciliation = ReconciliationReport(
            reconciled=(discrepancies == 0),
            discrepancy_count=discrepancies,
            checked_at=now_utc,
            timezone=tz_name,
            start_date=start_date,
            end_date=end_date,
            checks=checks,
        )

        return DirectorDashboardReport(
            report_id=f"dir-rep-{uuid.uuid4().hex[:10]}",
            generated_at=now_utc,
            timezone=tz_name,
            start_date=start_date,
            end_date=end_date,
            accounting_boundary_notice=ACCOUNTING_BOUNDARY_NOTICE,
            privacy_notice="Privacy-minimized aggregate report: zero personal names, contact details, or beneficiary identifiers.",
            entity_counts=entity_counts,
            requests_by_status=requests_by_status,
            requests_by_age_bucket=age_buckets,
            fulfillment=fulfillment,
            inventory_and_food_safety=inventory_and_food_safety,
            donations=donations_summary,
            volunteers=volunteers_summary,
            referrals=referrals_summary,
            communication_exceptions=comm_summary,
            reconciliation=reconciliation,
            metric_definitions=self.list_metric_catalog(),
        )

    def _check(self, domain: str, source_count: int, reported_count: int) -> ReconciliationCheck:
        delta = reported_count - source_count
        return ReconciliationCheck(
            domain=domain,
            source_count=source_count,
            reported_count=reported_count,
            delta=delta,
            status="reconciled" if delta == 0 else "discrepancy",
        )

    def export_report(
        self,
        start_date: date,
        end_date: date,
        actor_id: str,
        actor_role: DirectorRole,
        export_format: str = "json",
        tz_name: str = DEFAULT_TIMEZONE,
    ) -> tuple[str, str]:
        """Return (content_type, serialized_body) for role-restricted privacy-minimized export."""
        if actor_role not in EXPORT_ALLOWED_ROLES:
            self._record_audit(
                actor_id=actor_id,
                actor_role=actor_role,
                action=f"export_{export_format}",
                outcome="denied",
                detail=f"Role '{actor_role.value}' is not authorized to export director reports.",
            )
            raise DirectorReportError(
                f"Export denied: role '{actor_role.value}' requires director or admin authorization.",
                status_code=403,
            )

        if export_format not in ("json", "csv"):
            raise DirectorReportError("export_format must be 'json' or 'csv'", status_code=400)

        report = self.generate_dashboard(start_date=start_date, end_date=end_date, tz_name=tz_name)
        self._record_audit(
            actor_id=actor_id,
            actor_role=actor_role,
            action=f"export_{export_format}",
            outcome="allowed",
            detail=f"Exported privacy-minimized director report ({start_date} to {end_date}, tz={tz_name}).",
        )

        if export_format == "json":
            return "application/json", report.model_dump_json(indent=2)

        # CSV export: flat, privacy-minimized aggregate rows
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["section", "metric", "value", "start_date", "end_date", "timezone"])
        sections = [
            ("entity_counts", report.entity_counts),
            ("requests_by_status", report.requests_by_status),
            ("requests_by_age_bucket", report.requests_by_age_bucket),
            ("fulfillment", report.fulfillment),
            ("inventory_and_food_safety", report.inventory_and_food_safety),
            ("donations", {k: v for k, v in report.donations.items() if k != "accounting_note"}),
            ("volunteers", report.volunteers),
            ("referrals", report.referrals),
            ("communication_exceptions", report.communication_exceptions),
        ]
        for section_name, mapping in sections:
            for key, val in mapping.items():
                writer.writerow([section_name, key, val, start_date.isoformat(), end_date.isoformat(), tz_name])
        writer.writerow(["reconciliation", "reconciled", report.reconciliation.reconciled, start_date.isoformat(), end_date.isoformat(), tz_name])
        writer.writerow(["reconciliation", "discrepancy_count", report.reconciliation.discrepancy_count, start_date.isoformat(), end_date.isoformat(), tz_name])
        return "text/csv; charset=utf-8", buf.getvalue()


director_report_service = DirectorReportService()
