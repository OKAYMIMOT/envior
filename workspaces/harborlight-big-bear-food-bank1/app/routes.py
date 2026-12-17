"""FastAPI routes for PR QA-27 Food Safety Management."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request

from .food_safety_models import (
    AlertAcknowledge,
    AuditEntry,
    CleaningChecklistCreate,
    CleaningChecklistRecord,
    CorrectiveActionCreate,
    CorrectiveActionRecord,
    DistributionEligibilityResult,
    EquipmentCreate,
    EquipmentRecord,
    EquipmentType,
    FoodSafetyAlert,
    FoodSafetyIncidentCreate,
    FoodSafetyIncidentRecord,
    InspectionCreate,
    InspectionRecord,
    InspectionType,
    QuarantineCreate,
    QuarantineRecord,
    QuarantineRelease,
    RecallCreate,
    RecallRecord,
    TemperatureReadingCreate,
    TemperatureReadingRecord,
)
from .storage import FoodSafetyStore

router = APIRouter(prefix="/api/v1/food-safety", tags=["Food Safety"])


def _store(request: Request) -> FoodSafetyStore:
    store = getattr(request.app.state, "food_safety_store", None)
    if store is None:
        db_path = os.environ.get(
            "FOOD_SAFETY_DB_PATH",
            str(Path(__file__).resolve().parent.parent / "food_safety.db"),
        )
        store = FoodSafetyStore(db_path)
        request.app.state.food_safety_store = store
    return store


# --- Equipment ---


@router.post("/equipment", response_model=EquipmentRecord, status_code=201)
def create_equipment(payload: EquipmentCreate, request: Request) -> EquipmentRecord:
    return _store(request).create_equipment(payload)


@router.get("/equipment", response_model=list[EquipmentRecord])
def list_equipment(
    request: Request,
    equipment_type: EquipmentType | None = Query(default=None),
) -> list[EquipmentRecord]:
    return _store(request).list_equipment(equipment_type=equipment_type)


@router.get("/equipment/{equipment_id}", response_model=EquipmentRecord)
def get_equipment(equipment_id: str, request: Request) -> EquipmentRecord:
    record = _store(request).get_equipment(equipment_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Equipment not found")
    return record


# --- Temperature Readings ---


@router.post("/temperatures", response_model=TemperatureReadingRecord, status_code=201)
def record_temperature(payload: TemperatureReadingCreate, request: Request) -> TemperatureReadingRecord:
    try:
        return _store(request).record_temperature(payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/temperatures", response_model=list[TemperatureReadingRecord])
def list_temperatures(
    request: Request,
    equipment_id: str | None = Query(default=None),
    out_of_range_only: bool = Query(default=False),
) -> list[TemperatureReadingRecord]:
    return _store(request).list_temperature_readings(
        equipment_id=equipment_id, out_of_range_only=out_of_range_only
    )


# --- Corrective Actions ---


@router.post("/corrective-actions", response_model=CorrectiveActionRecord, status_code=201)
def record_corrective_action(
    payload: CorrectiveActionCreate, request: Request
) -> CorrectiveActionRecord:
    return _store(request).record_corrective_action(payload)


@router.get("/corrective-actions", response_model=list[CorrectiveActionRecord])
def list_corrective_actions(
    request: Request,
    reference_id: str | None = Query(default=None),
) -> list[CorrectiveActionRecord]:
    return _store(request).list_corrective_actions(reference_id=reference_id)


# --- Inspections ---


@router.post("/inspections", response_model=InspectionRecord, status_code=201)
def record_inspection(payload: InspectionCreate, request: Request) -> InspectionRecord:
    return _store(request).record_inspection(payload)


@router.get("/inspections", response_model=list[InspectionRecord])
def list_inspections(
    request: Request,
    inspection_type: InspectionType | None = Query(default=None),
) -> list[InspectionRecord]:
    return _store(request).list_inspections(inspection_type=inspection_type)


# --- Cleaning Checklists ---


@router.post("/cleaning-checklists", response_model=CleaningChecklistRecord, status_code=201)
def record_cleaning_checklist(
    payload: CleaningChecklistCreate, request: Request
) -> CleaningChecklistRecord:
    return _store(request).record_cleaning_checklist(payload)


@router.get("/cleaning-checklists", response_model=list[CleaningChecklistRecord])
def list_cleaning_checklists(request: Request) -> list[CleaningChecklistRecord]:
    return _store(request).list_cleaning_checklists()


# --- Incidents ---


@router.post("/incidents", response_model=FoodSafetyIncidentRecord, status_code=201)
def record_incident(
    payload: FoodSafetyIncidentCreate, request: Request
) -> FoodSafetyIncidentRecord:
    return _store(request).record_incident(payload)


@router.get("/incidents", response_model=list[FoodSafetyIncidentRecord])
def list_incidents(request: Request) -> list[FoodSafetyIncidentRecord]:
    return _store(request).list_incidents()


# --- Quarantine & Recall ---


@router.post("/quarantines", response_model=QuarantineRecord, status_code=201)
def create_quarantine(payload: QuarantineCreate, request: Request) -> QuarantineRecord:
    return _store(request).create_quarantine(payload)


@router.post("/quarantines/{quarantine_id}/release", response_model=QuarantineRecord)
def release_quarantine(
    quarantine_id: str, payload: QuarantineRelease, request: Request
) -> QuarantineRecord:
    try:
        return _store(request).release_quarantine(quarantine_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/quarantines", response_model=list[QuarantineRecord])
def list_quarantines(
    request: Request,
    active_only: bool = Query(default=False),
) -> list[QuarantineRecord]:
    return _store(request).list_quarantines(active_only=active_only)


@router.post("/recalls", response_model=RecallRecord, status_code=201)
def create_recall(payload: RecallCreate, request: Request) -> RecallRecord:
    return _store(request).create_recall(payload)


@router.get("/recalls", response_model=list[RecallRecord])
def list_recalls(
    request: Request,
    active_only: bool = Query(default=False),
) -> list[RecallRecord]:
    return _store(request).list_recalls(active_only=active_only)


# --- Distribution Safety Eligibility Guard ---


@router.get("/lots/{lot_id}/distribution-eligibility", response_model=DistributionEligibilityResult)
def check_distribution_eligibility(
    lot_id: str, request: Request
) -> DistributionEligibilityResult:
    return _store(request).check_distribution_eligibility(lot_id)


# --- Alerts & Audit History ---


@router.get("/alerts", response_model=list[FoodSafetyAlert])
def list_alerts(
    request: Request,
    unacknowledged_only: bool = Query(default=False),
) -> list[FoodSafetyAlert]:
    return _store(request).list_alerts(unacknowledged_only=unacknowledged_only)


@router.post("/alerts/{alert_id}/acknowledge", response_model=FoodSafetyAlert)
def acknowledge_alert(
    alert_id: str, payload: AlertAcknowledge, request: Request
) -> FoodSafetyAlert:
    try:
        return _store(request).acknowledge_alert(alert_id, payload.acknowledged_by)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/audit", response_model=list[AuditEntry])
def list_audit_history(
    request: Request,
    entity_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[AuditEntry]:
    return _store(request).list_audit_history(entity_type=entity_type, limit=limit)
