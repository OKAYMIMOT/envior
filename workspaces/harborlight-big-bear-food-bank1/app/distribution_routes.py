"""FastAPI routes for Distribution Package Builder (PR QA-28)."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.distribution_models import (
    AvailabilityCheckRequest,
    AvailabilityCheckResponse,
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
    PackagePrepareRequest,
    PackageStatus,
    PackageTemplate,
    PackageTemplateCreate,
    SubstitutionRequest,
)
from app.distribution_service import DistributionError, distribution_service

router = APIRouter(prefix="/api/v1/distributions", tags=["distributions"])


def _handle(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except DistributionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


# ── Locations ──────────────────────────────────────────────────────────────

@router.post("/locations", response_model=DistributionLocation, status_code=201)
def create_location(payload: DistributionLocationCreate) -> DistributionLocation:
    return _handle(distribution_service.create_location, payload)


@router.get("/locations", response_model=List[DistributionLocation])
def list_locations(active_only: bool = Query(default=False)) -> List[DistributionLocation]:
    return distribution_service.list_locations(active_only=active_only)


@router.get("/locations/{location_id}", response_model=DistributionLocation)
def get_location(location_id: str) -> DistributionLocation:
    return _handle(distribution_service.get_location, location_id)


# ── Schedules ──────────────────────────────────────────────────────────────

@router.post("/schedules", response_model=DistributionSchedule, status_code=201)
def create_schedule(payload: DistributionScheduleCreate) -> DistributionSchedule:
    return _handle(distribution_service.create_schedule, payload)


@router.get("/schedules", response_model=List[DistributionSchedule])
def list_schedules(location_id: Optional[str] = Query(default=None)) -> List[DistributionSchedule]:
    return distribution_service.list_schedules(location_id=location_id)


# ── Events ─────────────────────────────────────────────────────────────────

@router.post("/events", response_model=DistributionEvent, status_code=201)
def create_event(payload: DistributionEventCreate) -> DistributionEvent:
    return _handle(distribution_service.create_event, payload)


@router.get("/events", response_model=List[DistributionEvent])
def list_events(status: Optional[EventStatus] = Query(default=None)) -> List[DistributionEvent]:
    return distribution_service.list_events(status=status)


@router.get("/events/{event_id}", response_model=DistributionEvent)
def get_event(event_id: str) -> DistributionEvent:
    return _handle(distribution_service.get_event, event_id)


@router.post("/events/{event_id}/reconcile", response_model=EventReconciliationReport)
def reconcile_event(event_id: str, payload: EventReconciliationRequest) -> EventReconciliationReport:
    return _handle(distribution_service.reconcile_event, event_id, payload)


@router.get("/events/{event_id}/reconciliation", response_model=EventReconciliationReport)
def get_event_reconciliation(event_id: str) -> EventReconciliationReport:
    return _handle(distribution_service.get_reconciliation, event_id)


# ── Approved Distribution Rules ────────────────────────────────────────────

@router.post("/rules", response_model=DistributionRule, status_code=201)
def create_rule(payload: DistributionRuleCreate) -> DistributionRule:
    return _handle(distribution_service.create_rule, payload)


@router.get("/rules", response_model=List[DistributionRule])
def list_rules(active_only: bool = Query(default=True)) -> List[DistributionRule]:
    return distribution_service.list_rules(active_only=active_only)


# ── Package Templates ──────────────────────────────────────────────────────

@router.post("/templates", response_model=PackageTemplate, status_code=201)
def create_template(payload: PackageTemplateCreate) -> PackageTemplate:
    return _handle(distribution_service.create_template, payload)


@router.get("/templates", response_model=List[PackageTemplate])
def list_templates(active_only: bool = Query(default=True)) -> List[PackageTemplate]:
    return distribution_service.list_templates(active_only=active_only)


@router.get("/templates/{template_id}", response_model=PackageTemplate)
def get_template(template_id: str) -> PackageTemplate:
    return _handle(distribution_service.get_template, template_id)


# ── Availability Check ─────────────────────────────────────────────────────

@router.post("/availability", response_model=AvailabilityCheckResponse)
def check_availability(payload: AvailabilityCheckRequest) -> AvailabilityCheckResponse:
    return _handle(distribution_service.check_availability, payload)


# ── Distribution Packages ──────────────────────────────────────────────────

@router.post("/packages", response_model=DistributionPackage, status_code=201)
def prepare_package(payload: PackagePrepareRequest) -> DistributionPackage:
    return _handle(distribution_service.prepare_package, payload)


@router.get("/packages", response_model=List[DistributionPackage])
def list_packages(
    event_id: Optional[str] = Query(default=None),
    household_id: Optional[str] = Query(default=None),
    status: Optional[PackageStatus] = Query(default=None),
) -> List[DistributionPackage]:
    return distribution_service.list_packages(event_id=event_id, household_id=household_id, status=status)


@router.get("/packages/{package_id}", response_model=DistributionPackage)
def get_package(package_id: str) -> DistributionPackage:
    return _handle(distribution_service.get_package, package_id)


@router.post("/packages/{package_id}/lines/{line_id}/substitute", response_model=DistributionPackage)
def substitute_line(package_id: str, line_id: str, payload: SubstitutionRequest) -> DistributionPackage:
    return _handle(distribution_service.substitute_line, package_id, line_id, payload)


@router.post("/packages/{package_id}/complete", response_model=DistributionPackage)
def complete_package(package_id: str, payload: CompletePackageRequest) -> DistributionPackage:
    return _handle(distribution_service.complete_package, package_id, payload)


@router.post("/packages/{package_id}/cancel", response_model=DistributionPackage)
def cancel_package(package_id: str, payload: CancelPackageRequest) -> DistributionPackage:
    return _handle(distribution_service.cancel_package, package_id, payload)
