"""PR 1.39 — Phase 3: Distribution and fulfillment orchestration & governance.

Unifies:
- PR 10: Distribution sessions, appointment capacity, waitlist, walk-ins, check-in,
  cancellations/reschedules, and automatic reservation release on cancel/no-show.
- PR 11: Reusable food package templates, household-size suggestions, staff edits/
  substitutions, explicit staff approval, atomic stock reservation, and unavailable-item
  handling.
- PR 12: Full/partial fulfillment, actual quantities distributed, unmet need & follow-up,
  idempotent completion against double decrement, household history, and printable
  paper-fallback manifests.
- PR 13 (conditional): Delivery tasks with recipient consent, role-scoped household
  addresses, failed attempt/reschedule handling (never falsely marking complete), and
  food rescue pickup/inspection/one-time stock posting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


STAFF_ROLES = frozenset({"staff", "coordinator", "supervisor", "director", "admin"})
ADDRESS_AUTHORIZED_ROLES = frozenset({"driver", "coordinator", "supervisor", "director", "admin"})
ACTIVE_SLOT_STATUSES = frozenset({"scheduled", "checked_in", "completed", "partial"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Phase3Error(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# --- Request / Response Models ---


class Phase3StockUpsertRequest(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    item_name: str = Field(..., min_length=1, max_length=128)
    unit: str = Field(default="unit", min_length=1, max_length=32)
    on_hand: int = Field(..., ge=0)


class Phase3SessionCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    session_date: str = Field(..., min_length=4, max_length=32)
    window_start: str = Field(..., min_length=3, max_length=32)
    window_end: str = Field(..., min_length=3, max_length=32)
    capacity: int = Field(..., gt=0)
    allow_walk_ins: bool = True
    enable_waitlist: bool = True
    location: str = Field(default="Big Bear Main Pantry", min_length=1, max_length=128)


class Phase3AppointmentCreateRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64)
    household_id: str = Field(..., min_length=1, max_length=64)
    household_size: int = Field(default=1, ge=1, le=30)
    is_walk_in: bool = False
    notes: str = Field(default="", max_length=500)


class Phase3RescheduleRequest(BaseModel):
    target_session_id: str = Field(..., min_length=1, max_length=64)
    reason: str = Field(default="household_request", min_length=2, max_length=256)


class Phase3TemplateLine(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    item_name: str = Field(..., min_length=1, max_length=128)
    quantity: int = Field(..., gt=0)
    unit: str = Field(default="unit", min_length=1, max_length=32)


class Phase3TemplateCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    min_household_size: int = Field(default=1, ge=1)
    max_household_size: int = Field(default=10, ge=1)
    approved: bool = True
    items: list[Phase3TemplateLine] = Field(..., min_length=1)


class Phase3AllocationLine(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    quantity: int = Field(..., gt=0)
    substituted_from_sku: str | None = Field(default=None, max_length=64)


class Phase3AllocationRequest(BaseModel):
    appointment_id: str = Field(..., min_length=1, max_length=64)
    idempotency_key: str = Field(..., min_length=3, max_length=128)
    lines: list[Phase3AllocationLine] = Field(..., min_length=1)
    staff_approved: bool = Field(default=False)
    notes: str = Field(default="", max_length=500)


class Phase3FulfillmentLine(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    distributed_quantity: int = Field(..., ge=0)
    unmet_quantity: int = Field(default=0, ge=0)
    substituted_with_sku: str | None = Field(default=None, max_length=64)


class Phase3FulfillmentRequest(BaseModel):
    appointment_id: str = Field(..., min_length=1, max_length=64)
    idempotency_key: str = Field(..., min_length=3, max_length=128)
    lines: list[Phase3FulfillmentLine] = Field(..., min_length=1)
    follow_up_required: bool = False
    follow_up_notes: str = Field(default="", max_length=500)


class Phase3DeliveryCreateRequest(BaseModel):
    appointment_id: str = Field(..., min_length=1, max_length=64)
    household_id: str = Field(..., min_length=1, max_length=64)
    recipient_consent: bool = Field(default=False)
    household_address: str = Field(..., min_length=5, max_length=256)
    assigned_driver: str = Field(..., min_length=1, max_length=128)
    stop_order: int = Field(default=1, ge=1)


class Phase3DeliveryOutcomeRequest(BaseModel):
    outcome: Literal["delivered", "failed_attempt", "rescheduled"]
    proof_note: str = Field(default="", max_length=500)
    reschedule_window: str | None = Field(default=None, max_length=64)


class Phase3FoodRescueRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=3, max_length=128)
    donor_name: str = Field(..., min_length=1, max_length=128)
    pickup_window: str = Field(..., min_length=3, max_length=64)
    sku: str = Field(..., min_length=1, max_length=64)
    item_name: str = Field(..., min_length=1, max_length=128)
    unit: str = Field(default="unit", min_length=1, max_length=32)
    picked_up_quantity: int = Field(..., gt=0)
    accepted_quantity: int = Field(..., ge=0)
    inspection_passed: bool = True
    inspection_notes: str = Field(default="inspected_ok", max_length=500)


# --- Internal State ---


@dataclass
class _StockRecord:
    sku: str
    item_name: str
    unit: str
    on_hand: int
    reserved: int = 0
    initial_on_hand: int = 0
    posted_in: int = 0
    distributed_out: int = 0

    @property
    def available(self) -> int:
        return self.on_hand - self.reserved

    def to_dict(self) -> dict[str, Any]:
        expected_on_hand = self.initial_on_hand + self.posted_in - self.distributed_out
        return {
            "sku": self.sku,
            "item_name": self.item_name,
            "unit": self.unit,
            "on_hand": self.on_hand,
            "reserved": self.reserved,
            "available": self.available,
            "reconciled": self.on_hand == expected_on_hand and self.available >= 0,
        }


class Phase3DistributionFulfillmentService:
    """Thread-safe orchestration service for Phase 3 Distribution & Fulfillment."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._stock: dict[str, _StockRecord] = {}
            self._sessions: dict[str, dict[str, Any]] = {}
            self._appointments: dict[str, dict[str, Any]] = {}
            self._templates: dict[str, dict[str, Any]] = {}
            self._allocations: dict[str, dict[str, Any]] = {}
            self._allocations_by_idem: dict[str, dict[str, Any]] = {}
            self._fulfillments: dict[str, dict[str, Any]] = {}
            self._fulfillments_by_idem: dict[str, dict[str, Any]] = {}
            self._household_history: dict[str, list[dict[str, Any]]] = {}
            self._deliveries: dict[str, dict[str, Any]] = {}
            self._food_rescues: dict[str, dict[str, Any]] = {}
            self._food_rescues_by_idem: dict[str, dict[str, Any]] = {}
            self._audit_log: list[dict[str, Any]] = []

    def _require_staff(self, actor_role: str) -> None:
        if actor_role.lower() not in STAFF_ROLES:
            raise Phase3Error(403, f"Role '{actor_role}' is not authorized for staff operations.")

    def _log(self, event_type: str, actor_id: str, details: dict[str, Any]) -> None:
        self._audit_log.append(
            {
                "event_id": f"p3-evt-{uuid4().hex[:10]}",
                "event_type": event_type,
                "actor_id": actor_id,
                "timestamp": _utc_now(),
                "details": details,
            }
        )

    # --- Inventory ---

    def upsert_stock(
        self, payload: Phase3StockUpsertRequest, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            existing = self._stock.get(payload.sku)
            if existing is None:
                rec = _StockRecord(
                    sku=payload.sku,
                    item_name=payload.item_name,
                    unit=payload.unit,
                    on_hand=payload.on_hand,
                    reserved=0,
                    initial_on_hand=payload.on_hand,
                )
                self._stock[payload.sku] = rec
            else:
                if payload.on_hand < existing.reserved:
                    raise Phase3Error(
                        409,
                        f"Cannot set on_hand ({payload.on_hand}) below reserved ({existing.reserved}) for {payload.sku}.",
                    )
                delta = payload.on_hand - existing.on_hand
                existing.item_name = payload.item_name
                existing.unit = payload.unit
                existing.on_hand = payload.on_hand
                existing.posted_in += delta
                rec = existing
            self._log("stock_upserted", actor_id, {"sku": payload.sku, "on_hand": payload.on_hand})
            return rec.to_dict()

    def get_stock_reconciliation(self) -> dict[str, Any]:
        with self._lock:
            items = [rec.to_dict() for rec in self._stock.values()]
            return {
                "reconciled": all(item["reconciled"] for item in items),
                "sku_count": len(items),
                "items": items,
            }

    # --- PR 10: Sessions, Capacity, Waitlist, Check-in, Cancel/Reschedule ---

    def create_session(
        self, payload: Phase3SessionCreateRequest, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            session_id = f"p3-sess-{uuid4().hex[:8]}"
            session = {
                "session_id": session_id,
                "name": payload.name,
                "session_date": payload.session_date,
                "window_start": payload.window_start,
                "window_end": payload.window_end,
                "capacity": payload.capacity,
                "allow_walk_ins": payload.allow_walk_ins,
                "enable_waitlist": payload.enable_waitlist,
                "location": payload.location,
                "status": "open",
                "created_by": actor_id,
                "created_at": _utc_now(),
            }
            self._sessions[session_id] = session
            self._log("session_created", actor_id, {"session_id": session_id, "capacity": payload.capacity})
            return dict(session)

    def _active_count_for_session(self, session_id: str) -> int:
        return sum(
            1
            for appt in self._appointments.values()
            if appt["session_id"] == session_id and appt["status"] in ACTIVE_SLOT_STATUSES
        )

    def book_appointment(
        self, payload: Phase3AppointmentCreateRequest, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            session = self._sessions.get(payload.session_id)
            if session is None:
                raise Phase3Error(404, f"Session '{payload.session_id}' not found.")
            if session["status"] != "open":
                raise Phase3Error(409, f"Session '{payload.session_id}' is not open.")
            if payload.is_walk_in and not session["allow_walk_ins"]:
                raise Phase3Error(409, "Walk-ins are not enabled for this distribution session.")

            active_count = self._active_count_for_session(payload.session_id)
            if active_count >= session["capacity"]:
                if session["enable_waitlist"] and not payload.is_walk_in:
                    status = "waitlisted"
                else:
                    raise Phase3Error(
                        409,
                        f"Session '{payload.session_id}' is at capacity ({session['capacity']}).",
                    )
            else:
                status = "checked_in" if payload.is_walk_in else "scheduled"

            appointment_id = f"p3-appt-{uuid4().hex[:8]}"
            appt = {
                "appointment_id": appointment_id,
                "session_id": payload.session_id,
                "household_id": payload.household_id,
                "household_size": payload.household_size,
                "is_walk_in": payload.is_walk_in,
                "status": status,
                "notes": payload.notes,
                "allocation_id": None,
                "fulfillment_id": None,
                "created_by": actor_id,
                "created_at": _utc_now(),
            }
            self._appointments[appointment_id] = appt
            self._log(
                "appointment_booked",
                actor_id,
                {"appointment_id": appointment_id, "session_id": payload.session_id, "status": status},
            )
            return dict(appt)

    def checkin_appointment(
        self, appointment_id: str, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            appt = self._appointments.get(appointment_id)
            if appt is None:
                raise Phase3Error(404, f"Appointment '{appointment_id}' not found.")
            if appt["status"] not in {"scheduled", "checked_in"}:
                raise Phase3Error(409, f"Cannot check in appointment in status '{appt['status']}'.")
            appt["status"] = "checked_in"
            appt["checked_in_at"] = _utc_now()
            self._log("appointment_checked_in", actor_id, {"appointment_id": appointment_id})
            return dict(appt)

    def _release_allocation_locked(self, appointment_id: str, *, reason: str, actor_id: str) -> int:
        appt = self._appointments[appointment_id]
        alloc_id = appt.get("allocation_id")
        if not alloc_id:
            return 0
        alloc = self._allocations.get(alloc_id)
        if not alloc or alloc["status"] != "reserved":
            return 0
        released_units = 0
        for line in alloc["lines"]:
            stock = self._stock.get(line["sku"])
            if stock is not None:
                qty = line["quantity"]
                stock.reserved = max(0, stock.reserved - qty)
                released_units += qty
        alloc["status"] = "released"
        alloc["released_reason"] = reason
        alloc["released_at"] = _utc_now()
        self._log(
            "allocation_released",
            actor_id,
            {"allocation_id": alloc_id, "appointment_id": appointment_id, "released_units": released_units},
        )
        return released_units

    def cancel_appointment(
        self, appointment_id: str, *, reason: str, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            appt = self._appointments.get(appointment_id)
            if appt is None:
                raise Phase3Error(404, f"Appointment '{appointment_id}' not found.")
            if appt["status"] in {"completed", "partial"}:
                raise Phase3Error(409, "Cannot cancel an already fulfilled appointment.")
            released_units = self._release_allocation_locked(
                appointment_id, reason=f"cancelled:{reason}", actor_id=actor_id
            )
            appt["status"] = "cancelled"
            appt["cancel_reason"] = reason
            self._log(
                "appointment_cancelled",
                actor_id,
                {"appointment_id": appointment_id, "released_units": released_units},
            )
            return {**appt, "released_units": released_units}

    def mark_no_show(
        self, appointment_id: str, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            appt = self._appointments.get(appointment_id)
            if appt is None:
                raise Phase3Error(404, f"Appointment '{appointment_id}' not found.")
            if appt["status"] in {"completed", "partial"}:
                raise Phase3Error(409, "Cannot mark a fulfilled appointment as no-show.")
            released_units = self._release_allocation_locked(
                appointment_id, reason="no_show", actor_id=actor_id
            )
            appt["status"] = "no_show"
            self._log(
                "appointment_no_show",
                actor_id,
                {"appointment_id": appointment_id, "released_units": released_units},
            )
            return {**appt, "released_units": released_units}

    def reschedule_appointment(
        self,
        appointment_id: str,
        payload: Phase3RescheduleRequest,
        *,
        actor_id: str,
        actor_role: str,
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            appt = self._appointments.get(appointment_id)
            if appt is None:
                raise Phase3Error(404, f"Appointment '{appointment_id}' not found.")
            target = self._sessions.get(payload.target_session_id)
            if target is None:
                raise Phase3Error(404, f"Target session '{payload.target_session_id}' not found.")
            if target["status"] != "open":
                raise Phase3Error(409, f"Target session '{payload.target_session_id}' is not open.")
            if self._active_count_for_session(payload.target_session_id) >= target["capacity"]:
                raise Phase3Error(409, f"Target session '{payload.target_session_id}' is at capacity.")
            old_session_id = appt["session_id"]
            appt["session_id"] = payload.target_session_id
            appt["status"] = "scheduled"
            appt["reschedule_reason"] = payload.reason
            self._log(
                "appointment_rescheduled",
                actor_id,
                {
                    "appointment_id": appointment_id,
                    "from_session_id": old_session_id,
                    "to_session_id": payload.target_session_id,
                },
            )
            return dict(appt)

    def get_session_roster(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise Phase3Error(404, f"Session '{session_id}' not found.")
            appts = [dict(a) for a in self._appointments.values() if a["session_id"] == session_id]
            active_count = sum(1 for a in appts if a["status"] in ACTIVE_SLOT_STATUSES)
            waitlisted_count = sum(1 for a in appts if a["status"] == "waitlisted")
            return {
                "session": dict(session),
                "active_count": active_count,
                "remaining_capacity": max(0, session["capacity"] - active_count),
                "waitlisted_count": waitlisted_count,
                "roster": appts,
            }

    # --- PR 11: Package Templates, Suggestions & Atomic Staff-Approved Allocation ---

    def create_template(
        self, payload: Phase3TemplateCreateRequest, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        if payload.max_household_size < payload.min_household_size:
            raise Phase3Error(422, "max_household_size must be >= min_household_size.")
        with self._lock:
            template_id = f"p3-tmpl-{uuid4().hex[:8]}"
            tmpl = {
                "template_id": template_id,
                "name": payload.name,
                "min_household_size": payload.min_household_size,
                "max_household_size": payload.max_household_size,
                "approved": payload.approved,
                "items": [item.model_dump() for item in payload.items],
                "created_by": actor_id,
                "created_at": _utc_now(),
            }
            self._templates[template_id] = tmpl
            self._log("template_created", actor_id, {"template_id": template_id, "name": payload.name})
            return dict(tmpl)

    def suggest_package(self, household_size: int) -> dict[str, Any]:
        if household_size < 1:
            raise Phase3Error(422, "household_size must be >= 1.")
        with self._lock:
            matching = [
                t
                for t in self._templates.values()
                if t["approved"] and t["min_household_size"] <= household_size <= t["max_household_size"]
            ]
            if not matching:
                return {
                    "household_size": household_size,
                    "template_id": None,
                    "suggested_items": [],
                    "unavailable_items": [],
                    "advisory_note": "No approved template matches this household size; staff may build a custom allocation.",
                }
            chosen = matching[0]
            suggested: list[dict[str, Any]] = []
            unavailable: list[dict[str, Any]] = []
            for item in chosen["items"]:
                stock = self._stock.get(item["sku"])
                available = stock.available if stock is not None else 0
                if available >= item["quantity"]:
                    suggested.append(
                        {
                            "sku": item["sku"],
                            "item_name": item["item_name"],
                            "requested_quantity": item["quantity"],
                            "available_quantity": available,
                            "status": "available",
                        }
                    )
                else:
                    unavailable.append(
                        {
                            "sku": item["sku"],
                            "item_name": item["item_name"],
                            "requested_quantity": item["quantity"],
                            "available_quantity": available,
                            "shortfall": item["quantity"] - available,
                            "status": "unavailable_or_insufficient",
                        }
                    )
            return {
                "household_size": household_size,
                "template_id": chosen["template_id"],
                "template_name": chosen["name"],
                "suggested_items": suggested,
                "unavailable_items": unavailable,
                "requires_staff_approval": True,
            }

    def allocate_package(
        self, payload: Phase3AllocationRequest, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        if not payload.staff_approved:
            raise Phase3Error(400, "Staff approval (staff_approved=true) is required to finalize allocation.")
        with self._lock:
            existing = self._allocations_by_idem.get(payload.idempotency_key)
            if existing is not None:
                return {**existing, "replayed": True}

            appt = self._appointments.get(payload.appointment_id)
            if appt is None:
                raise Phase3Error(404, f"Appointment '{payload.appointment_id}' not found.")
            if appt["status"] in {"cancelled", "no_show", "completed", "partial"}:
                raise Phase3Error(409, f"Cannot allocate stock for appointment in status '{appt['status']}'.")

            # Validate all lines atomically before mutating any stock
            requested_by_sku: dict[str, int] = {}
            for line in payload.lines:
                requested_by_sku[line.sku] = requested_by_sku.get(line.sku, 0) + line.quantity

            for sku, qty in requested_by_sku.items():
                stock = self._stock.get(sku)
                if stock is None or stock.available < qty:
                    avail = stock.available if stock is not None else 0
                    raise Phase3Error(
                        409,
                        f"Insufficient available stock for SKU '{sku}': requested {qty}, available {avail}.",
                    )

            # Commit reservations atomically
            for sku, qty in requested_by_sku.items():
                self._stock[sku].reserved += qty

            allocation_id = f"p3-alloc-{uuid4().hex[:8]}"
            alloc = {
                "allocation_id": allocation_id,
                "appointment_id": payload.appointment_id,
                "idempotency_key": payload.idempotency_key,
                "lines": [line.model_dump() for line in payload.lines],
                "staff_approved": True,
                "approved_by": actor_id,
                "status": "reserved",
                "notes": payload.notes,
                "created_at": _utc_now(),
                "replayed": False,
            }
            self._allocations[allocation_id] = alloc
            self._allocations_by_idem[payload.idempotency_key] = alloc
            appt["allocation_id"] = allocation_id
            self._log(
                "package_allocated",
                actor_id,
                {"allocation_id": allocation_id, "appointment_id": payload.appointment_id},
            )
            return dict(alloc)

    # --- PR 12: Fulfillment, Partial Service, Follow-up, Idempotency & Manifest ---

    def record_fulfillment(
        self, payload: Phase3FulfillmentRequest, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        with self._lock:
            existing = self._fulfillments_by_idem.get(payload.idempotency_key)
            if existing is not None:
                return {**existing, "replayed": True}

            appt = self._appointments.get(payload.appointment_id)
            if appt is None:
                raise Phase3Error(404, f"Appointment '{payload.appointment_id}' not found.")
            if appt["status"] in {"cancelled", "no_show"}:
                raise Phase3Error(409, f"Cannot fulfill appointment in status '{appt['status']}'.")
            if appt.get("fulfillment_id"):
                raise Phase3Error(409, f"Appointment '{payload.appointment_id}' is already fulfilled.")

            alloc_id = appt.get("allocation_id")
            reserved_by_sku: dict[str, int] = {}
            if alloc_id and alloc_id in self._allocations:
                alloc = self._allocations[alloc_id]
                if alloc["status"] == "reserved":
                    for line in alloc["lines"]:
                        reserved_by_sku[line["sku"]] = reserved_by_sku.get(line["sku"], 0) + line["quantity"]

            # Validate stock availability for actual distributed quantities
            for line in payload.lines:
                stock = self._stock.get(line.sku)
                if stock is None:
                    raise Phase3Error(404, f"SKU '{line.sku}' not found in inventory.")
                reserved_for_appt = reserved_by_sku.get(line.sku, 0)
                max_distributable = stock.available + reserved_for_appt
                if line.distributed_quantity > max_distributable:
                    raise Phase3Error(
                        409,
                        f"Cannot distribute {line.distributed_quantity} of '{line.sku}'; max distributable is {max_distributable}.",
                    )

            # Release appointment's reservation and decrement on_hand atomically
            for sku, res_qty in reserved_by_sku.items():
                self._stock[sku].reserved = max(0, self._stock[sku].reserved - res_qty)
            if alloc_id and alloc_id in self._allocations:
                self._allocations[alloc_id]["status"] = "fulfilled"

            total_distributed = 0
            total_unmet = 0
            for line in payload.lines:
                stock = self._stock[line.sku]
                stock.on_hand -= line.distributed_quantity
                stock.distributed_out += line.distributed_quantity
                total_distributed += line.distributed_quantity
                total_unmet += line.unmet_quantity

            fulfillment_status: Literal["completed", "partial"] = (
                "partial" if (total_unmet > 0 or payload.follow_up_required) else "completed"
            )
            fulfillment_id = f"p3-fulf-{uuid4().hex[:8]}"
            record = {
                "fulfillment_id": fulfillment_id,
                "appointment_id": payload.appointment_id,
                "household_id": appt["household_id"],
                "idempotency_key": payload.idempotency_key,
                "status": fulfillment_status,
                "lines": [line.model_dump() for line in payload.lines],
                "total_distributed": total_distributed,
                "total_unmet": total_unmet,
                "follow_up_required": payload.follow_up_required or total_unmet > 0,
                "follow_up_notes": payload.follow_up_notes,
                "fulfilled_by": actor_id,
                "fulfilled_at": _utc_now(),
                "replayed": False,
            }
            self._fulfillments[fulfillment_id] = record
            self._fulfillments_by_idem[payload.idempotency_key] = record
            appt["status"] = fulfillment_status
            appt["fulfillment_id"] = fulfillment_id

            self._household_history.setdefault(appt["household_id"], []).append(
                {
                    "fulfillment_id": fulfillment_id,
                    "appointment_id": payload.appointment_id,
                    "status": fulfillment_status,
                    "total_distributed": total_distributed,
                    "total_unmet": total_unmet,
                    "follow_up_required": record["follow_up_required"],
                    "fulfilled_at": record["fulfilled_at"],
                }
            )
            self._log(
                "fulfillment_recorded",
                actor_id,
                {
                    "fulfillment_id": fulfillment_id,
                    "status": fulfillment_status,
                    "total_distributed": total_distributed,
                    "total_unmet": total_unmet,
                },
            )
            return dict(record)

    def get_household_history(self, household_id: str) -> dict[str, Any]:
        with self._lock:
            entries = list(self._household_history.get(household_id, []))
            return {"household_id": household_id, "count": len(entries), "history": entries}

    def generate_printable_manifest(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise Phase3Error(404, f"Session '{session_id}' not found.")
            appts = [a for a in self._appointments.values() if a["session_id"] == session_id]
            lines = [
                f"HARBORLIGHT BIG BEAR — PRINTABLE DISTRIBUTION MANIFEST",
                f"Session: {session['name']} ({session['session_date']} {session['window_start']}-{session['window_end']})",
                f"Location: {session['location']} | Capacity: {session['capacity']}",
                "-" * 72,
            ]
            for idx, appt in enumerate(appts, start=1):
                lines.append(
                    f"{idx}. Household {appt['household_id']} | Size: {appt['household_size']} "
                    f"| Status: {appt['status']} | Walk-in: {'Yes' if appt['is_walk_in'] else 'No'}"
                )
            if not appts:
                lines.append("(No households scheduled in this session.)")
            return {
                "session_id": session_id,
                "generated_at": _utc_now(),
                "household_count": len(appts),
                "printable_text": "\n".join(lines),
            }

    # --- PR 13 (Conditional): Delivery & Food Rescue ---

    def create_delivery_task(
        self, payload: Phase3DeliveryCreateRequest, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        if not payload.recipient_consent:
            raise Phase3Error(400, "Recipient consent is required before creating a delivery task.")
        with self._lock:
            if payload.appointment_id not in self._appointments:
                raise Phase3Error(404, f"Appointment '{payload.appointment_id}' not found.")
            delivery_id = f"p3-deliv-{uuid4().hex[:8]}"
            task = {
                "delivery_id": delivery_id,
                "appointment_id": payload.appointment_id,
                "household_id": payload.household_id,
                "recipient_consent": True,
                "household_address": payload.household_address,
                "assigned_driver": payload.assigned_driver,
                "stop_order": payload.stop_order,
                "status": "scheduled",
                "attempts": 0,
                "proof_note": "",
                "reschedule_window": None,
                "created_by": actor_id,
                "created_at": _utc_now(),
            }
            self._deliveries[delivery_id] = task
            self._log("delivery_task_created", actor_id, {"delivery_id": delivery_id, "stop_order": payload.stop_order})
            return self._redact_delivery_for_role(task, actor_role)

    def _redact_delivery_for_role(self, task: dict[str, Any], actor_role: str) -> dict[str, Any]:
        view = dict(task)
        if actor_role.lower() not in ADDRESS_AUTHORIZED_ROLES:
            view["household_address"] = "[REDACTED — role-scoped address]"
        return view

    def get_delivery_task(self, delivery_id: str, *, actor_role: str) -> dict[str, Any]:
        with self._lock:
            task = self._deliveries.get(delivery_id)
            if task is None:
                raise Phase3Error(404, f"Delivery task '{delivery_id}' not found.")
            return self._redact_delivery_for_role(task, actor_role)

    def update_delivery_outcome(
        self,
        delivery_id: str,
        payload: Phase3DeliveryOutcomeRequest,
        *,
        actor_id: str,
        actor_role: str,
    ) -> dict[str, Any]:
        if actor_role.lower() not in ADDRESS_AUTHORIZED_ROLES:
            raise Phase3Error(403, f"Role '{actor_role}' is not authorized to update delivery outcomes.")
        with self._lock:
            task = self._deliveries.get(delivery_id)
            if task is None:
                raise Phase3Error(404, f"Delivery task '{delivery_id}' not found.")
            task["attempts"] += 1
            task["status"] = payload.outcome
            task["proof_note"] = payload.proof_note
            task["reschedule_window"] = payload.reschedule_window
            task["updated_by"] = actor_id
            task["updated_at"] = _utc_now()
            # Failed attempt or reschedule must NEVER mark the appointment as completed.
            if payload.outcome == "failed_attempt":
                appt = self._appointments.get(task["appointment_id"])
                if appt and appt["status"] == "completed":
                    appt["status"] = "partial"
            self._log(
                "delivery_outcome_updated",
                actor_id,
                {"delivery_id": delivery_id, "outcome": payload.outcome, "attempts": task["attempts"]},
            )
            return self._redact_delivery_for_role(task, actor_role)

    def record_food_rescue(
        self, payload: Phase3FoodRescueRequest, *, actor_id: str, actor_role: str
    ) -> dict[str, Any]:
        self._require_staff(actor_role)
        if payload.accepted_quantity > payload.picked_up_quantity:
            raise Phase3Error(422, "accepted_quantity cannot exceed picked_up_quantity.")
        with self._lock:
            existing = self._food_rescues_by_idem.get(payload.idempotency_key)
            if existing is not None:
                return {**existing, "replayed": True}

            posted_qty = payload.accepted_quantity if payload.inspection_passed else 0
            if posted_qty > 0:
                stock = self._stock.get(payload.sku)
                if stock is None:
                    self._stock[payload.sku] = _StockRecord(
                        sku=payload.sku,
                        item_name=payload.item_name,
                        unit=payload.unit,
                        on_hand=posted_qty,
                        reserved=0,
                        initial_on_hand=0,
                        posted_in=posted_qty,
                    )
                else:
                    stock.on_hand += posted_qty
                    stock.posted_in += posted_qty

            rescue_id = f"p3-resc-{uuid4().hex[:8]}"
            record = {
                "rescue_id": rescue_id,
                "idempotency_key": payload.idempotency_key,
                "donor_name": payload.donor_name,
                "pickup_window": payload.pickup_window,
                "sku": payload.sku,
                "picked_up_quantity": payload.picked_up_quantity,
                "accepted_quantity": payload.accepted_quantity,
                "posted_quantity": posted_qty,
                "inspection_passed": payload.inspection_passed,
                "inspection_notes": payload.inspection_notes,
                "recorded_by": actor_id,
                "recorded_at": _utc_now(),
                "replayed": False,
            }
            self._food_rescues[rescue_id] = record
            self._food_rescues_by_idem[payload.idempotency_key] = record
            self._log("food_rescue_recorded", actor_id, {"rescue_id": rescue_id, "posted_quantity": posted_qty})
            return dict(record)

    # --- Readiness & Governance Overview ---

    def get_readiness_report(self) -> dict[str, Any]:
        reconciliation = self.get_stock_reconciliation()
        with self._lock:
            controls = [
                {
                    "id": "PR-10",
                    "name": "Server-side session capacity, waitlist, walk-ins & cancel/no-show release",
                    "status": "enforced",
                },
                {
                    "id": "PR-11",
                    "name": "Approved package templates, staff-approved allocation & atomic reservation",
                    "status": "enforced",
                },
                {
                    "id": "PR-12",
                    "name": "Idempotent full/partial fulfillment, unmet need follow-up & printable manifest",
                    "status": "enforced",
                },
                {
                    "id": "PR-13",
                    "name": "Conditional delivery (role-scoped addresses, consent) & food rescue posting",
                    "status": "enforced",
                },
            ]
            return {
                "phase": "Phase 3 — Distribution and fulfillment (PR 1.39)",
                "reconciled": reconciliation["reconciled"],
                "session_count": len(self._sessions),
                "appointment_count": len(self._appointments),
                "template_count": len(self._templates),
                "allocation_count": len(self._allocations),
                "fulfillment_count": len(self._fulfillments),
                "delivery_count": len(self._deliveries),
                "food_rescue_count": len(self._food_rescues),
                "controls": controls,
            }


phase3_service = Phase3DistributionFulfillmentService()
