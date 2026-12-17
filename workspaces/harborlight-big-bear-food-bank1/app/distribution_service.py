"""Thread-safe Distribution Package Builder Service (PR QA-28)."""

from __future__ import annotations

import threading
import uuid
from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Tuple

from app.distribution_models import (
    AvailabilityCheckRequest,
    AvailabilityCheckResponse,
    AvailabilityLineResult,
    CancelPackageRequest,
    CompletePackageRequest,
    DistributionEvent,
    DistributionEventCreate,
    DistributionLocation,
    DistributionLocationCreate,
    DistributionPackage,
    DistributionRule,
    DistributionRuleCreate,
    DistributionSchedule,
    DistributionScheduleCreate,
    EventReconciliationReport,
    EventReconciliationRequest,
    EventStatus,
    LineFulfillmentStatus,
    PackageItemLine,
    PackageItemRequest,
    PackagePrepareRequest,
    PackageStatus,
    PackageTemplate,
    PackageTemplateCreate,
    ReconciliationSkuSummary,
    SubstitutionRequest,
)
from app.inventory_models import ItemCategory, ReservationRequest
from app.inventory_service import InventoryError, InventoryService, inventory_service


class DistributionError(Exception):
    """Base error for distribution package builder operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class DistributionService:
    """Manages distribution locations, schedules, events, rules, templates, packages, and reconciliation."""

    def __init__(self, inv_service: InventoryService) -> None:
        self._lock = threading.RLock()
        self._inventory = inv_service
        self._locations: Dict[str, DistributionLocation] = {}
        self._schedules: Dict[str, DistributionSchedule] = {}
        self._events: Dict[str, DistributionEvent] = {}
        self._rules: Dict[str, DistributionRule] = {}
        self._templates: Dict[str, PackageTemplate] = {}
        self._packages: Dict[str, DistributionPackage] = {}
        self._reconciliations: Dict[str, EventReconciliationReport] = {}

    def reset(self) -> None:
        with self._lock:
            self._locations.clear()
            self._schedules.clear()
            self._events.clear()
            self._rules.clear()
            self._templates.clear()
            self._packages.clear()
            self._reconciliations.clear()

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    # ── Locations ──────────────────────────────────────────────────────────

    def create_location(self, req: DistributionLocationCreate) -> DistributionLocation:
        with self._lock:
            loc = DistributionLocation(
                id=f"loc-{uuid.uuid4().hex[:10]}",
                name=req.name.strip(),
                address=req.address.strip(),
                capacity_households=req.capacity_households,
                active=req.active,
                notes=req.notes,
                created_at=self._now(),
            )
            self._locations[loc.id] = loc
            return loc.model_copy(deep=True)

    def list_locations(self, active_only: bool = False) -> List[DistributionLocation]:
        with self._lock:
            locs = list(self._locations.values())
            if active_only:
                locs = [l for l in locs if l.active]
            return [l.model_copy(deep=True) for l in locs]

    def get_location(self, location_id: str) -> DistributionLocation:
        with self._lock:
            loc = self._locations.get(location_id)
            if not loc:
                raise DistributionError(f"Distribution location '{location_id}' not found", status_code=404)
            return loc.model_copy(deep=True)

    # ── Schedules ──────────────────────────────────────────────────────────

    def create_schedule(self, req: DistributionScheduleCreate) -> DistributionSchedule:
        with self._lock:
            if req.location_id not in self._locations:
                raise DistributionError(f"Distribution location '{req.location_id}' not found", status_code=404)
            sched = DistributionSchedule(
                id=f"sched-{uuid.uuid4().hex[:10]}",
                location_id=req.location_id,
                name=req.name.strip(),
                day_of_week=req.day_of_week.strip(),
                start_time=req.start_time.strip(),
                end_time=req.end_time.strip(),
                recurrence=req.recurrence.strip(),
                active=req.active,
                created_at=self._now(),
            )
            self._schedules[sched.id] = sched
            return sched.model_copy(deep=True)

    def list_schedules(self, location_id: Optional[str] = None) -> List[DistributionSchedule]:
        with self._lock:
            items = list(self._schedules.values())
            if location_id:
                items = [s for s in items if s.location_id == location_id]
            return [s.model_copy(deep=True) for s in items]

    # ── Events ─────────────────────────────────────────────────────────────

    def create_event(self, req: DistributionEventCreate) -> DistributionEvent:
        with self._lock:
            if req.location_id not in self._locations:
                raise DistributionError(f"Distribution location '{req.location_id}' not found", status_code=404)
            if req.schedule_id and req.schedule_id not in self._schedules:
                raise DistributionError(f"Distribution schedule '{req.schedule_id}' not found", status_code=404)
            ev = DistributionEvent(
                id=f"evt-{uuid.uuid4().hex[:10]}",
                name=req.name.strip(),
                location_id=req.location_id,
                schedule_id=req.schedule_id,
                event_date=req.event_date,
                target_households=req.target_households,
                status=EventStatus.SCHEDULED,
                notes=req.notes,
                created_at=self._now(),
            )
            self._events[ev.id] = ev
            return ev.model_copy(deep=True)

    def list_events(self, status: Optional[EventStatus] = None) -> List[DistributionEvent]:
        with self._lock:
            items = list(self._events.values())
            if status:
                items = [e for e in items if e.status == status]
            return [e.model_copy(deep=True) for e in items]

    def get_event(self, event_id: str) -> DistributionEvent:
        with self._lock:
            ev = self._events.get(event_id)
            if not ev:
                raise DistributionError(f"Distribution event '{event_id}' not found", status_code=404)
            return ev.model_copy(deep=True)

    # ── Approved Distribution Rules ────────────────────────────────────────

    def create_rule(self, req: DistributionRuleCreate) -> DistributionRule:
        with self._lock:
            if not req.sku and not req.category:
                raise DistributionError("Distribution rule must specify either 'sku' or 'category'", status_code=422)
            rule = DistributionRule(
                id=f"rule-{uuid.uuid4().hex[:10]}",
                name=req.name.strip(),
                sku=req.sku.strip().upper() if req.sku else None,
                category=req.category,
                base_quantity=round(req.base_quantity, 6),
                per_member_quantity=round(req.per_member_quantity, 6),
                max_quantity_per_household=round(req.max_quantity_per_household, 6),
                active=req.active,
                approved_by=req.approved_by.strip(),
                created_at=self._now(),
            )
            self._rules[rule.id] = rule
            return rule.model_copy(deep=True)

    def list_rules(self, active_only: bool = True) -> List[DistributionRule]:
        with self._lock:
            rules = list(self._rules.values())
            if active_only:
                rules = [r for r in rules if r.active]
            return [r.model_copy(deep=True) for r in rules]

    def _find_applicable_rule(self, sku: str, category: ItemCategory) -> Optional[DistributionRule]:
        sku_upper = sku.strip().upper()
        # Prefer SKU-specific active rule over category rule
        for rule in self._rules.values():
            if rule.active and rule.sku and rule.sku == sku_upper:
                return rule
        for rule in self._rules.values():
            if rule.active and rule.sku is None and rule.category == category:
                return rule
        return None

    def _compute_quantity(
        self,
        sku: str,
        category: ItemCategory,
        household_size: int,
        explicit_qty: Optional[float],
        base_qty: Optional[float],
        per_member_qty: Optional[float],
    ) -> Tuple[float, Optional[str]]:
        rule = self._find_applicable_rule(sku, category)
        if explicit_qty is not None:
            raw_qty = explicit_qty
        elif base_qty is not None or per_member_qty is not None:
            raw_qty = (base_qty or 0.0) + (per_member_qty or 0.0) * household_size
        elif rule is not None:
            raw_qty = rule.base_quantity + rule.per_member_quantity * household_size
        else:
            raw_qty = float(household_size)

        raw_qty = round(max(0.0, raw_qty), 6)
        if rule is not None:
            capped = round(min(raw_qty, rule.max_quantity_per_household), 6)
            return capped, rule.id
        return raw_qty, None

    # ── Package Templates ──────────────────────────────────────────────────

    def create_template(self, req: PackageTemplateCreate) -> PackageTemplate:
        with self._lock:
            normalized_items = []
            for it in req.items:
                normalized_items.append(
                    it.model_copy(
                        update={
                            "sku": it.sku.strip().upper(),
                            "substitute_skus": [s.strip().upper() for s in it.substitute_skus if s.strip()],
                        }
                    )
                )
            tpl = PackageTemplate(
                id=f"tpl-{uuid.uuid4().hex[:10]}",
                name=req.name.strip(),
                description=req.description,
                items=normalized_items,
                active=req.active,
                created_at=self._now(),
            )
            self._templates[tpl.id] = tpl
            return tpl.model_copy(deep=True)

    def list_templates(self, active_only: bool = True) -> List[PackageTemplate]:
        with self._lock:
            items = list(self._templates.values())
            if active_only:
                items = [t for t in items if t.active]
            return [t.model_copy(deep=True) for t in items]

    def get_template(self, template_id: str) -> PackageTemplate:
        with self._lock:
            tpl = self._templates.get(template_id)
            if not tpl:
                raise DistributionError(f"Package template '{template_id}' not found", status_code=404)
            return tpl.model_copy(deep=True)

    # ── Inventory Availability Helpers ─────────────────────────────────────

    def _get_fefo_available_qty(self, sku: str, as_of: date) -> float:
        lots = self._inventory.get_fefo_eligible(sku=sku, as_of_date=as_of)
        return round(sum(lot.quantity_available for lot in lots), 6)

    def _resolve_requested_items(
        self,
        template_id: Optional[str],
        custom_items: List[PackageItemRequest],
    ) -> List[PackageItemRequest]:
        resolved: List[PackageItemRequest] = []
        if template_id:
            tpl = self._templates.get(template_id)
            if not tpl:
                raise DistributionError(f"Package template '{template_id}' not found", status_code=404)
            for ti in tpl.items:
                resolved.append(
                    PackageItemRequest(
                        sku=ti.sku,
                        item_name=ti.item_name,
                        category=ti.category,
                        base_quantity=ti.base_quantity,
                        per_member_quantity=ti.per_member_quantity,
                        allow_substitution=ti.allow_substitution,
                        substitute_skus=list(ti.substitute_skus),
                    )
                )
        for ci in custom_items:
            resolved.append(
                ci.model_copy(
                    update={
                        "sku": ci.sku.strip().upper(),
                        "substitute_skus": [s.strip().upper() for s in ci.substitute_skus if s.strip()],
                    }
                )
            )
        if not resolved:
            raise DistributionError("At least one item or a valid template_id is required", status_code=422)
        return resolved

    def check_availability(self, req: AvailabilityCheckRequest) -> AvailabilityCheckResponse:
        with self._lock:
            as_of = req.as_of_date or date.today()
            items = self._resolve_requested_items(req.template_id, req.items)
            results: List[AvailabilityLineResult] = []
            for item in items:
                cat = item.category or ItemCategory.OTHER
                requested_qty, rule_id = self._compute_quantity(
                    sku=item.sku,
                    category=cat,
                    household_size=req.household_size,
                    explicit_qty=item.quantity,
                    base_qty=item.base_quantity,
                    per_member_qty=item.per_member_quantity,
                )
                avail = self._get_fefo_available_qty(item.sku, as_of)
                shortage = round(max(0.0, requested_qty - avail), 6)
                results.append(
                    AvailabilityLineResult(
                        sku=item.sku,
                        requested_quantity=requested_qty,
                        available_quantity=avail,
                        shortage_quantity=shortage,
                        can_fulfill=shortage <= 1e-9,
                        rule_applied_id=rule_id,
                    )
                )
            return AvailabilityCheckResponse(
                household_size=req.household_size,
                all_available=all(r.can_fulfill for r in results),
                lines=results,
            )

    # ── Package Preparation, Substitution, Completion, Cancellation ────────

    def prepare_package(self, req: PackagePrepareRequest) -> DistributionPackage:
        with self._lock:
            ev = self._events.get(req.event_id)
            if not ev:
                raise DistributionError(f"Distribution event '{req.event_id}' not found", status_code=404)
            if ev.status == EventStatus.CANCELLED:
                raise DistributionError(f"Cannot prepare package for cancelled event '{req.event_id}'", status_code=409)

            as_of = req.as_of_date or date.today()
            items = self._resolve_requested_items(req.template_id, req.items)
            pkg_id = f"pkg-{uuid.uuid4().hex[:10]}"

            lines: List[PackageItemLine] = []
            created_reservations: List[str] = []

            try:
                for item in items:
                    cat = item.category or ItemCategory.OTHER
                    requested_qty, rule_id = self._compute_quantity(
                        sku=item.sku,
                        category=cat,
                        household_size=req.household_size,
                        explicit_qty=item.quantity,
                        base_qty=item.base_quantity,
                        per_member_qty=item.per_member_quantity,
                    )
                    if requested_qty <= 0:
                        continue

                    avail = self._get_fefo_available_qty(item.sku, as_of)
                    selected_sku = item.sku
                    substituted = False
                    sub_reason: Optional[str] = None

                    # Auto-substitute if primary SKU has insufficient stock and substitution is allowed
                    if avail + 1e-9 < requested_qty and req.auto_substitute and item.allow_substitution and item.substitute_skus:
                        for sub_sku in item.substitute_skus:
                            sub_avail = self._get_fefo_available_qty(sub_sku, as_of)
                            if sub_avail >= requested_qty - 1e-9 or sub_avail > avail:
                                selected_sku = sub_sku
                                avail = sub_avail
                                substituted = True
                                sub_reason = f"Auto-substituted {item.sku} with {sub_sku} due to shortage"
                                break

                    if avail + 1e-9 < requested_qty and not req.allow_partial:
                        raise DistributionError(
                            f"Insufficient FEFO-eligible inventory for SKU '{selected_sku}': "
                            f"requested {requested_qty}, available {avail}",
                            status_code=409,
                        )

                    reserve_qty = round(min(requested_qty, avail), 6)
                    shortage_qty = round(max(0.0, requested_qty - reserve_qty), 6)
                    reservation_id: Optional[str] = None

                    if reserve_qty > 0:
                        res = self._inventory.create_reservation(
                            ReservationRequest(
                                sku=selected_sku,
                                quantity=reserve_qty,
                                reference_id=pkg_id,
                                actor=req.actor,
                                as_of_date=as_of,
                            )
                        )
                        reservation_id = res.id
                        created_reservations.append(res.id)

                    if reserve_qty <= 0:
                        line_status = LineFulfillmentStatus.SHORTAGE
                    elif substituted and shortage_qty <= 1e-9:
                        line_status = LineFulfillmentStatus.SUBSTITUTED
                    elif shortage_qty > 1e-9:
                        line_status = LineFulfillmentStatus.PARTIAL
                    else:
                        line_status = LineFulfillmentStatus.FULFILLED

                    lines.append(
                        PackageItemLine(
                            line_id=f"line-{uuid.uuid4().hex[:8]}",
                            requested_sku=item.sku,
                            selected_sku=selected_sku,
                            item_name=item.item_name or selected_sku,
                            category=cat,
                            requested_quantity=requested_qty,
                            allocated_quantity=reserve_qty,
                            shortage_quantity=shortage_qty,
                            status=line_status,
                            reservation_id=reservation_id,
                            substituted=substituted,
                            substitution_reason=sub_reason,
                            rule_applied_id=rule_id,
                        )
                    )
            except Exception:
                # Roll back any reservations created before the failure
                for res_id in created_reservations:
                    try:
                        self._inventory.release_reservation(res_id, actor=req.actor, reason="Package prepare rollback")
                    except Exception:
                        pass
                raise

            pkg = DistributionPackage(
                id=pkg_id,
                event_id=req.event_id,
                household_id=req.household_id.strip(),
                household_size=req.household_size,
                template_id=req.template_id,
                status=PackageStatus.PREPARED,
                lines=lines,
                has_shortages=any(line.shortage_quantity > 1e-9 for line in lines),
                created_by=req.actor,
                created_at=self._now(),
                notes=req.notes,
            )
            self._packages[pkg.id] = pkg
            if ev.status == EventStatus.SCHEDULED:
                ev.status = EventStatus.IN_PROGRESS
            return pkg.model_copy(deep=True)

    def get_package(self, package_id: str) -> DistributionPackage:
        with self._lock:
            pkg = self._packages.get(package_id)
            if not pkg:
                raise DistributionError(f"Distribution package '{package_id}' not found", status_code=404)
            return pkg.model_copy(deep=True)

    def list_packages(
        self,
        event_id: Optional[str] = None,
        household_id: Optional[str] = None,
        status: Optional[PackageStatus] = None,
    ) -> List[DistributionPackage]:
        with self._lock:
            pkgs = list(self._packages.values())
            if event_id:
                pkgs = [p for p in pkgs if p.event_id == event_id]
            if household_id:
                pkgs = [p for p in pkgs if p.household_id == household_id]
            if status:
                pkgs = [p for p in pkgs if p.status == status]
            return [p.model_copy(deep=True) for p in pkgs]

    def substitute_line(
        self,
        package_id: str,
        line_id: str,
        req: SubstitutionRequest,
    ) -> DistributionPackage:
        with self._lock:
            pkg = self._packages.get(package_id)
            if not pkg:
                raise DistributionError(f"Distribution package '{package_id}' not found", status_code=404)
            if pkg.status != PackageStatus.PREPARED:
                raise DistributionError(
                    f"Cannot substitute line on package '{package_id}' with status '{pkg.status.value}'",
                    status_code=409,
                )

            target_line = next((l for l in pkg.lines if l.line_id == line_id), None)
            if not target_line:
                raise DistributionError(f"Line '{line_id}' not found in package '{package_id}'", status_code=404)

            sub_sku = req.substitute_sku.strip().upper()
            desired_qty = round(req.quantity if req.quantity is not None else target_line.requested_quantity, 6)
            as_of = req.as_of_date or date.today()
            avail = self._get_fefo_available_qty(sub_sku, as_of)
            if avail + 1e-9 < desired_qty:
                raise DistributionError(
                    f"Insufficient FEFO-eligible stock for substitute SKU '{sub_sku}': "
                    f"requested {desired_qty}, available {avail}",
                    status_code=409,
                )

            # Reserve new substitute SKU first; then release old reservation
            new_res = self._inventory.create_reservation(
                ReservationRequest(
                    sku=sub_sku,
                    quantity=desired_qty,
                    reference_id=pkg.id,
                    actor=req.actor,
                    as_of_date=as_of,
                )
            )
            if target_line.reservation_id:
                try:
                    self._inventory.release_reservation(
                        target_line.reservation_id,
                        actor=req.actor,
                        reason=f"Substituted with {sub_sku}: {req.reason}",
                    )
                except InventoryError:
                    pass

            target_line.selected_sku = sub_sku
            target_line.allocated_quantity = desired_qty
            target_line.shortage_quantity = round(max(0.0, target_line.requested_quantity - desired_qty), 6)
            target_line.reservation_id = new_res.id
            target_line.substituted = True
            target_line.substitution_reason = req.reason
            target_line.status = (
                LineFulfillmentStatus.SUBSTITUTED
                if target_line.shortage_quantity <= 1e-9
                else LineFulfillmentStatus.PARTIAL
            )
            pkg.has_shortages = any(l.shortage_quantity > 1e-9 for l in pkg.lines)
            return pkg.model_copy(deep=True)

    def complete_package(self, package_id: str, req: CompletePackageRequest) -> DistributionPackage:
        with self._lock:
            pkg = self._packages.get(package_id)
            if not pkg:
                raise DistributionError(f"Distribution package '{package_id}' not found", status_code=404)
            if pkg.status != PackageStatus.PREPARED:
                raise DistributionError(
                    f"Package '{package_id}' cannot be completed from status '{pkg.status.value}'",
                    status_code=409,
                )

            # Deduct inventory via FEFO reservation allocation; rejects if any lot was quarantined/recalled
            for line in pkg.lines:
                if line.reservation_id and line.allocated_quantity > 0:
                    try:
                        alloc = self._inventory.allocate_from_reservation(line.reservation_id, actor=req.actor)
                        line.allocation_id = alloc.id
                    except InventoryError as exc:
                        raise DistributionError(exc.message, status_code=exc.status_code) from exc

            pkg.has_shortages = any(l.shortage_quantity > 1e-9 for l in pkg.lines)
            pkg.status = PackageStatus.PARTIALLY_COMPLETED if pkg.has_shortages else PackageStatus.COMPLETED
            pkg.completed_by = req.actor
            pkg.completed_at = self._now()
            if req.notes:
                pkg.notes = req.notes
            return pkg.model_copy(deep=True)

    def cancel_package(self, package_id: str, req: CancelPackageRequest) -> DistributionPackage:
        with self._lock:
            pkg = self._packages.get(package_id)
            if not pkg:
                raise DistributionError(f"Distribution package '{package_id}' not found", status_code=404)
            if pkg.status != PackageStatus.PREPARED:
                raise DistributionError(
                    f"Package '{package_id}' cannot be cancelled from status '{pkg.status.value}'",
                    status_code=409,
                )

            for line in pkg.lines:
                if line.reservation_id:
                    try:
                        self._inventory.release_reservation(
                            line.reservation_id,
                            actor=req.actor,
                            reason=f"Package {pkg.id} cancelled: {req.reason}",
                        )
                    except InventoryError:
                        pass
                    line.reservation_id = None
                    line.allocated_quantity = 0.0

            pkg.status = PackageStatus.CANCELLED
            pkg.cancelled_by = req.actor
            pkg.cancelled_at = self._now()
            pkg.cancellation_reason = req.reason
            return pkg.model_copy(deep=True)

    # ── Event Reconciliation ───────────────────────────────────────────────

    def reconcile_event(self, event_id: str, req: EventReconciliationRequest) -> EventReconciliationReport:
        with self._lock:
            ev = self._events.get(event_id)
            if not ev:
                raise DistributionError(f"Distribution event '{event_id}' not found", status_code=404)

            pkgs = [p for p in self._packages.values() if p.event_id == event_id]
            prepared = sum(1 for p in pkgs if p.status == PackageStatus.PREPARED)
            completed = sum(1 for p in pkgs if p.status == PackageStatus.COMPLETED)
            partial = sum(1 for p in pkgs if p.status == PackageStatus.PARTIALLY_COMPLETED)
            cancelled = sum(1 for p in pkgs if p.status == PackageStatus.CANCELLED)

            served_households = {
                p.household_id
                for p in pkgs
                if p.status in (PackageStatus.COMPLETED, PackageStatus.PARTIALLY_COMPLETED)
            }

            sku_totals: Dict[str, Dict[str, float]] = {}
            total_subs = 0
            for p in pkgs:
                if p.status == PackageStatus.CANCELLED:
                    continue
                for line in p.lines:
                    if line.substituted:
                        total_subs += 1
                    bucket = sku_totals.setdefault(
                        line.selected_sku,
                        {"requested": 0.0, "allocated": 0.0, "shortage": 0.0},
                    )
                    bucket["requested"] = round(bucket["requested"] + line.requested_quantity, 6)
                    bucket["allocated"] = round(bucket["allocated"] + line.allocated_quantity, 6)
                    bucket["shortage"] = round(bucket["shortage"] + line.shortage_quantity, 6)

            sku_summaries = [
                ReconciliationSkuSummary(
                    sku=sku,
                    total_requested=vals["requested"],
                    total_allocated=vals["allocated"],
                    total_shortage=vals["shortage"],
                )
                for sku, vals in sorted(sku_totals.items())
            ]

            report = EventReconciliationReport(
                id=f"recon-{uuid.uuid4().hex[:10]}",
                event_id=event_id,
                total_packages=len(pkgs),
                prepared_packages=prepared,
                completed_packages=completed,
                partially_completed_packages=partial,
                cancelled_packages=cancelled,
                total_households_served=len(served_households),
                total_substitutions=total_subs,
                sku_summaries=sku_summaries,
                reconciled_by=req.actor,
                reconciled_at=self._now(),
                notes=req.notes,
            )
            self._reconciliations[event_id] = report
            if prepared == 0 and ev.status != EventStatus.CANCELLED:
                ev.status = EventStatus.COMPLETED
            return report.model_copy(deep=True)

    def get_reconciliation(self, event_id: str) -> EventReconciliationReport:
        with self._lock:
            report = self._reconciliations.get(event_id)
            if not report:
                raise DistributionError(f"No reconciliation report found for event '{event_id}'", status_code=404)
            return report.model_copy(deep=True)


distribution_service = DistributionService(inventory_service)
