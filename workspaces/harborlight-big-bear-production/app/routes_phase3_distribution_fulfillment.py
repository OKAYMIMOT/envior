"""FastAPI API routes for PR 1.39 — Phase 3: Distribution and fulfillment."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query

from app.phase3_distribution_fulfillment import (
    Phase3AllocationRequest,
    Phase3AppointmentCreateRequest,
    Phase3DeliveryCreateRequest,
    Phase3DeliveryOutcomeRequest,
    Phase3Error,
    Phase3FoodRescueRequest,
    Phase3FulfillmentRequest,
    Phase3RescheduleRequest,
    Phase3SessionCreateRequest,
    Phase3StockUpsertRequest,
    Phase3TemplateCreateRequest,
    phase3_service,
)


router = APIRouter(prefix="/api/v1/phase3", tags=["phase3-distribution-fulfillment"])


def _to_http_error(exc: Phase3Error) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/overview")
def phase3_overview() -> dict[str, Any]:
    return phase3_service.get_readiness_report()


@router.post("/stock", status_code=201)
def upsert_stock(
    payload: Phase3StockUpsertRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.upsert_stock(payload, actor_id=x_actor_id, actor_role=x_actor_role)
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/stock/reconciliation")
def stock_reconciliation() -> dict[str, Any]:
    return phase3_service.get_stock_reconciliation()


@router.post("/sessions", status_code=201)
def create_session(
    payload: Phase3SessionCreateRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.create_session(payload, actor_id=x_actor_id, actor_role=x_actor_role)
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/sessions/{session_id}/roster")
def get_session_roster(session_id: str) -> dict[str, Any]:
    try:
        return phase3_service.get_session_roster(session_id)
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/sessions/{session_id}/manifest")
def get_printable_manifest(session_id: str) -> dict[str, Any]:
    try:
        return phase3_service.generate_printable_manifest(session_id)
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/appointments", status_code=201)
def book_appointment(
    payload: Phase3AppointmentCreateRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.book_appointment(payload, actor_id=x_actor_id, actor_role=x_actor_role)
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/appointments/{appointment_id}/checkin")
def checkin_appointment(
    appointment_id: str,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.checkin_appointment(
            appointment_id, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/appointments/{appointment_id}/cancel")
def cancel_appointment(
    appointment_id: str,
    reason: str = Query(default="household_cancelled"),
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.cancel_appointment(
            appointment_id, reason=reason, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/appointments/{appointment_id}/no-show")
def mark_no_show(
    appointment_id: str,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.mark_no_show(
            appointment_id, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/appointments/{appointment_id}/reschedule")
def reschedule_appointment(
    appointment_id: str,
    payload: Phase3RescheduleRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.reschedule_appointment(
            appointment_id, payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/templates", status_code=201)
def create_template(
    payload: Phase3TemplateCreateRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.create_template(payload, actor_id=x_actor_id, actor_role=x_actor_role)
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/templates/suggest")
def suggest_package(household_size: int = Query(..., ge=1)) -> dict[str, Any]:
    try:
        return phase3_service.suggest_package(household_size)
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/allocations", status_code=201)
def allocate_package(
    payload: Phase3AllocationRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.allocate_package(payload, actor_id=x_actor_id, actor_role=x_actor_role)
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/fulfillments", status_code=201)
def record_fulfillment(
    payload: Phase3FulfillmentRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.record_fulfillment(
            payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/households/{household_id}/history")
def get_household_history(household_id: str) -> dict[str, Any]:
    return phase3_service.get_household_history(household_id)


@router.post("/deliveries", status_code=201)
def create_delivery_task(
    payload: Phase3DeliveryCreateRequest,
    x_actor_id: str = Header(default="coord-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="coordinator", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.create_delivery_task(
            payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.get("/deliveries/{delivery_id}")
def get_delivery_task(
    delivery_id: str,
    x_actor_role: str = Header(default="volunteer", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.get_delivery_task(delivery_id, actor_role=x_actor_role)
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/deliveries/{delivery_id}/outcome")
def update_delivery_outcome(
    delivery_id: str,
    payload: Phase3DeliveryOutcomeRequest,
    x_actor_id: str = Header(default="driver-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="driver", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.update_delivery_outcome(
            delivery_id, payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc


@router.post("/food-rescues", status_code=201)
def record_food_rescue(
    payload: Phase3FoodRescueRequest,
    x_actor_id: str = Header(default="staff-1", alias="X-Actor-ID"),
    x_actor_role: str = Header(default="staff", alias="X-Actor-Role"),
) -> dict[str, Any]:
    try:
        return phase3_service.record_food_rescue(
            payload, actor_id=x_actor_id, actor_role=x_actor_role
        )
    except Phase3Error as exc:
        raise _to_http_error(exc) from exc
