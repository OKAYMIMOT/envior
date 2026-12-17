"""Data models for Advanced Food Inventory and Traceability (PR QA-26)."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class ItemCategory(str, Enum):
    PRODUCE = "produce"
    DAIRY = "dairy"
    PROTEIN = "protein"
    DRY_GOODS = "dry_goods"
    CANNED = "canned"
    FROZEN = "frozen"
    BEVERAGES = "beverages"
    BAKERY = "bakery"
    HYGIENE = "hygiene"
    OTHER = "other"


class SourceType(str, Enum):
    DONATION = "donation"
    PURCHASE = "purchase"
    USDA = "usda"
    TEFAP = "tefap"
    TRANSFER_IN = "transfer_in"


class UnitOfMeasure(str, Enum):
    EA = "ea"
    LB = "lb"
    KG = "kg"
    OZ = "oz"
    CASE = "case"
    BOX = "box"
    GALLON = "gallon"
    LITER = "liter"
    PACK = "pack"


class ItemCondition(str, Enum):
    GOOD = "good"
    NEAR_EXPIRY = "near_expiry"
    DAMAGED = "damaged"
    SPOILED = "spoiled"
    QUARANTINED = "quarantined"
    RECALLED = "recalled"


class LotStatus(str, Enum):
    AVAILABLE = "available"
    QUARANTINED = "quarantined"
    RECALLED = "recalled"
    DEPLETED = "depleted"


class MovementType(str, Enum):
    RECEIVE = "receive"
    ADJUSTMENT = "adjustment"
    DAMAGE = "damage"
    TRANSFER_OUT = "transfer_out"
    TRANSFER_IN = "transfer_in"
    RESERVE = "reserve"
    RESERVE_RELEASE = "reserve_release"
    ALLOCATE = "allocate"
    RECONCILE = "reconcile"
    QUARANTINE = "quarantine"
    RECALL = "recall"
    STATUS_CHANGE = "status_change"


class InventoryLotCreate(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    item_name: str = Field(..., min_length=1, max_length=200)
    category: ItemCategory = ItemCategory.OTHER
    supplier_name: Optional[str] = Field(default=None, max_length=200)
    donation_source: Optional[str] = Field(default=None, max_length=200)
    source_type: SourceType = SourceType.DONATION
    unit_of_measure: UnitOfMeasure = UnitOfMeasure.EA
    quantity: float = Field(..., gt=0)
    received_at: Optional[datetime] = None
    lot_number: Optional[str] = Field(default=None, max_length=100)
    batch_id: Optional[str] = Field(default=None, max_length=100)
    expiration_date: Optional[date] = None
    storage_location: str = Field(..., min_length=1, max_length=100)
    condition: ItemCondition = ItemCondition.GOOD
    actor: str = Field(default="system", min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=500)


class InventoryLot(BaseModel):
    id: str
    sku: str
    item_name: str
    category: ItemCategory
    supplier_name: Optional[str] = None
    donation_source: Optional[str] = None
    source_type: SourceType
    unit_of_measure: UnitOfMeasure
    quantity_on_hand: float
    quantity_reserved: float = 0.0
    quantity_damaged: float = 0.0
    received_at: datetime
    lot_number: Optional[str] = None
    batch_id: Optional[str] = None
    expiration_date: Optional[date] = None
    storage_location: str
    condition: ItemCondition = ItemCondition.GOOD
    status: LotStatus = LotStatus.AVAILABLE
    version: int = 1
    notes: Optional[str] = None

    @property
    def quantity_available(self) -> float:
        return round(max(0.0, self.quantity_on_hand - self.quantity_reserved), 6)


class InventoryLotResponse(BaseModel):
    id: str
    sku: str
    item_name: str
    category: ItemCategory
    supplier_name: Optional[str] = None
    donation_source: Optional[str] = None
    source_type: SourceType
    unit_of_measure: UnitOfMeasure
    quantity_on_hand: float
    quantity_reserved: float
    quantity_damaged: float
    quantity_available: float
    received_at: datetime
    lot_number: Optional[str] = None
    batch_id: Optional[str] = None
    expiration_date: Optional[date] = None
    storage_location: str
    condition: ItemCondition
    status: LotStatus
    version: int
    notes: Optional[str] = None

    @classmethod
    def from_lot(cls, lot: InventoryLot) -> "InventoryLotResponse":
        return cls(
            id=lot.id,
            sku=lot.sku,
            item_name=lot.item_name,
            category=lot.category,
            supplier_name=lot.supplier_name,
            donation_source=lot.donation_source,
            source_type=lot.source_type,
            unit_of_measure=lot.unit_of_measure,
            quantity_on_hand=lot.quantity_on_hand,
            quantity_reserved=lot.quantity_reserved,
            quantity_damaged=lot.quantity_damaged,
            quantity_available=lot.quantity_available,
            received_at=lot.received_at,
            lot_number=lot.lot_number,
            batch_id=lot.batch_id,
            expiration_date=lot.expiration_date,
            storage_location=lot.storage_location,
            condition=lot.condition,
            status=lot.status,
            version=lot.version,
            notes=lot.notes,
        )


class StockMovement(BaseModel):
    id: str
    lot_id: str
    sku: str
    movement_type: MovementType
    quantity_delta: float
    quantity_before: float
    quantity_after: float
    storage_location: str
    target_location: Optional[str] = None
    actor: str
    reason: Optional[str] = None
    reference_id: Optional[str] = None
    override_authorized_by: Optional[str] = None
    override_reason: Optional[str] = None
    created_at: datetime


class AdjustmentRequest(BaseModel):
    quantity_delta: float = Field(..., description="Positive or negative quantity adjustment")
    reason: str = Field(..., min_length=1, max_length=300)
    actor: str = Field(..., min_length=1, max_length=100)
    expected_version: Optional[int] = None


class DamageRequest(BaseModel):
    quantity: float = Field(..., gt=0)
    reason: str = Field(..., min_length=1, max_length=300)
    actor: str = Field(..., min_length=1, max_length=100)
    mark_condition: ItemCondition = ItemCondition.DAMAGED
    expected_version: Optional[int] = None


class TransferRequest(BaseModel):
    quantity: float = Field(..., gt=0)
    target_location: str = Field(..., min_length=1, max_length=100)
    actor: str = Field(..., min_length=1, max_length=100)
    reason: Optional[str] = Field(default="Stock transfer", max_length=300)
    expected_version: Optional[int] = None


class QuarantineOrRecallRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=300)
    actor: str = Field(..., min_length=1, max_length=100)
    reference_id: Optional[str] = Field(default=None, max_length=100)
    expected_version: Optional[int] = None


class ReservationRequest(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    quantity: float = Field(..., gt=0)
    reference_id: str = Field(..., min_length=1, max_length=100)
    actor: str = Field(..., min_length=1, max_length=100)
    as_of_date: Optional[date] = None
    allow_expired_override: bool = False
    override_authorized_by: Optional[str] = None
    override_reason: Optional[str] = None


class ReservationLine(BaseModel):
    lot_id: str
    lot_number: Optional[str] = None
    expiration_date: Optional[date] = None
    storage_location: str
    quantity: float


class Reservation(BaseModel):
    id: str
    sku: str
    reference_id: str
    total_quantity: float
    lines: List[ReservationLine]
    status: str = "active"  # active, allocated, released
    actor: str
    created_at: datetime
    override_authorized_by: Optional[str] = None
    override_reason: Optional[str] = None


class AllocationRequest(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    quantity: float = Field(..., gt=0)
    reference_id: str = Field(..., min_length=1, max_length=100)
    actor: str = Field(..., min_length=1, max_length=100)
    as_of_date: Optional[date] = None
    allow_expired_override: bool = False
    override_authorized_by: Optional[str] = None
    override_reason: Optional[str] = None


class AllocationLine(BaseModel):
    lot_id: str
    lot_number: Optional[str] = None
    expiration_date: Optional[date] = None
    storage_location: str
    quantity: float


class AllocationResult(BaseModel):
    id: str
    sku: str
    reference_id: str
    total_allocated: float
    lines: List[AllocationLine]
    actor: str
    created_at: datetime
    override_authorized_by: Optional[str] = None
    override_reason: Optional[str] = None


class StockCountItem(BaseModel):
    lot_id: str
    counted_quantity: float = Field(..., ge=0)


class StockCountRequest(BaseModel):
    items: List[StockCountItem] = Field(..., min_length=1)
    actor: str = Field(..., min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=500)


class StockCountVariance(BaseModel):
    lot_id: str
    sku: str
    storage_location: str
    system_quantity: float
    counted_quantity: float
    variance: float


class StockCountRecord(BaseModel):
    id: str
    actor: str
    notes: Optional[str] = None
    variances: List[StockCountVariance]
    reconciled: bool = False
    created_at: datetime
    reconciled_at: Optional[datetime] = None


class ReconcileRequest(BaseModel):
    actor: str = Field(..., min_length=1, max_length=100)
    reason: str = Field(default="Physical inventory reconciliation", max_length=300)
