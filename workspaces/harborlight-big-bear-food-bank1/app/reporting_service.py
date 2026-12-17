"""Reporting and Management Dashboard service for PR QA-35."""

from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.distribution_service import distribution_service
from app.donation_service import donation_service
from app.inventory_service import inventory_service
from app.referral_service import referral_service
from app.reporting_models import (
    AUTHORIZED_EXPORT_ROLES,
    AssistanceRequestReport,
    DateRangeMeta,
    DistributionReport,
    DonationReportSummary,
    FoodWasteReport,
    HouseholdReport,
    InventoryReport,
    ManagementDashboardReport,
    OutstandingTaskItem,
    OutstandingTasksReport,
    ReferralReport,
    ReportRole,
    ReportType,
    VolunteerReport,
)
from app.store import intake_store
from app.training_service import training_service


def _to_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
        except ValueError:
            try:
                return date.fromisoformat(raw[:10])
            except ValueError:
                return None
    return None


def _in_date_range(
    value: Any,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> bool:
    if start_date is None and end_date is None:
        return True
    record_date = _to_date(value)
    if record_date is None:
        return False
    if start_date is not None and record_date < start_date:
        return False
    if end_date is not None and record_date > end_date:
        return False
    return True


def _enum_str(value: Any) -> str:
    if hasattr(value, "value"):
        return str(value.value)
    return str(value)


def _pdf_escape(text: str) -> str:
    safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_simple_pdf(title: str, lines: List[str]) -> bytes:
    """Generate a valid minimal PDF 1.4 document with no external dependencies."""
    all_lines = [title, "=" * min(len(title), 72), ""] + lines
    lines_per_page = 46
    pages: List[List[str]] = [
        all_lines[i : i + lines_per_page]
        for i in range(0, max(len(all_lines), 1), lines_per_page)
    ]

    objects: List[bytes] = []
    # Object 1: Catalog
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    # Object 2: Pages (placeholder, filled after page objects are known)
    objects.append(b"")
    # Object 3: Font
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"
    )

    page_obj_nums: List[int] = []
    for page_lines in pages:
        content_ops = ["BT", "/F1 9 Tf", "40 760 Td", "14 TL"]
        for idx, line in enumerate(page_lines):
            escaped = _pdf_escape(line[:96])
            if idx == 0:
                content_ops.append(f"({escaped}) Tj")
            else:
                content_ops.append(f"T* ({escaped}) Tj")
        content_ops.append("ET")
        stream_bytes = "\n".join(content_ops).encode("latin-1")
        content_obj_num = len(objects) + 1
        objects.append(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream"
        )
        page_obj_num = len(objects) + 1
        page_obj_nums.append(page_obj_num)
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> "
                f"/Contents {content_obj_num} 0 R >>"
            ).encode("latin-1")
        )

    kids_str = " ".join(f"{num} 0 R" for num in page_obj_nums)
    objects[1] = (
        f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_nums)} >>"
    ).encode("latin-1")

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: List[int] = [0]
    for obj_num, obj_body in enumerate(objects, start=1):
        offsets.append(buf.tell())
        buf.write(f"{obj_num} 0 obj\n".encode("latin-1"))
        buf.write(obj_body)
        buf.write(b"\nendobj\n")

    xref_offset = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("latin-1"))

    buf.write(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("latin-1")
    )
    return buf.getvalue()


