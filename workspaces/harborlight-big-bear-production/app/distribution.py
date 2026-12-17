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


class ServiceModel(str, Enum):
    HYBRID = "hybrid"
    APPOINTMENTS_ONLY = "appointments_only"
    WALK_IN_ONLY = "walk_in_only"


class WaitlistStatus(str, Enum):
    WAITING = "waiting"
    PROMOTED = "promoted"
    CANCELLED = "cancelled"


class TimeWindowSlot(BaseModel):
    window_start: str = Field(min_length=3, max_length=32)
    window_end: str = Field(min_length=3, max_length=32)
    capacity: int = Field(gt=0)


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
    service_model: ServiceModel | None = None
    walk_in_reserve: int = Field(default=0, ge=0)
    time_windows: list[TimeWindowSlot] = Field(default_factory=list)
    auto_promote_waitlist: bool = False
    location: str = Field(default="Big Bear Main Pantry", min_length=1, max_length=120)


class DistributionSessionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    capacity: int | None = Field(default=None, gt=0)
    allow_walk_ins: bool | None = None
    service_model: ServiceModel | None = None
    walk_in_reserve: int | None = Field(default=None, ge=0)
    time_windows: list[TimeWindowSlot] | None = None
    auto_promote_waitlist: bool | None = None
    status: SessionStatus | None = None
    staff_actor: str = Field(default="staff", min_length=1, max_length=64)
    reason: str = ""


class DistributionSession(DistributionSessionCreate):
    session_id: str
    service_model: ServiceModel = ServiceModel.HYBRID
    status: SessionStatus = SessionStatus.OPEN
    created_at: str


class WaitlistCreate(BaseModel):
    household_id: str = Field(min_length=1, max_length=64)
    household_name: str = Field(min_length=1, max_length=120)
    household_size: int = Field(default=1, ge=1)
    preferred_window_start: str | None = None
    preferred_window_end: str | None = None
    notes: str = ""


