"""Distribution and fulfillment engine for Harborlight Big Bear (PR 1.9 — 6.6).

Implements:
- Configurable distribution sessions, appointment windows, capacity enforcement,
  cancellations, rescheduling, and walk-in check-in.
- Expected household roster and staff operational views.
- Approved package templates, household-size suggestions, and staff-controlled
  substitutions/edits.
- Atomic, thread-safe stock reservation, release, and exact reconciliation.
- Full and partial fulfillment, unmet need, follow-up tracking, no-show handling,
  and idempotent completion preventing duplicate distributions or double stock decrement.
- Printable/paper fallback session manifests.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import threading
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SessionStatus(str, Enum):
    OPEN = "open"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class AppointmentStatus(str, Enum):
    SCHEDULED = "scheduled"
    CHECKED_IN = "checked_in"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


ACTIVE_CAPACITY_STATUSES = {
    AppointmentStatus.SCHEDULED,
    AppointmentStatus.CHECKED_IN,
    AppointmentStatus.IN_PROGRESS,
    AppointmentStatus.COMPLETED,
    AppointmentStatus.PARTIAL,
}

FINAL_FULFILLMENT_STATUSES = {
    AppointmentStatus.COMPLETED,
    AppointmentStatus.PARTIAL,
}


class StockItem(BaseModel):
    sku: str
    name: str
    unit: str = "unit"
    on_hand: int = Field(ge=0)
    reserved: int = Field(default=0, ge=0)

    @property
    def available(self) -> int:
        return self.on_hand - self.reserved

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "name": self.name,
            "unit": self.unit,
            "on_hand": self.on_hand,
            "reserved": self.reserved,
            "available": self.available,
        }


class StockUpsertRequest(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    unit: str = Field(default="unit", min_length=1, max_length=32)
    on_hand: int = Field(ge=0)


class TemplateItem(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    quantity: int = Field(gt=0)
    unit: str = Field(default="unit", min_length=1, max_length=32)


class PackageTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    min_household_size: int = Field(default=1, ge=1)
    max_household_size: int = Field(default=10, ge=1)
    approved: bool = True
    items: list[TemplateItem] = Field(min_length=1)


class PackageTemplate(PackageTemplateCreate):
    template_id: str
    created_at: str


class DistributionSessionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    date: str = Field(min_length=4, max_length=32)
    window_start: str = Field(min_length=3, max_length=32)
    window_end: str = Field(min_length=3, max_length=32)
    capacity: int = Field(gt=0)
    allow_walk_ins: bool = True
    location: str = Field(default="Big Bear Main Pantry", min_length=1, max_length=120)


class DistributionSession(DistributionSessionCreate):
    session_id: str
    status: SessionStatus = SessionStatus.OPEN
    created_at: str


class AllocationLine(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=120)
    quantity: int = Field(gt=0)
    unit: str = Field(default="unit", max_length=32)
    substituted_from_sku: str | None = None
    substitution_reason: str | None = None


class AppointmentCreate(BaseModel):
    session_id: str
    household_id: str = Field(min_length=1, max_length=64)
    household_name: str = Field(min_length=1, max_length=120)
    household_size: int = Field(default=1, ge=1)
    window_start: str | None = None
    window_end: str | None = None
    notes: str = ""


class WalkInCreate(BaseModel):
    session_id: str
    household_id: str = Field(min_length=1, max_length=64)
    household_name: str = Field(min_length=1, max_length=120)
    household_size: int = Field(default=1, ge=1)
    staff_actor: str = Field(default="staff", min_length=1, max_length=64)
    notes: str = ""


class RescheduleRequest(BaseModel):
    new_session_id: str
    window_start: str | None = None
    window_end: str | None = None
    staff_actor: str = Field(default="staff", min_length=1, max_length=64)
    reason: str = ""


class AllocateRequest(BaseModel):
    items: list[AllocationLine] = Field(min_length=1)
    template_id: str | None = None
    staff_actor: str = Field(default="staff", min_length=1, max_length=64)


class SubstituteRequest(BaseModel):
    original_sku: str = Field(min_length=1, max_length=64)
    replacement_sku: str = Field(min_length=1, max_length=64)
    quantity: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=240)
    staff_actor: str = Field(default="staff", min_length=1, max_length=64)


class DistributedLine(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    quantity_distributed: int = Field(ge=0)
    unit: str = Field(default="unit", max_length=32)


class UnmetNeed(BaseModel):
    sku: str | None = None
    item_name: str = Field(min_length=1, max_length=120)
    quantity_unmet: int = Field(gt=0)
    reason: str = ""


class FulfillmentRequest(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=128)
    staff_actor: str = Field(default="staff", min_length=1, max_length=64)
    actual_items: list[DistributedLine] = Field(default_factory=list)
    unmet_needs: list[UnmetNeed] = Field(default_factory=list)
    follow_up_required: bool = False
    follow_up_notes: str = ""


class FulfillmentRecord(BaseModel):
    fulfillment_id: str
    appointment_id: str
    session_id: str
    household_id: str
    idempotency_key: str
    status: AppointmentStatus
    actual_items: list[DistributedLine]
    unmet_needs: list[UnmetNeed]
    follow_up_required: bool
    follow_up_notes: str
    staff_actor: str
    completed_at: str


class Appointment(BaseModel):
    appointment_id: str
    session_id: str
    household_id: str
    household_name: str
    household_size: int
    window_start: str
    window_end: str
    is_walk_in: bool = False
    status: AppointmentStatus = AppointmentStatus.SCHEDULED
    template_id: str | None = None
    allocated_items: list[AllocationLine] = Field(default_factory=list)
    reserved_quantities: dict[str, int] = Field(default_factory=dict)
    fulfillment: FulfillmentRecord | None = None
    notes: str = ""
    created_at: str
    updated_at: str
    history: list[dict[str, Any]] = Field(default_factory=list)


class DistributionError(ValueError):
    """Domain error with an HTTP-friendly status code."""

    def __init__(self, message: str, status_code: int = 400, detail: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail if detail is not None else message


class DistributionService:
    """Thread-safe in-memory distribution & fulfillment service."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stock: dict[str, StockItem] = {}
        self._templates: dict[str, PackageTemplate] = {}
        self._sessions: dict[str, DistributionSession] = {}
        self._appointments: dict[str, Appointment] = {}
        self._fulfillments_by_key: dict[str, FulfillmentRecord] = {}
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        """Seed fictional Big Bear pantry stock, templates, and a sample session."""
        defaults = [
            StockUpsertRequest(sku="STAPLES-RICE", name="Long Grain Rice (2 lb)", unit="bag", on_hand=40),
            StockUpsertRequest(sku="PROTEIN-BEANS", name="Black Beans (15 oz)", unit="can", on_hand=60),
            StockUpsertRequest(sku="PRODUCE-BOX", name="Fresh Produce Box", unit="box", on_hand=25),
            StockUpsertRequest(sku="DAIRY-MILK", name="Shelf-Stable Milk", unit="carton", on_hand=30),
        ]
        for item in defaults:
            self.upsert_stock(item)

        self.create_template(
            PackageTemplateCreate(
                name="Standard Household Box (1-3)",
                min_household_size=1,
                max_household_size=3,
                approved=True,
                items=[
                    TemplateItem(sku="STAPLES-RICE", name="Long Grain Rice (2 lb)", quantity=1, unit="bag"),
                    TemplateItem(sku="PROTEIN-BEANS", name="Black Beans (15 oz)", quantity=2, unit="can"),
                    TemplateItem(sku="PRODUCE-BOX", name="Fresh Produce Box", quantity=1, unit="box"),
                ],
            )
        )
        self.create_template(
            PackageTemplateCreate(
                name="Family Household Box (4+)",
                min_household_size=4,
                max_household_size=12,
                approved=True,
                items=[
                    TemplateItem(sku="STAPLES-RICE", name="Long Grain Rice (2 lb)", quantity=2, unit="bag"),
                    TemplateItem(sku="PROTEIN-BEANS", name="Black Beans (15 oz)", quantity=4, unit="can"),
                    TemplateItem(sku="PRODUCE-BOX", name="Fresh Produce Box", quantity=1, unit="box"),
                    TemplateItem(sku="DAIRY-MILK", name="Shelf-Stable Milk", quantity=2, unit="carton"),
                ],
            )
        )

    # ------------------------------------------------------------------
    # Stock management
    # ------------------------------------------------------------------
    def upsert_stock(self, payload: StockUpsertRequest) -> dict[str, Any]:
        with self._lock:
            existing = self._stock.get(payload.sku)
            if existing is not None:
                if payload.on_hand < existing.reserved:
                    raise DistributionError(
                        f"Cannot set on_hand ({payload.on_hand}) below reserved ({existing.reserved}) for {payload.sku}.",
                        status_code=409,
                    )
                existing.name = payload.name
                existing.unit = payload.unit
                existing.on_hand = payload.on_hand
                return existing.to_dict()
            item = StockItem(
                sku=payload.sku,
                name=payload.name,
                unit=payload.unit,
                on_hand=payload.on_hand,
                reserved=0,
            )
            self._stock[payload.sku] = item
            return item.to_dict()

    def list_stock(self) -> list[dict[str, Any]]:
        with self._lock:
            return [item.to_dict() for item in self._stock.values()]

    def get_stock(self, sku: str) -> dict[str, Any]:
        with self._lock:
            item = self._stock.get(sku)
            if item is None:
                raise DistributionError(f"Stock SKU '{sku}' not found.", status_code=404)
            return item.to_dict()

    # ------------------------------------------------------------------
    # Package templates & suggestions
    # ------------------------------------------------------------------
    def create_template(self, payload: PackageTemplateCreate) -> PackageTemplate:
        if payload.max_household_size < payload.min_household_size:
            raise DistributionError("max_household_size must be >= min_household_size.", status_code=400)
        with self._lock:
            tpl = PackageTemplate(
                template_id=f"tpl-{uuid4().hex[:8]}",
                created_at=_utc_now(),
                **payload.model_dump(),
            )
            self._templates[tpl.template_id] = tpl
            return tpl

    def list_templates(self, approved_only: bool = False) -> list[PackageTemplate]:
        with self._lock:
            templates = list(self._templates.values())
            if approved_only:
                templates = [t for t in templates if t.approved]
            return templates

    def suggest_templates(self, household_size: int) -> list[dict[str, Any]]:
        if household_size < 1:
            raise DistributionError("household_size must be >= 1.", status_code=400)
        with self._lock:
            suggestions: list[dict[str, Any]] = []
            for tpl in self._templates.values():
                if not tpl.approved:
                    continue
                if tpl.min_household_size <= household_size <= tpl.max_household_size:
                    unavailable: list[dict[str, Any]] = []
                    for item in tpl.items:
                        stock = self._stock.get(item.sku)
                        avail = stock.available if stock else 0
                        if avail < item.quantity:
                            unavailable.append(
                                {
                                    "sku": item.sku,
                                    "requested": item.quantity,
                                    "available": avail,
                                }
                            )
                    suggestions.append(
                        {
                            "template": tpl.model_dump(),
                            "can_fully_allocate": len(unavailable) == 0,
                            "unavailable_items": unavailable,
                        }
                    )
            return suggestions

    # ------------------------------------------------------------------
    # Distribution sessions
    # ------------------------------------------------------------------
    def create_session(self, payload: DistributionSessionCreate) -> DistributionSession:
        with self._lock:
            session = DistributionSession(
                session_id=f"sess-{uuid4().hex[:8]}",
                created_at=_utc_now(),
                **payload.model_dump(),
            )
            self._sessions[session.session_id] = session
            return session

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._session_summary(s) for s in self._sessions.values()]

    def get_session(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise DistributionError(f"Distribution session '{session_id}' not found.", status_code=404)
            return self._session_summary(session)

    def _active_count_for_session(self, session_id: str) -> int:
        return sum(
            1
            for appt in self._appointments.values()
            if appt.session_id == session_id and appt.status in ACTIVE_CAPACITY_STATUSES
        )

    def _session_summary(self, session: DistributionSession) -> dict[str, Any]:
        booked = self._active_count_for_session(session.session_id)
        data = session.model_dump()
        data["booked_count"] = booked
        data["remaining_capacity"] = max(0, session.capacity - booked)
        return data

    # ------------------------------------------------------------------
    # Appointments, walk-ins, check-in, reschedule, cancel, no-show
    # ------------------------------------------------------------------
    def create_appointment(self, payload: AppointmentCreate) -> Appointment:
        with self._lock:
            session = self._sessions.get(payload.session_id)
            if session is None:
                raise DistributionError(f"Distribution session '{payload.session_id}' not found.", status_code=404)
            if session.status != SessionStatus.OPEN:
                raise DistributionError("Distribution session is not open for scheduling.", status_code=409)
            if self._active_count_for_session(session.session_id) >= session.capacity:
                raise DistributionError(
                    f"Session '{session.session_id}' is at full capacity ({session.capacity}).",
                    status_code=409,
                )
            now = _utc_now()
            appt = Appointment(
                appointment_id=f"appt-{uuid4().hex[:8]}",
                session_id=session.session_id,
                household_id=payload.household_id,
                household_name=payload.household_name,
                household_size=payload.household_size,
                window_start=payload.window_start or session.window_start,
                window_end=payload.window_end or session.window_end,
                is_walk_in=False,
                status=AppointmentStatus.SCHEDULED,
                notes=payload.notes,
                created_at=now,
                updated_at=now,
                history=[{"event": "scheduled", "at": now, "session_id": session.session_id}],
            )
            self._appointments[appt.appointment_id] = appt
            return appt

    def check_in_walk_in(self, payload: WalkInCreate) -> Appointment:
        with self._lock:
            session = self._sessions.get(payload.session_id)
            if session is None:
                raise DistributionError(f"Distribution session '{payload.session_id}' not found.", status_code=404)
            if session.status != SessionStatus.OPEN:
                raise DistributionError("Distribution session is not open.", status_code=409)
            if not session.allow_walk_ins:
                raise DistributionError("Walk-ins are not enabled for this session.", status_code=409)
            if self._active_count_for_session(session.session_id) >= session.capacity:
                raise DistributionError(
                    f"Session '{session.session_id}' is at full capacity ({session.capacity}).",
                    status_code=409,
                )
            now = _utc_now()
            appt = Appointment(
                appointment_id=f"appt-{uuid4().hex[:8]}",
                session_id=session.session_id,
                household_id=payload.household_id,
                household_name=payload.household_name,
                household_size=payload.household_size,
                window_start=session.window_start,
                window_end=session.window_end,
                is_walk_in=True,
                status=AppointmentStatus.CHECKED_IN,
                notes=payload.notes,
                created_at=now,
                updated_at=now,
                history=[
                    {
                        "event": "walk_in_checked_in",
                        "at": now,
                        "actor": payload.staff_actor,
                        "session_id": session.session_id,
                    }
                ],
            )
            self._appointments[appt.appointment_id] = appt
            return appt

    def get_appointment(self, appointment_id: str) -> Appointment:
        with self._lock:
            appt = self._appointments.get(appointment_id)
            if appt is None:
                raise DistributionError(f"Appointment '{appointment_id}' not found.", status_code=404)
            return appt

    def check_in_appointment(self, appointment_id: str, staff_actor: str = "staff") -> Appointment:
        with self._lock:
            appt = self.get_appointment(appointment_id)
            if appt.status not in {AppointmentStatus.SCHEDULED, AppointmentStatus.CHECKED_IN}:
                raise DistributionError(
                    f"Cannot check in appointment in status '{appt.status.value}'.",
                    status_code=409,
                )
            now = _utc_now()
            appt.status = AppointmentStatus.CHECKED_IN
            appt.updated_at = now
            appt.history.append({"event": "checked_in", "at": now, "actor": staff_actor})
            return appt

    def reschedule_appointment(self, appointment_id: str, payload: RescheduleRequest) -> Appointment:
        with self._lock:
            appt = self.get_appointment(appointment_id)
            if appt.status in FINAL_FULFILLMENT_STATUSES:
                raise DistributionError("Cannot reschedule an already fulfilled appointment.", status_code=409)
            target_session = self._sessions.get(payload.new_session_id)
            if target_session is None:
                raise DistributionError(f"Target session '{payload.new_session_id}' not found.", status_code=404)
            if target_session.status != SessionStatus.OPEN:
                raise DistributionError("Target session is not open.", status_code=409)
            if target_session.session_id != appt.session_id:
                if self._active_count_for_session(target_session.session_id) >= target_session.capacity:
                    raise DistributionError(
                        f"Target session '{target_session.session_id}' is at full capacity.",
                        status_code=409,
                    )
            now = _utc_now()
            old_session_id = appt.session_id
            appt.session_id = target_session.session_id
            appt.window_start = payload.window_start or target_session.window_start
            appt.window_end = payload.window_end or target_session.window_end
            appt.status = AppointmentStatus.SCHEDULED
            appt.updated_at = now
            appt.history.append(
                {
                    "event": "rescheduled",
                    "at": now,
                    "actor": payload.staff_actor,
                    "from_session_id": old_session_id,
                    "to_session_id": target_session.session_id,
                    "reason": payload.reason,
                }
            )
            return appt

    def _release_reservations_unlocked(self, appt: Appointment) -> dict[str, int]:
        released: dict[str, int] = {}
        for sku, qty in list(appt.reserved_quantities.items()):
            stock = self._stock.get(sku)
            if stock is not None and qty > 0:
                stock.reserved = max(0, stock.reserved - qty)
                released[sku] = qty
        appt.reserved_quantities = {}
        return released

    def cancel_appointment(
        self,
        appointment_id: str,
        staff_actor: str = "staff",
        reason: str = "",
    ) -> Appointment:
        with self._lock:
            appt = self.get_appointment(appointment_id)
            if appt.status in FINAL_FULFILLMENT_STATUSES:
                raise DistributionError("Cannot cancel an already fulfilled appointment.", status_code=409)
            released = self._release_reservations_unlocked(appt)
            now = _utc_now()
            appt.status = AppointmentStatus.CANCELLED
            appt.updated_at = now
            appt.history.append(
                {
                    "event": "cancelled",
                    "at": now,
                    "actor": staff_actor,
                    "reason": reason,
                    "released_stock": released,
                }
            )
            return appt

    def mark_no_show(self, appointment_id: str, staff_actor: str = "staff", reason: str = "") -> Appointment:
        with self._lock:
            appt = self.get_appointment(appointment_id)
            if appt.status in FINAL_FULFILLMENT_STATUSES:
                raise DistributionError("Cannot mark an already fulfilled appointment as no-show.", status_code=409)
            released = self._release_reservations_unlocked(appt)
            now = _utc_now()
            appt.status = AppointmentStatus.NO_SHOW
            appt.updated_at = now
            appt.history.append(
                {
                    "event": "no_show",
                    "at": now,
                    "actor": staff_actor,
                    "reason": reason,
                    "released_stock": released,
                }
            )
            return appt

    def get_session_roster(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            summary = self.get_session(session_id)
            appts = [
                a.model_dump()
                for a in self._appointments.values()
                if a.session_id == session_id
            ]
            return {
                "session": summary,
                "roster": appts,
                "total_entries": len(appts),
            }

    # ------------------------------------------------------------------
    # Atomic stock reservation, allocation edits, and substitutions
    # ------------------------------------------------------------------
    def allocate_items(self, appointment_id: str, payload: AllocateRequest) -> Appointment:
        with self._lock:
            appt = self.get_appointment(appointment_id)
            if appt.status in FINAL_FULFILLMENT_STATUSES or appt.status in {
                AppointmentStatus.CANCELLED,
                AppointmentStatus.NO_SHOW,
            }:
                raise DistributionError(
                    f"Cannot allocate stock for appointment in status '{appt.status.value}'.",
                    status_code=409,
                )

            # Aggregate requested quantities by SKU
            requested_by_sku: dict[str, int] = {}
            for line in payload.items:
                requested_by_sku[line.sku] = requested_by_sku.get(line.sku, 0) + line.quantity

            # Validate availability atomically (accounting for what this appointment already holds)
            unavailable: list[dict[str, Any]] = []
            for sku, req_qty in requested_by_sku.items():
                stock = self._stock.get(sku)
                if stock is None:
                    unavailable.append({"sku": sku, "requested": req_qty, "available": 0, "reason": "unknown_sku"})
                    continue
                currently_held = appt.reserved_quantities.get(sku, 0)
                effective_available = stock.available + currently_held
                if effective_available < req_qty:
                    unavailable.append(
                        {
                            "sku": sku,
                            "requested": req_qty,
                            "available": effective_available,
                            "reason": "insufficient_stock",
                        }
                    )

            if unavailable:
                raise DistributionError(
                    "Insufficient available stock for allocation.",
                    status_code=409,
                    detail={"message": "Insufficient available stock for allocation.", "unavailable_items": unavailable},
                )

            # Commit: release previous reservations, apply new ones atomically
            self._release_reservations_unlocked(appt)
            enriched_lines: list[AllocationLine] = []
            for line in payload.items:
                stock = self._stock[line.sku]
                enriched_lines.append(
                    AllocationLine(
                        sku=line.sku,
                        name=line.name or stock.name,
                        quantity=line.quantity,
                        unit=line.unit or stock.unit,
                        substituted_from_sku=line.substituted_from_sku,
                        substitution_reason=line.substitution_reason,
                    )
                )
            for sku, req_qty in requested_by_sku.items():
                self._stock[sku].reserved += req_qty

            now = _utc_now()
            appt.allocated_items = enriched_lines
            appt.reserved_quantities = dict(requested_by_sku)
            appt.template_id = payload.template_id
            if appt.status == AppointmentStatus.CHECKED_IN:
                appt.status = AppointmentStatus.IN_PROGRESS
            appt.updated_at = now
            appt.history.append(
                {
                    "event": "allocated",
                    "at": now,
                    "actor": payload.staff_actor,
                    "template_id": payload.template_id,
                    "reserved": dict(requested_by_sku),
                }
            )
            return appt

    def substitute_item(self, appointment_id: str, payload: SubstituteRequest) -> Appointment:
        with self._lock:
            appt = self.get_appointment(appointment_id)
            if not any(line.sku == payload.original_sku for line in appt.allocated_items):
                raise DistributionError(
                    f"SKU '{payload.original_sku}' is not currently allocated to appointment '{appointment_id}'.",
                    status_code=404,
                )
            replacement_stock = self._stock.get(payload.replacement_sku)
            if replacement_stock is None:
                raise DistributionError(
                    f"Replacement SKU '{payload.replacement_sku}' not found in stock.",
                    status_code=404,
                )

            updated_lines: list[AllocationLine] = []
            replaced = False
            for line in appt.allocated_items:
                if line.sku == payload.original_sku and not replaced:
                    updated_lines.append(
                        AllocationLine(
                            sku=payload.replacement_sku,
                            name=replacement_stock.name,
                            quantity=payload.quantity,
                            unit=replacement_stock.unit,
                            substituted_from_sku=payload.original_sku,
                            substitution_reason=payload.reason,
                        )
                    )
                    replaced = True
                else:
                    updated_lines.append(line)

            return self.allocate_items(
                appointment_id,
                AllocateRequest(
                    items=updated_lines,
                    template_id=appt.template_id,
                    staff_actor=payload.staff_actor,
                ),
            )

    # ------------------------------------------------------------------
    # Idempotent fulfillment (full & partial)
    # ------------------------------------------------------------------
    def complete_fulfillment(self, appointment_id: str, payload: FulfillmentRequest) -> FulfillmentRecord:
        with self._lock:
            # Idempotency check by key first
            existing_by_key = self._fulfillments_by_key.get(payload.idempotency_key)
            if existing_by_key is not None:
                if existing_by_key.appointment_id != appointment_id:
                    raise DistributionError(
                        "Idempotency key already used for a different appointment.",
                        status_code=409,
                    )
                return existing_by_key

            appt = self.get_appointment(appointment_id)
            if appt.fulfillment is not None:
                # Already fulfilled; prevent duplicate distribution & double stock decrement
                return appt.fulfillment

            if appt.status in {AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW}:
                raise DistributionError(
                    f"Cannot fulfill appointment in status '{appt.status.value}'.",
                    status_code=409,
                )

            # Aggregate actual distributed quantities by SKU
            actual_by_sku: dict[str, int] = {}
            for line in payload.actual_items:
                actual_by_sku[line.sku] = actual_by_sku.get(line.sku, 0) + line.quantity_distributed

            # Validate stock availability for any distributed quantity (cannot go negative)
            for sku, dist_qty in actual_by_sku.items():
                if dist_qty == 0:
                    continue
                stock = self._stock.get(sku)
                if stock is None:
                    raise DistributionError(f"Stock SKU '{sku}' not found.", status_code=404)
                held = appt.reserved_quantities.get(sku, 0)
                max_distributable = stock.available + held
                if dist_qty > max_distributable or dist_qty > stock.on_hand:
                    raise DistributionError(
                        f"Cannot distribute {dist_qty} of '{sku}'; only {min(max_distributable, stock.on_hand)} available.",
                        status_code=409,
                    )

            # Determine full vs partial fulfillment
            allocated_by_sku: dict[str, int] = {}
            for line in appt.allocated_items:
                allocated_by_sku[line.sku] = allocated_by_sku.get(line.sku, 0) + line.quantity

            is_partial = len(payload.unmet_needs) > 0
            if not is_partial:
                for sku, alloc_qty in allocated_by_sku.items():
                    if actual_by_sku.get(sku, 0) < alloc_qty:
                        is_partial = True
                        break

            final_status = AppointmentStatus.PARTIAL if is_partial else AppointmentStatus.COMPLETED

            # Atomically release reservations and decrement on_hand by actual distributed quantities
            self._release_reservations_unlocked(appt)
            for sku, dist_qty in actual_by_sku.items():
                if dist_qty > 0:
                    self._stock[sku].on_hand -= dist_qty

            now = _utc_now()
            record = FulfillmentRecord(
                fulfillment_id=f"ful-{uuid4().hex[:8]}",
                appointment_id=appt.appointment_id,
                session_id=appt.session_id,
                household_id=appt.household_id,
                idempotency_key=payload.idempotency_key,
                status=final_status,
                actual_items=payload.actual_items,
                unmet_needs=payload.unmet_needs,
                follow_up_required=payload.follow_up_required,
                follow_up_notes=payload.follow_up_notes,
                staff_actor=payload.staff_actor,
                completed_at=now,
            )
            appt.status = final_status
            appt.fulfillment = record
            appt.updated_at = now
            appt.history.append(
                {
                    "event": "fulfilled",
                    "at": now,
                    "actor": payload.staff_actor,
                    "status": final_status.value,
                    "fulfillment_id": record.fulfillment_id,
                    "idempotency_key": payload.idempotency_key,
                }
            )
            self._fulfillments_by_key[payload.idempotency_key] = record
            return record

    # ------------------------------------------------------------------
    # Printable / paper fallback manifest
    # ------------------------------------------------------------------
    def build_session_manifest(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            roster_data = self.get_session_roster(session_id)
            manifest_rows: list[dict[str, Any]] = []
            for entry in roster_data["roster"]:
                if entry["status"] == AppointmentStatus.CANCELLED.value:
                    continue
                manifest_rows.append(
                    {
                        "appointment_id": entry["appointment_id"],
                        "household_id": entry["household_id"],
                        "household_name": entry["household_name"],
                        "household_size": entry["household_size"],
                        "window": f"{entry['window_start']} - {entry['window_end']}",
                        "walk_in": entry["is_walk_in"],
                        "status": entry["status"],
                        "allocated_items": [
                            f"{i['quantity']} {i['unit']} {i['name']} ({i['sku']})"
                            for i in entry["allocated_items"]
                        ],
                    }
                )
            return {
                "generated_at": _utc_now(),
                "session": roster_data["session"],
                "rows": manifest_rows,
                "paper_fallback_ready": True,
            }


distribution_service = DistributionService()