class ReportingService:
    """Aggregates and reconciles operational reports across all food bank domains."""

    def verify_export_authorization(self, role_header: Optional[str]) -> ReportRole:
        normalized = (role_header or ReportRole.VIEWER.value).strip().lower()
        try:
            role = ReportRole(normalized)
        except ValueError as exc:
            raise PermissionError(
                f"Unauthorized export role: '{role_header}'."
            ) from exc
        if role not in AUTHORIZED_EXPORT_ROLES:
            raise PermissionError(
                f"Role '{role.value}' is not authorized to export reports. "
                f"Authorized roles: admin, manager, coordinator."
            )
        return role

    def get_household_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> HouseholdReport:
        households = [
            h
            for h in intake_store._households.values()
            if _in_date_range(h.created_at, start_date, end_date)
        ]
        total_households = len(households)
        total_individuals = sum(h.household_size for h in households)
        total_adults = sum(h.adults_count for h in households)
        total_children = sum(h.children_count for h in households)
        total_seniors = sum(h.seniors_count for h in households)
        avg_size = (
            round(total_individuals / total_households, 2)
            if total_households > 0
            else 0.0
        )
        by_zip = Counter(h.zip_code or "unknown" for h in households)
        by_lang = Counter(h.preferred_language or "unknown" for h in households)

        return HouseholdReport(
            total_households=total_households,
            total_individuals=total_individuals,
            total_adults=total_adults,
            total_children=total_children,
            total_seniors=total_seniors,
            average_household_size=avg_size,
            by_zip_code=dict(sorted(by_zip.items())),
            by_language=dict(sorted(by_lang.items())),
        )

    def get_distribution_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> DistributionReport:
        events = [
            e
            for e in distribution_service.list_events()
            if _in_date_range(e.event_date or e.created_at, start_date, end_date)
        ]
        packages = [
            p
            for p in distribution_service.list_packages()
            if _in_date_range(p.created_at, start_date, end_date)
        ]
        by_status: Counter[str] = Counter()
        completed = 0
        pending = 0
        cancelled = 0
        shortages = 0
        households_served = set()
        total_units = 0.0

        for pkg in packages:
            status = _enum_str(pkg.status).lower()
            by_status[status] += 1
            if status == "completed":
                completed += 1
                if pkg.household_id:
                    households_served.add(pkg.household_id)
                for line in pkg.lines:
                    qty = getattr(line, "allocated_quantity", None)
                    if qty is None:
                        qty = getattr(line, "quantity_fulfilled", None)
                    if qty is None:
                        qty = getattr(line, "requested_quantity", 0.0)
                    total_units += float(qty or 0.0)
            elif status == "cancelled":
                cancelled += 1
            else:
                pending += 1
            if pkg.has_shortages:
                shortages += 1

        return DistributionReport(
            total_events=len(events),
            total_packages=len(packages),
            completed_packages=completed,
            pending_packages=pending,
            cancelled_packages=cancelled,
            packages_with_shortages=shortages,
            unique_households_served=len(households_served),
            total_units_distributed=round(total_units, 2),
            by_status=dict(sorted(by_status.items())),
        )

    def get_assistance_request_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> AssistanceRequestReport:
        requests = [
            r
            for r in intake_store.list_intake_requests()
            if _in_date_range(r.created_at, start_date, end_date)
        ]
        by_status: Counter[str] = Counter()
        by_method: Counter[str] = Counter()
        pending = 0
        approved = 0
        denied = 0
        missing_info = 0

        for req in requests:
            status = _enum_str(req.status).lower()
            method = _enum_str(req.intake_method).lower()
            by_status[status] += 1
            by_method[method] += 1
            if status in {"submitted", "pending_review", "under_review"}:
                pending += 1
            elif status == "approved":
                approved += 1
            elif status in {"denied", "rejected"}:
                denied += 1
            elif status == "missing_info":
                missing_info += 1

        return AssistanceRequestReport(
            total_requests=len(requests),
            pending_requests=pending,
            approved_requests=approved,
            denied_requests=denied,
            missing_info_requests=missing_info,
            by_status=dict(sorted(by_status.items())),
            by_intake_method=dict(sorted(by_method.items())),
        )

    def get_inventory_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> InventoryReport:
        lots = [
            lot
            for lot in inventory_service.list_lots()
            if _in_date_range(lot.received_at, start_date, end_date)
        ]
        by_category: Dict[str, float] = defaultdict(float)
        by_status: Counter[str] = Counter()
        active = 0
        quarantined = 0
        recalled = 0
        total_on_hand = 0.0
        total_reserved = 0.0
        total_damaged = 0.0

        for lot in lots:
            status = _enum_str(lot.status).lower()
            by_status[status] += 1
            if status in {"available", "active"}:
                active += 1
            elif status == "quarantined":
                quarantined += 1
            elif status == "recalled":
                recalled += 1
            on_hand = float(lot.quantity_on_hand or 0.0)
            reserved = float(lot.quantity_reserved or 0.0)
            damaged = float(lot.quantity_damaged or 0.0)
            total_on_hand += on_hand
            total_reserved += reserved
            total_damaged += damaged
            by_category[lot.category or "uncategorized"] += on_hand

        return InventoryReport(
            total_lots=len(lots),
            active_lots=active,
            quarantined_lots=quarantined,
            recalled_lots=recalled,
            total_quantity_on_hand=round(total_on_hand, 2),
            total_quantity_reserved=round(total_reserved, 2),
            total_quantity_damaged=round(total_damaged, 2),
            by_category={k: round(v, 2) for k, v in sorted(by_category.items())},
            by_status=dict(sorted(by_status.items())),
        )

    def get_donation_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> DonationReportSummary:
        donors = [
            d
            for d in donation_service.list_donors()
            if _in_date_range(d.created_at, start_date, end_date)
        ]
        donations = [
            d
            for d in donation_service.list_donations()
            if _in_date_range(d.received_at or d.created_at, start_date, end_date)
        ]
        by_type: Counter[str] = Counter()
        by_source: Counter[str] = Counter()
        by_status: Counter[str] = Counter()
        monetary_total = 0.0
        in_kind_count = 0
        total_in_kind_items = 0

        for don in donations:
            dtype = _enum_str(don.donation_type).lower()
            dsource = _enum_str(don.donation_source).lower()
            dstatus = _enum_str(don.status).lower()
            by_type[dtype] += 1
            by_source[dsource] += 1
            by_status[dstatus] += 1
            if don.monetary_amount_usd:
                monetary_total += float(don.monetary_amount_usd)
            if don.items:
                in_kind_count += 1
                total_in_kind_items += len(don.items)

        return DonationReportSummary(
            total_donors=len(donors),
            total_donations=len(donations),
            monetary_total_usd=round(monetary_total, 2),
            in_kind_donations_count=in_kind_count,
            total_in_kind_items=total_in_kind_items,
            by_type=dict(sorted(by_type.items())),
            by_source=dict(sorted(by_source.items())),
            by_status=dict(sorted(by_status.items())),
        )

    def get_volunteer_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> VolunteerReport:
        personnel = [
            p
            for p in training_service._personnel.values()
            if _in_date_range(getattr(p, "created_at", None), start_date, end_date)
        ]
        active_volunteers = sum(
            1
            for p in personnel
            if p.active and _enum_str(p.person_type).lower() == "volunteer"
        )
        active_staff = sum(
            1
            for p in personnel
            if p.active and _enum_str(p.person_type).lower() == "staff"
        )
        shifts = [
            s
            for s in training_service.list_shifts()
            if _in_date_range(getattr(s, "shift_date", None), start_date, end_date)
        ]
        attendance = [
            a
            for a in training_service.list_attendance()
            if _in_date_range(a.check_in_time or a.check_out_time, start_date, end_date)
        ]
        total_hours = sum(float(a.hours_logged or 0.0) for a in attendance)
        reminders = training_service.get_training_reminders()

        return VolunteerReport(
            total_personnel=len(personnel),
            active_volunteers=active_volunteers,
            active_staff=active_staff,
            total_shifts=len(shifts),
            total_attendance_records=len(attendance),
            total_hours_logged=round(total_hours, 2),
            training_reminders_count=len(reminders),
        )

    def get_food_waste_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> FoodWasteReport:
        lots = [
            lot
            for lot in inventory_service.list_lots()
            if _in_date_range(lot.received_at, start_date, end_date)
        ]
        movements = [
            m
            for m in inventory_service.get_history()
            if _in_date_range(m.created_at, start_date, end_date)
        ]
        waste_movement_types = {"damage", "spoilage", "waste", "expired", "disposal"}
        waste_movements = [
            m
            for m in movements
            if _enum_str(m.movement_type).lower() in waste_movement_types
        ]

        total_damaged = 0.0
        affected_lots = 0
        quarantined = 0
        recalled = 0
        by_category: Dict[str, float] = defaultdict(float)

        for lot in lots:
            dmg = float(lot.quantity_damaged or 0.0)
            status = _enum_str(lot.status).lower()
            if dmg > 0:
                total_damaged += dmg
                affected_lots += 1
                by_category[lot.category or "uncategorized"] += dmg
            if status == "quarantined":
                quarantined += 1
            elif status == "recalled":
                recalled += 1

        return FoodWasteReport(
            total_damaged_units=round(total_damaged, 2),
            affected_lots_count=affected_lots,
            quarantined_lots_count=quarantined,
            recalled_lots_count=recalled,
            waste_movements_count=len(waste_movements),
            by_category_damaged_units={
                k: round(v, 2) for k, v in sorted(by_category.items())
            },
        )

    def get_referral_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> ReferralReport:
        partners = list(referral_service._partners.values())
        referrals = [
            r
            for r in referral_service._referrals.values()
            if _in_date_range(r.created_at, start_date, end_date)
        ]
        by_category: Counter[str] = Counter()
        by_urgency: Counter[str] = Counter()
        by_status: Counter[str] = Counter()
        open_count = 0
        closed_count = 0
        overdue = 0
        today = datetime.now(timezone.utc).date()

        for ref in referrals:
            cat = _enum_str(ref.category).lower()
            urg = _enum_str(ref.urgency).lower()
            st = _enum_str(ref.status).lower()
            by_category[cat] += 1
            by_urgency[urg] += 1
            by_status[st] += 1
            if st in {"closed", "completed", "cancelled"}:
                closed_count += 1
            else:
                open_count += 1
                fdate = _to_date(ref.follow_up_date)
                if fdate is not None and fdate < today:
                    overdue += 1

        return ReferralReport(
            total_partners=len(partners),
            total_referrals=len(referrals),
            open_referrals=open_count,
            closed_referrals=closed_count,
            overdue_follow_ups=overdue,
            by_category=dict(sorted(by_category.items())),
            by_urgency=dict(sorted(by_urgency.items())),
            by_status=dict(sorted(by_status.items())),
        )

    def get_outstanding_tasks_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> OutstandingTasksReport:
        items: List[OutstandingTaskItem] = []

        # 1. Pending / missing-info assistance requests (no PII)
        pending_reqs = 0
        for req in intake_store.list_intake_requests():
            if not _in_date_range(req.created_at, start_date, end_date):
                continue
            st = _enum_str(req.status).lower()
            if st in {"submitted", "pending_review", "under_review", "missing_info"}:
                pending_reqs += 1
                items.append(
                    OutstandingTaskItem(
                        task_id=f"intake:{req.id}",
                        domain="assistance_requests",
                        priority="high" if st == "missing_info" else "medium",
                        summary=f"Review assistance request {req.id}",
                        status=st,
                    )
                )

        # 2. Incomplete distribution packages (no PII)
        incomplete_pkgs = 0
        for pkg in distribution_service.list_packages():
            if not _in_date_range(pkg.created_at, start_date, end_date):
                continue
            st = _enum_str(pkg.status).lower()
            if st not in {"completed", "cancelled"}:
                incomplete_pkgs += 1
                items.append(
                    OutstandingTaskItem(
                        task_id=f"distribution:{pkg.id}",
                        domain="distributions",
                        priority="high" if pkg.has_shortages else "medium",
                        summary=f"Complete distribution package {pkg.id}",
                        status=st,
                    )
                )

        # 3. Open referrals (no PII)
        open_refs = 0
        for ref in referral_service._referrals.values():
            if not _in_date_range(ref.created_at, start_date, end_date):
                continue
            st = _enum_str(ref.status).lower()
            if st not in {"closed", "completed", "cancelled"}:
                open_refs += 1
                items.append(
                    OutstandingTaskItem(
                        task_id=f"referral:{ref.id}",
                        domain="referrals",
                        priority=_enum_str(ref.urgency).lower(),
                        summary=f"Follow up on referral {ref.id} ({_enum_str(ref.category)})",
                        status=st,
                    )
                )

        # 4. Quarantined or recalled inventory lots
        flagged_lots = 0
        for lot in inventory_service.list_lots():
            if not _in_date_range(lot.received_at, start_date, end_date):
                continue
            st = _enum_str(lot.status).lower()
            if st in {"quarantined", "recalled"}:
                flagged_lots += 1
                items.append(
                    OutstandingTaskItem(
                        task_id=f"inventory:{lot.id}",
                        domain="inventory",
                        priority="high",
                        summary=f"Resolve {st} lot {lot.lot_number} ({lot.sku})",
                        status=st,
                    )
                )

        # 5. Training reminders
        reminders = training_service.get_training_reminders()
        for idx, rem in enumerate(reminders, start=1):
            reason = (
                rem.get("reason", "renewal due")
                if isinstance(rem, dict)
                else getattr(rem, "reason", None)
                or getattr(rem, "status", "renewal due")
            )
            items.append(
                OutstandingTaskItem(
                    task_id=f"training:reminder-{idx}",
                    domain="volunteers",
                    priority="medium",
                    summary=f"Training compliance reminder ({reason})",
                    status="pending",
                )
            )

        return OutstandingTasksReport(
            total_outstanding=len(items),
            pending_assistance_requests=pending_reqs,
            incomplete_distribution_packages=incomplete_pkgs,
            open_referrals=open_refs,
            quarantined_or_recalled_lots=flagged_lots,
            training_reminders=len(reminders),
            items=items,
        )

    def get_dashboard_report(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> ManagementDashboardReport:
        return ManagementDashboardReport(
            generated_at=datetime.now(timezone.utc),
            date_range=DateRangeMeta(start_date=start_date, end_date=end_date),
            households=self.get_household_report(start_date, end_date),
            distributions=self.get_distribution_report(start_date, end_date),
            assistance_requests=self.get_assistance_request_report(
                start_date, end_date
            ),
            inventory=self.get_inventory_report(start_date, end_date),
            donations=self.get_donation_report(start_date, end_date),
            volunteers=self.get_volunteer_report(start_date, end_date),
            food_waste=self.get_food_waste_report(start_date, end_date),
            referrals=self.get_referral_report(start_date, end_date),
            outstanding_tasks=self.get_outstanding_tasks_report(
                start_date, end_date
            ),
        )

    def _collect_export_rows(
        self,
        report_type: ReportType,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> List[Tuple[str, str, str]]:
        """Return sanitized (section, metric, value) rows with zero PII."""
        dashboard = self.get_dashboard_report(start_date, end_date)
        rows: List[Tuple[str, str, str]] = []

        def add_section(section: str, data: Dict[str, Any]) -> None:
            for key, val in data.items():
                if isinstance(val, dict):
                    for sub_k, sub_v in val.items():
                        rows.append((section, f"{key}.{sub_k}", str(sub_v)))
                elif isinstance(val, list):
                    rows.append((section, f"{key}_count", str(len(val))))
                else:
                    rows.append((section, key, str(val)))

        section_map: Dict[ReportType, Tuple[str, Dict[str, Any]]] = {
            ReportType.HOUSEHOLDS: ("households", dashboard.households.model_dump()),
            ReportType.DISTRIBUTIONS: (
                "distributions",
                dashboard.distributions.model_dump(),
            ),
            ReportType.ASSISTANCE_REQUESTS: (
                "assistance_requests",
                dashboard.assistance_requests.model_dump(),
            ),
            ReportType.INVENTORY: ("inventory", dashboard.inventory.model_dump()),
            ReportType.DONATIONS: ("donations", dashboard.donations.model_dump()),
            ReportType.VOLUNTEERS: ("volunteers", dashboard.volunteers.model_dump()),
            ReportType.FOOD_WASTE: ("food_waste", dashboard.food_waste.model_dump()),
            ReportType.REFERRALS: ("referrals", dashboard.referrals.model_dump()),
            ReportType.OUTSTANDING_TASKS: (
                "outstanding_tasks",
                dashboard.outstanding_tasks.model_dump(),
            ),
        }

        if report_type == ReportType.DASHBOARD:
            for sec_name, sec_data in section_map.values():
                add_section(sec_name, sec_data)
        else:
            sec_name, sec_data = section_map[report_type]
            add_section(sec_name, sec_data)

        return rows

    def export_csv(
        self,
        report_type: ReportType,
        role_header: Optional[str],
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> str:
        self.verify_export_authorization(role_header)
        rows = self._collect_export_rows(report_type, start_date, end_date)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["section", "metric", "value"])
        for section, metric, value in rows:
            writer.writerow([section, metric, value])
        return buf.getvalue()

    def export_pdf(
        self,
        report_type: ReportType,
        role_header: Optional[str],
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> bytes:
        role = self.verify_export_authorization(role_header)
        rows = self._collect_export_rows(report_type, start_date, end_date)
        date_label = (
            f"{start_date or 'beginning'} to {end_date or 'present'}"
        )
        header_lines = [
            f"Report Type: {report_type.value}",
            f"Date Range: {date_label}",
            f"Exported By Role: {role.value}",
            "Privacy Notice: Aggregate operational metrics only (PII restricted).",
            "",
        ]
        body_lines = [
            f"[{section}] {metric}: {value}" for section, metric, value in rows
        ]
        return _build_simple_pdf(
            "Harborlight Big Bear Food Bank - Management Report",
            header_lines + body_lines,
        )


reporting_service = ReportingService()