class WaitlistEntry(BaseModel):
    waitlist_id: str
    session_id: str
    household_id: str
    household_name: str
    household_size: int
    preferred_window_start: str | None = None
    preferred_window_end: str | None = None
    notes: str = ""
    status: WaitlistStatus = WaitlistStatus.WAITING
    promoted_appointment_id: str | None = None
    created_at: str
    updated_at: str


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
        self._waitlist: dict[str, WaitlistEntry] = {}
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
    @staticmethod
    def _resolve_service_model(allow_walk_ins: bool, service_model: ServiceModel | None) -> tuple[bool, ServiceModel]:
        if service_model is None:
            model = ServiceModel.HYBRID if allow_walk_ins else ServiceModel.APPOINTMENTS_ONLY
            return allow_walk_ins, model
        if service_model == ServiceModel.APPOINTMENTS_ONLY:
            return False, service_model
        if service_model == ServiceModel.WALK_IN_ONLY:
            return True, service_model
        return True, ServiceModel.HYBRID

    def create_session(self, payload: DistributionSessionCreate) -> DistributionSession:
        with self._lock:
            allow_walk_ins, service_model = self._resolve_service_model(
                payload.allow_walk_ins, payload.service_model
            )
            if payload.walk_in_reserve > payload.capacity:
                raise DistributionError(
                    f"walk_in_reserve ({payload.walk_in_reserve}) cannot exceed capacity ({payload.capacity}).",
                    status_code=400,
                )
            if service_model == ServiceModel.APPOINTMENTS_ONLY and payload.walk_in_reserve > 0:
                raise DistributionError(
                    "walk_in_reserve must be 0 for appointments_only sessions.",
                    status_code=400,
                )
            data = payload.model_dump()
            data["allow_walk_ins"] = allow_walk_ins
            data["service_model"] = service_model
            session = DistributionSession(
                session_id=f"sess-{uuid4().hex[:8]}",
                created_at=_utc_now(),
                **data,
            )
            self._sessions[session.session_id] = session
            return session

    def update_session(self, session_id: str, payload: DistributionSessionUpdate) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise DistributionError(f"Distribution session '{session_id}' not found.", status_code=404)

            active_booked = self._active_count_for_session(session_id)
            new_capacity = payload.capacity if payload.capacity is not None else session.capacity
            if new_capacity < active_booked:
                raise DistributionError(
                    f"Cannot reduce capacity ({new_capacity}) below active bookings ({active_booked}).",
                    status_code=409,
                )

            new_walk_in_reserve = (
                payload.walk_in_reserve if payload.walk_in_reserve is not None else session.walk_in_reserve
            )
            if new_walk_in_reserve > new_capacity:
                raise DistributionError(
                    f"walk_in_reserve ({new_walk_in_reserve}) cannot exceed capacity ({new_capacity}).",
                    status_code=400,
                )

            allow_walk_ins = (
                payload.allow_walk_ins if payload.allow_walk_ins is not None else session.allow_walk_ins
            )
            service_model = payload.service_model if payload.service_model is not None else session.service_model
            if payload.service_model is not None or payload.allow_walk_ins is not None:
                allow_walk_ins, service_model = self._resolve_service_model(
                    allow_walk_ins, payload.service_model
                )

            if payload.name is not None:
                session.name = payload.name
            session.capacity = new_capacity
            session.walk_in_reserve = new_walk_in_reserve
            session.allow_walk_ins = allow_walk_ins
            session.service_model = service_model
            if payload.time_windows is not None:
                session.time_windows = payload.time_windows
            if payload.auto_promote_waitlist is not None:
                session.auto_promote_waitlist = payload.auto_promote_waitlist

            if payload.status is not None:
                session.status = payload.status
                if payload.status == SessionStatus.CANCELLED:
                    now = _utc_now()
                    for appt in self._appointments.values():
                        if appt.session_id == session_id and appt.status in {
                            AppointmentStatus.SCHEDULED,
                            AppointmentStatus.CHECKED_IN,
                            AppointmentStatus.IN_PROGRESS,
                        }:
                            released = self._release_reservations_unlocked(appt)
                            appt.status = AppointmentStatus.CANCELLED
                            appt.updated_at = now
                            appt.history.append(
                                {
                                    "event": "session_cancelled",
                                    "at": now,
                                    "actor": payload.staff_actor,
                                    "reason": payload.reason or "Session cancelled",
                                    "released_stock": released,
                                }
                            )
                    for entry in self._waitlist.values():
                        if entry.session_id == session_id and entry.status == WaitlistStatus.WAITING:
                            entry.status = WaitlistStatus.CANCELLED
                            entry.updated_at = now

            return self._session_summary(session)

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

    def _active_scheduled_count_for_session(self, session_id: str) -> int:
        return sum(
            1
            for appt in self._appointments.values()
            if appt.session_id == session_id
            and not appt.is_walk_in
            and appt.status in ACTIVE_CAPACITY_STATUSES
        )

    def _active_window_count(self, session_id: str, window_start: str, window_end: str) -> int:
        return sum(
            1
            for appt in self._appointments.values()
            if appt.session_id == session_id
            and appt.window_start == window_start
            and appt.window_end == window_end
            and appt.status in ACTIVE_CAPACITY_STATUSES
        )

    def _has_active_household_in_session(
        self, session_id: str, household_id: str, exclude_appointment_id: str | None = None
    ) -> bool:
        return any(
            appt.session_id == session_id
            and appt.household_id == household_id
            and appt.appointment_id != exclude_appointment_id
            and appt.status in ACTIVE_CAPACITY_STATUSES
            for appt in self._appointments.values()
        )

    def _validate_and_resolve_window(
        self,
        session: DistributionSession,
        window_start: str | None,
        window_end: str | None,
    ) -> tuple[str, str]:
        if not session.time_windows:
            return window_start or session.window_start, window_end or session.window_end
        if window_start is None and window_end is None:
            for slot in session.time_windows:
                if self._active_window_count(session.session_id, slot.window_start, slot.window_end) < slot.capacity:
                    return slot.window_start, slot.window_end
            raise DistributionError(
                f"All time windows for session '{session.session_id}' are at full capacity.",
                status_code=409,
            )
        for slot in session.time_windows:
            if slot.window_start == window_start and slot.window_end == window_end:
                booked_in_slot = self._active_window_count(
                    session.session_id, slot.window_start, slot.window_end
                )
                if booked_in_slot >= slot.capacity:
                    raise DistributionError(
                        f"Time window {slot.window_start}-{slot.window_end} is at full capacity ({slot.capacity}).",
                        status_code=409,
                    )
                return slot.window_start, slot.window_end
        raise DistributionError(
            f"Requested time window {window_start}-{window_end} is not configured for session '{session.session_id}'.",
            status_code=400,
        )

    def _session_summary(self, session: DistributionSession) -> dict[str, Any]:
        booked = self._active_count_for_session(session.session_id)
        walk_ins = sum(
            1
            for a in self._appointments.values()
            if a.session_id == session.session_id and a.is_walk_in and a.status in ACTIVE_CAPACITY_STATUSES
        )
        checked_in = sum(
            1
            for a in self._appointments.values()
            if a.session_id == session.session_id and a.status == AppointmentStatus.CHECKED_IN
        )
        waitlist_waiting = sum(
            1
            for w in self._waitlist.values()
            if w.session_id == session.session_id and w.status == WaitlistStatus.WAITING
        )
        scheduled_capacity = max(0, session.capacity - session.walk_in_reserve)
        windows_summary = [
            {
                "window_start": slot.window_start,
                "window_end": slot.window_end,
                "capacity": slot.capacity,
                "booked": self._active_window_count(session.session_id, slot.window_start, slot.window_end),
                "remaining": max(
                    0,
                    slot.capacity
                    - self._active_window_count(session.session_id, slot.window_start, slot.window_end),
                ),
            }
            for slot in session.time_windows
        ]
        data = session.model_dump()
        data["booked_count"] = booked
        data["remaining_capacity"] = max(0, session.capacity - booked)
        data["scheduled_capacity"] = scheduled_capacity
        data["walk_in_count"] = walk_ins
        data["checked_in_count"] = checked_in
        data["waitlist_count"] = waitlist_waiting
        data["time_windows_summary"] = windows_summary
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
            if session.service_model == ServiceModel.WALK_IN_ONLY:
                raise DistributionError(
                    "Session is walk-in only; advance appointments are not enabled.",
                    status_code=409,
                )
            if self._has_active_household_in_session(session.session_id, payload.household_id):
                raise DistributionError(
                    f"Household '{payload.household_id}' already has an active appointment in session '{session.session_id}'.",
                    status_code=409,
                )
            scheduled_capacity = max(0, session.capacity - session.walk_in_reserve)
            if self._active_scheduled_count_for_session(session.session_id) >= scheduled_capacity:
                raise DistributionError(
                    f"Session '{session.session_id}' has reached scheduled appointment capacity ({scheduled_capacity}).",
                    status_code=409,
                )
            if self._active_count_for_session(session.session_id) >= session.capacity:
                raise DistributionError(
                    f"Session '{session.session_id}' is at full capacity ({session.capacity}).",
                    status_code=409,
                )
            w_start, w_end = self._validate_and_resolve_window(
                session, payload.window_start, payload.window_end
            )
            now = _utc_now()
            appt = Appointment(
                appointment_id=f"appt-{uuid4().hex[:8]}",
                session_id=session.session_id,
                household_id=payload.household_id,
                household_name=payload.household_name,
                household_size=payload.household_size,
                window_start=w_start,
                window_end=w_end,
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
            if not session.allow_walk_ins or session.service_model == ServiceModel.APPOINTMENTS_ONLY:
                raise DistributionError("Walk-ins are not enabled for this session.", status_code=409)
            if self._has_active_household_in_session(session.session_id, payload.household_id):
                raise DistributionError(
                    f"Household '{payload.household_id}' already has an active appointment in session '{session.session_id}'.",
                    status_code=409,
                )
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
            if target_session.service_model == ServiceModel.WALK_IN_ONLY:
                raise DistributionError("Target session is walk-in only.", status_code=409)
            if self._has_active_household_in_session(
                target_session.session_id, appt.household_id, exclude_appointment_id=appt.appointment_id
            ):
                raise DistributionError(
                    f"Household '{appt.household_id}' already has an active appointment in target session '{target_session.session_id}'.",
                    status_code=409,
                )
            if target_session.session_id != appt.session_id:
                scheduled_capacity = max(0, target_session.capacity - target_session.walk_in_reserve)
                if self._active_scheduled_count_for_session(target_session.session_id) >= scheduled_capacity:
                    raise DistributionError(
                        f"Target session '{target_session.session_id}' has reached scheduled capacity.",
                        status_code=409,
                    )
                if self._active_count_for_session(target_session.session_id) >= target_session.capacity:
                    raise DistributionError(
                        f"Target session '{target_session.session_id}' is at full capacity.",
                        status_code=409,
                    )
            w_start, w_end = self._validate_and_resolve_window(
                target_session, payload.window_start, payload.window_end
            )
            now = _utc_now()
            old_session_id = appt.session_id
            appt.session_id = target_session.session_id
            appt.window_start = w_start
            appt.window_end = w_end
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
            self._maybe_auto_promote_waitlist_unlocked(appt.session_id, staff_actor=staff_actor)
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
            self._maybe_auto_promote_waitlist_unlocked(appt.session_id, staff_actor=staff_actor)
            return appt

    # ------------------------------------------------------------------
    # Waitlist management (PR 1.40 — PR 10)
    # ------------------------------------------------------------------
    def add_to_waitlist(self, session_id: str, payload: WaitlistCreate) -> WaitlistEntry:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise DistributionError(f"Distribution session '{session_id}' not found.", status_code=404)
            if session.status != SessionStatus.OPEN:
                raise DistributionError("Cannot join waitlist for a non-open session.", status_code=409)
            if self._has_active_household_in_session(session_id, payload.household_id):
                raise DistributionError(
                    f"Household '{payload.household_id}' already has an active appointment in session '{session_id}'.",
                    status_code=409,
                )
            for existing in self._waitlist.values():
                if (
                    existing.session_id == session_id
                    and existing.household_id == payload.household_id
                    and existing.status == WaitlistStatus.WAITING
                ):
                    raise DistributionError(
                        f"Household '{payload.household_id}' is already on the waitlist for session '{session_id}'.",
                        status_code=409,
                    )
            now = _utc_now()
            entry = WaitlistEntry(
                waitlist_id=f"wl-{uuid4().hex[:8]}",
                session_id=session_id,
                household_id=payload.household_id,
                household_name=payload.household_name,
                household_size=payload.household_size,
                preferred_window_start=payload.preferred_window_start,
                preferred_window_end=payload.preferred_window_end,
                notes=payload.notes,
                status=WaitlistStatus.WAITING,
                created_at=now,
                updated_at=now,
            )
            self._waitlist[entry.waitlist_id] = entry
            return entry

    def list_waitlist(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            if session_id not in self._sessions:
                raise DistributionError(f"Distribution session '{session_id}' not found.", status_code=404)
            entries = [w for w in self._waitlist.values() if w.session_id == session_id]
            entries.sort(key=lambda e: e.created_at)
            return [e.model_dump() for e in entries]

    def promote_waitlist_entry(
        self, session_id: str, waitlist_id: str, staff_actor: str = "staff"
    ) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise DistributionError(f"Distribution session '{session_id}' not found.", status_code=404)
            entry = self._waitlist.get(waitlist_id)
            if entry is None or entry.session_id != session_id:
                raise DistributionError(f"Waitlist entry '{waitlist_id}' not found.", status_code=404)
            if entry.status != WaitlistStatus.WAITING:
                raise DistributionError(
                    f"Waitlist entry '{waitlist_id}' is not waiting (status={entry.status.value}).",
                    status_code=409,
                )
            appt = self.create_appointment(
                AppointmentCreate(
                    session_id=session_id,
                    household_id=entry.household_id,
                    household_name=entry.household_name,
                    household_size=entry.household_size,
                    window_start=entry.preferred_window_start,
                    window_end=entry.preferred_window_end,
                    notes=entry.notes or "Promoted from waitlist",
                )
            )
            now = _utc_now()
            entry.status = WaitlistStatus.PROMOTED
            entry.promoted_appointment_id = appt.appointment_id
            entry.updated_at = now
            appt.history.append(
                {
                    "event": "promoted_from_waitlist",
                    "at": now,
                    "actor": staff_actor,
                    "waitlist_id": waitlist_id,
                }
            )
            return {"waitlist_entry": entry.model_dump(), "appointment": appt.model_dump()}

    def _maybe_auto_promote_waitlist_unlocked(self, session_id: str, staff_actor: str = "staff") -> None:
        session = self._sessions.get(session_id)
        if session is None or not session.auto_promote_waitlist or session.status != SessionStatus.OPEN:
            return
        waiting = [
            w
            for w in self._waitlist.values()
            if w.session_id == session_id and w.status == WaitlistStatus.WAITING
        ]
        waiting.sort(key=lambda e: e.created_at)
        for entry in waiting:
            try:
                self.promote_waitlist_entry(session_id, entry.waitlist_id, staff_actor=staff_actor)
                return
            except DistributionError:
                continue

    # ------------------------------------------------------------------
    # Reservation integrity audit & staff dashboard (PR 1.40 — PR 10)
    # ------------------------------------------------------------------
    def audit_reservations(self) -> dict[str, Any]:
        with self._lock:
            orphan_reservations: list[dict[str, Any]] = []
            expected_reserved: dict[str, int] = {}
            for appt in self._appointments.values():
                if appt.status in {AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW}:
                    if appt.reserved_quantities:
                        orphan_reservations.append(
                            {
                                "appointment_id": appt.appointment_id,
                                "status": appt.status.value,
                                "reserved_quantities": dict(appt.reserved_quantities),
                            }
                        )
                else:
                    for sku, qty in appt.reserved_quantities.items():
                        expected_reserved[sku] = expected_reserved.get(sku, 0) + qty

            stock_discrepancies: list[dict[str, Any]] = []
            for sku, item in self._stock.items():
                expected = expected_reserved.get(sku, 0)
                if item.reserved != expected:
                    stock_discrepancies.append(
                        {
                            "sku": sku,
                            "stock_reserved": item.reserved,
                            "expected_reserved": expected,
                        }
                    )
            return {
                "clean": len(orphan_reservations) == 0 and len(stock_discrepancies) == 0,
                "orphan_reservations": orphan_reservations,
                "stock_discrepancies": stock_discrepancies,
            }

    def get_staff_dashboard(self) -> dict[str, Any]:
        with self._lock:
            sessions = [self._session_summary(s) for s in self._sessions.values()]
            total_capacity = sum(s["capacity"] for s in sessions if s["status"] == SessionStatus.OPEN.value)
            total_booked = sum(s["booked_count"] for s in sessions if s["status"] == SessionStatus.OPEN.value)
            total_walk_ins = sum(
                1 for a in self._appointments.values() if a.is_walk_in and a.status in ACTIVE_CAPACITY_STATUSES
            )
            total_checked_in = sum(
                1 for a in self._appointments.values() if a.status == AppointmentStatus.CHECKED_IN
            )
            total_completed = sum(
                1 for a in self._appointments.values() if a.status in FINAL_FULFILLMENT_STATUSES
            )
            total_cancelled = sum(
                1 for a in self._appointments.values() if a.status == AppointmentStatus.CANCELLED
            )
            total_no_show = sum(
                1 for a in self._appointments.values() if a.status == AppointmentStatus.NO_SHOW
            )
            total_waitlist = sum(
                1 for w in self._waitlist.values() if w.status == WaitlistStatus.WAITING
            )
            return {
                "total_sessions": len(sessions),
                "open_sessions": sum(1 for s in sessions if s["status"] == SessionStatus.OPEN.value),
                "total_open_capacity": total_capacity,
                "total_open_booked": total_booked,
                "total_walk_ins": total_walk_ins,
                "total_checked_in": total_checked_in,
                "total_completed": total_completed,
                "total_cancelled": total_cancelled,
                "total_no_show": total_no_show,
                "total_waitlist_waiting": total_waitlist,
                "reservation_audit": self.audit_reservations(),
                "sessions": sessions,
            }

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
