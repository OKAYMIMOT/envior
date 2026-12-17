"""Pydantic domain models for PR QA-27 Food Safety Management."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class EquipmentType(str, Enum):
    REFRIGERATOR = "refrigerator"
    FREEZER = "freezer"


class EquipmentStatus(str, Enum):
    ACTIVE = "active"
    MAINTENANCE = "maintenance"
    OUT_OF_SERVICE = "out_of_service"


class InspectionType(str, Enum):
    RECEIVING = "receiving"
    STORAGE = "storage"


class InspectionOutcome(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    CONDITIONAL = "conditional"


class IncidentSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AlertSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class EquipmentCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    equipment_type: EquipmentType
    location: str = Field(..., min_length=1, max_length=120)
    min_temp_f: float = Field(..., description="Configured minimum safe temperature (F)")
    max_temp_f: float = Field(..., description="Configured maximum safe temperature (F)")
    inspection_interval_hours: int = Field(default=4, ge=1, le=168)
    procedure_ref: str = Field(
        default="SOP-FS-001",
        min_length=1,
        max_length=80,
        description="Approved organizational procedure reference",
    )
    created_by: str = Field(..., min_length=1, max_length=80)

    @model_validator(mode="after")
    def validate_thresholds(self) -> "EquipmentCreate":
        if self.min_temp_f >= self.max_temp_f:
            raise ValueError("min_temp_f must be strictly less than max_temp_f")
        return self


class EquipmentRecord(BaseModel):
    id: str
    name: str
    equipment_type: EquipmentType
    location: str
    min_temp_f: float
    max_temp_f: float
    inspection_interval_hours: int
    procedure_ref: str
    status: EquipmentStatus = EquipmentStatus.ACTIVE
    created_by: str
    created_at: datetime


class TemperatureReadingCreate(BaseModel):
    equipment_id: str = Field(..., min_length=1)
    temperature_f: float
    recorded_by: str = Field(..., min_length=1, max_length=80)
    recorded_at: datetime | None = None
    notes: str = Field(default="", max_length=500)


class TemperatureReadingRecord(BaseModel):
    id: str
    equipment_id: str
    temperature_f: float
    min_temp_f: float
    max_temp_f: float
    out_of_range: bool
    recorded_by: str
    recorded_at: datetime
    notes: str
    alert_id: str | None = None


class CorrectiveActionCreate(BaseModel):
    reference_type: str = Field(
        ..., pattern="^(temperature_reading|inspection|incident|quarantine|recall)$"
    )
    reference_id: str = Field(..., min_length=1)
    action_taken: str = Field(..., min_length=1, max_length=1000)
    performed_by: str = Field(..., min_length=1, max_length=80)
    resolved: bool = True


class CorrectiveActionRecord(BaseModel):
    id: str
    reference_type: str
    reference_id: str
    action_taken: str
    performed_by: str
    resolved: bool
    created_at: datetime


class InspectionCreate(BaseModel):
    inspection_type: InspectionType
    inspector: str = Field(..., min_length=1, max_length=80)
    outcome: InspectionOutcome
    lot_id: str | None = Field(default=None, max_length=80)
    location: str = Field(default="Main Pantry", max_length=120)
    temperature_f: float | None = None
    schedule_ref: str = Field(default="SOP-INSP-001", max_length=80)
    notes: str = Field(default="", max_length=1000)


class InspectionRecord(BaseModel):
    id: str
    inspection_type: InspectionType
    inspector: str
    outcome: InspectionOutcome
    lot_id: str | None
    location: str
    temperature_f: float | None
    schedule_ref: str
    notes: str
    created_at: datetime
    alert_id: str | None = None


class CleaningChecklistCreate(BaseModel):
    area: str = Field(..., min_length=1, max_length=120)
    completed_by: str = Field(..., min_length=1, max_length=80)
    checklist_items: dict[str, bool] = Field(..., min_length=1)
    schedule_ref: str = Field(default="SOP-CLEAN-001", max_length=80)
    notes: str = Field(default="", max_length=500)


class CleaningChecklistRecord(BaseModel):
    id: str
    area: str
    completed_by: str
    checklist_items: dict[str, bool]
    all_passed: bool
    schedule_ref: str
    notes: str
    created_at: datetime


class FoodSafetyIncidentCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    severity: IncidentSeverity
    description: str = Field(..., min_length=1, max_length=2000)
    reported_by: str = Field(..., min_length=1, max_length=80)
    affected_lot_ids: list[str] = Field(default_factory=list)


class FoodSafetyIncidentRecord(BaseModel):
    id: str
    title: str
    severity: IncidentSeverity
    description: str
    reported_by: str
    affected_lot_ids: list[str]
    status: str = "open"
    created_at: datetime
    alert_id: str | None = None


class QuarantineCreate(BaseModel):
    lot_id: str = Field(..., min_length=1, max_length=80)
    reason: str = Field(..., min_length=1, max_length=500)
    initiated_by: str = Field(..., min_length=1, max_length=80)


class QuarantineRelease(BaseModel):
    released_by: str = Field(..., min_length=1, max_length=80)
    resolution_notes: str = Field(..., min_length=1, max_length=500)


class QuarantineRecord(BaseModel):
    id: str
    lot_id: str
    reason: str
    initiated_by: str
    active: bool = True
    created_at: datetime
    released_by: str | None = None
    released_at: datetime | None = None
    resolution_notes: str | None = None


class RecallCreate(BaseModel):
    lot_id: str = Field(..., min_length=1, max_length=80)
    recall_notice_ref: str = Field(..., min_length=1, max_length=120)
    reason: str = Field(..., min_length=1, max_length=500)
    initiated_by: str = Field(..., min_length=1, max_length=80)


class RecallRecord(BaseModel):
    id: str
    lot_id: str
    recall_notice_ref: str
    reason: str
    initiated_by: str
    active: bool = True
    created_at: datetime


class FoodSafetyAlert(BaseModel):
    id: str
    alert_type: str
    severity: AlertSeverity
    message: str
    entity_type: str
    entity_id: str
    acknowledged: bool = False
    acknowledged_by: str | None = None
    created_at: datetime


class AlertAcknowledge(BaseModel):
    acknowledged_by: str = Field(..., min_length=1, max_length=80)


class AuditEntry(BaseModel):
    id: str
    actor: str
    action: str
    entity_type: str
    entity_id: str
    details: dict[str, Any]
    created_at: datetime


class DistributionEligibilityResult(BaseModel):
    lot_id: str
    eligible: bool
    reasons: list[str] = Field(default_factory=list)
