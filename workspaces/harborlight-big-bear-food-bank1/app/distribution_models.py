"""Data models for Distribution Package Builder (PR QA-28)."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field

from app.inventory_models import ItemCategory


class EventStatus(str, Enum):
    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class PackageStatus(str, Enum):
    PREPARED = "prepared"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    CANCELLED = "cancelled"


class LineFulfillmentStatus(str, Enum):
    FULFILLED = "fulfilled"
    PARTIAL = "partial"
    SHORTAGE = "shortage"
    SUBSTITUTED = "substituted"


class DistributionLocationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    address: str = Field(..., min_length=1, max_length=300)
    capacity_households: int = Field(default=100, ge=1)
    active: bool = True
    notes: Optional[str] = Field(default=None, max_length=500)


class DistributionLocation(BaseModel):
    id: str
    name: str
    address: str
    capacity_households: int
    active: bool = True
    notes: Optional[str] = None
    created_at: datetime


class DistributionScheduleCreate(BaseModel):
    location_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1, max_length=200)
    day_of_week: str = Field(..., min_length=1, max_length=32)
    start_time: str = Field(..., min_length=1, max_length=16)
    end_time: str = Field(..., min_length=1, max_length=16)
    recurrence: str = Field(default="weekly", max_length=64)
    active: bool = True


class DistributionSchedule(BaseModel):
    id: str
    location_id: str
    name: str
    day_of_week: str
    start_time: str
    end_time: str
    recurrence: str
    active: bool = True
    created_at: datetime


class DistributionEventCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    location_id: str = Field(..., min_length=1)
    schedule_id: Optional[str] = None
    event_date: date
    target_households: int = Field(default=50, ge=1)
    notes: Optional[str] = Field(default=None, max_length=500)


class DistributionEvent(BaseModel):
    id: str
    name: str
    location_id: str
    schedule_id: Optional[str] = None
    event_date: date
    target_households: int
    status: EventStatus = EventStatus.SCHEDULED
    notes: Optional[str] = None
    created_at: datetime


class DistributionRuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    sku: Optional[str] = Field(default=None, max_length=64)
    category: Optional[ItemCategory] = None
    base_quantity: float = Field(default=1.0, ge=0)
    per_member_quantity: float = Field(default=0.0, ge=0)
    max_quantity_per_household: float = Field(..., gt=0)
    active: bool = True
    approved_by: str = Field(default="pantry-manager", min_length=1, max_length=100)


class DistributionRule(BaseModel):
    id: str
    name: str
    sku: Optional[str] = None
    category: Optional[ItemCategory] = None
    base_quantity: float
    per_member_quantity: float
    max_quantity_per_household: float
    active: bool = True
    approved_by: str
    created_at: datetime


class PackageTemplateItem(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    item_name: str = Field(..., min_length=1, max_length=200)
    category: ItemCategory = ItemCategory.OTHER
    base_quantity: float = Field(default=1.0, ge=0)
    per_member_quantity: float = Field(default=0.0, ge=0)
    allow_substitution: bool = True
    substitute_skus: List[str] = Field(default_factory=list)


class PackageTemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=500)
    items: List[PackageTemplateItem] = Field(..., min_length=1)
    active: bool = True


class PackageTemplate(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    items: List[PackageTemplateItem]
    active: bool = True
    created_at: datetime


class PackageItemRequest(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    item_name: Optional[str] = Field(default=None, max_length=200)
    category: Optional[ItemCategory] = None
    quantity: Optional[float] = Field(default=None, gt=0)
    base_quantity: Optional[float] = Field(default=None, ge=0)
    per_member_quantity: Optional[float] = Field(default=None, ge=0)
    allow_substitution: bool = True
    substitute_skus: List[str] = Field(default_factory=list)


class PackagePrepareRequest(BaseModel):
    event_id: str = Field(..., min_length=1)
    household_id: str = Field(..., min_length=1, max_length=100)
    household_size: int = Field(..., ge=1, le=30)
    template_id: Optional[str] = None
    items: List[PackageItemRequest] = Field(default_factory=list)
    allow_partial: bool = True
    auto_substitute: bool = True
    actor: str = Field(default="staff", min_length=1, max_length=100)
    as_of_date: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class PackageItemLine(BaseModel):
    line_id: str
    requested_sku: str
    selected_sku: str
    item_name: str
    category: ItemCategory
    requested_quantity: float
    allocated_quantity: float
    shortage_quantity: float
    status: LineFulfillmentStatus
    reservation_id: Optional[str] = None
    allocation_id: Optional[str] = None
    substituted: bool = False
    substitution_reason: Optional[str] = None
    rule_applied_id: Optional[str] = None


class DistributionPackage(BaseModel):
    id: str
    event_id: str
    household_id: str
    household_size: int
    template_id: Optional[str] = None
    status: PackageStatus = PackageStatus.PREPARED
    lines: List[PackageItemLine]
    has_shortages: bool = False
    created_by: str
    created_at: datetime
    completed_by: Optional[str] = None
    completed_at: Optional[datetime] = None
    cancelled_by: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    notes: Optional[str] = None


class SubstitutionRequest(BaseModel):
    substitute_sku: str = Field(..., min_length=1, max_length=64)
    quantity: Optional[float] = Field(default=None, gt=0)
    reason: str = Field(default="Out of stock substitution", min_length=1, max_length=300)
    actor: str = Field(default="staff", min_length=1, max_length=100)
    as_of_date: Optional[date] = None


class CompletePackageRequest(BaseModel):
    actor: str = Field(default="staff", min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=500)


class CancelPackageRequest(BaseModel):
    actor: str = Field(default="staff", min_length=1, max_length=100)
    reason: str = Field(..., min_length=1, max_length=300)


class AvailabilityCheckRequest(BaseModel):
    household_size: int = Field(..., ge=1, le=30)
    template_id: Optional[str] = None
    items: List[PackageItemRequest] = Field(default_factory=list)
    as_of_date: Optional[date] = None


class AvailabilityLineResult(BaseModel):
    sku: str
    requested_quantity: float
    available_quantity: float
    shortage_quantity: float
    can_fulfill: bool
    rule_applied_id: Optional[str] = None


class AvailabilityCheckResponse(BaseModel):
    household_size: int
    all_available: bool
    lines: List[AvailabilityLineResult]


class ReconciliationSkuSummary(BaseModel):
    sku: str
    total_requested: float
    total_allocated: float
    total_shortage: float


class EventReconciliationRequest(BaseModel):
    actor: str = Field(default="staff", min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=500)


class EventReconciliationReport(BaseModel):
    id: str
    event_id: str
    total_packages: int
    prepared_packages: int
    completed_packages: int
    partially_completed_packages: int
    cancelled_packages: int
    total_households_served: int
    total_substitutions: int
    sku_summaries: List[ReconciliationSkuSummary]
    reconciled_by: str
    reconciled_at: datetime
    notes: Optional[str] = None
