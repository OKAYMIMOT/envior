"""Data models for Donor and Donation Management (PR QA-31)."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Dict, List, Optional
from pydantic import BaseModel, Field

from app.inventory_models import ItemCategory, ItemCondition, UnitOfMeasure


class DonorType(str, Enum):
    INDIVIDUAL = "individual"
    CORPORATE = "corporate"
    GROCERY_PARTNER = "grocery_partner"
    COMMUNITY_GROUP = "community_group"
    FOUNDATION = "foundation"
    FAITH_ORGANIZATION = "faith_organization"
    GOVERNMENT = "government"
    OTHER = "other"


class DonationType(str, Enum):
    FOOD = "food"
    NON_FOOD = "non_food"
    MONETARY = "monetary"


class DonationSource(str, Enum):
    INDIVIDUAL_DROP_OFF = "individual_drop_off"
    CORPORATE_SPONSOR = "corporate_sponsor"
    GROCERY_RESCUE = "grocery_rescue"
    COMMUNITY_DRIVE = "community_drive"
    FOUNDATION_GRANT = "foundation_grant"
    ONLINE_CAMPAIGN = "online_campaign"
    FAITH_PARTNER = "faith_partner"
    OTHER = "other"


class DonationStatus(str, Enum):
    PLEDGED = "pledged"
    RECEIVED = "received"
    PARTIALLY_CONVERTED = "partially_converted"
    CONVERTED = "converted"
    CANCELLED = "cancelled"


class AcknowledgmentType(str, Enum):
    THANK_YOU = "thank_you"
    RECEIPT_OF_GOODS = "receipt_of_goods"
    MONETARY_ACKNOWLEDGMENT = "monetary_acknowledgment"
    TAX_RECEIPT = "tax_receipt"


class DonorCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    donor_type: DonorType = DonorType.INDIVIDUAL
    contact_email: Optional[str] = Field(default=None, max_length=200)
    contact_phone: Optional[str] = Field(default=None, max_length=50)
    organization_name: Optional[str] = Field(default=None, max_length=200)
    mailing_address: Optional[str] = Field(default=None, max_length=300)
    authorized_for_reporting: bool = Field(default=True)
    authorized_for_acknowledgment: bool = Field(default=True)
    notes: Optional[str] = Field(default=None, max_length=500)


class DonorUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    donor_type: Optional[DonorType] = None
    contact_email: Optional[str] = Field(default=None, max_length=200)
    contact_phone: Optional[str] = Field(default=None, max_length=50)
    organization_name: Optional[str] = Field(default=None, max_length=200)
    mailing_address: Optional[str] = Field(default=None, max_length=300)
    authorized_for_reporting: Optional[bool] = None
    authorized_for_acknowledgment: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class Donor(BaseModel):
    id: str
    record_domain: str = "donor_registry"
    name: str
    donor_type: DonorType
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    organization_name: Optional[str] = None
    mailing_address: Optional[str] = None
    authorized_for_reporting: bool = True
    authorized_for_acknowledgment: bool = True
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class DonationLineItemCreate(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    item_name: str = Field(..., min_length=1, max_length=200)
    category: ItemCategory = ItemCategory.OTHER
    quantity: float = Field(..., gt=0)
    unit_of_measure: UnitOfMeasure = UnitOfMeasure.EA
    expiration_date: Optional[date] = None
    storage_location: str = Field(default="RECEIVING-BAY", min_length=1, max_length=100)
    condition: ItemCondition = ItemCondition.GOOD
    lot_number: Optional[str] = Field(default=None, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=500)


class DonationLineItem(BaseModel):
    id: str
    sku: str
    item_name: str
    category: ItemCategory
    quantity: float
    unit_of_measure: UnitOfMeasure
    expiration_date: Optional[date] = None
    storage_location: str
    condition: ItemCondition
    lot_number: Optional[str] = None
    notes: Optional[str] = None
    converted_to_inventory: bool = False
    inventory_lot_id: Optional[str] = None
    inventory_movement_id: Optional[str] = None
    converted_at: Optional[datetime] = None


class DonationCreate(BaseModel):
    donor_id: str = Field(..., min_length=1, max_length=64)
    donation_type: DonationType
    donation_source: DonationSource = DonationSource.INDIVIDUAL_DROP_OFF
    source_detail: Optional[str] = Field(default=None, max_length=200)
    items: List[DonationLineItemCreate] = Field(default_factory=list)
    monetary_amount_usd: Optional[float] = Field(default=None, gt=0)
    currency: str = Field(default="USD", min_length=3, max_length=10)
    payment_method: Optional[str] = Field(default=None, max_length=100)
    payment_reference: Optional[str] = Field(default=None, max_length=100)
    fund_designation: Optional[str] = Field(default=None, max_length=150)
    receive_immediately: bool = Field(default=True)
    received_by: str = Field(default="intake_staff", min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=500)


class DonationReceiveRequest(BaseModel):
    received_by: str = Field(..., min_length=1, max_length=100)
    receiving_notes: Optional[str] = Field(default=None, max_length=500)


class InventoryConversionRequest(BaseModel):
    actor: str = Field(..., min_length=1, max_length=100)
    line_item_ids: Optional[List[str]] = None
    default_storage_location: Optional[str] = Field(default=None, max_length=100)


class AcknowledgmentRequest(BaseModel):
    acknowledgment_type: AcknowledgmentType = AcknowledgmentType.THANK_YOU
    authorized_by: str = Field(..., min_length=1, max_length=100)
    channel: str = Field(default="email", min_length=1, max_length=50)
    message: Optional[str] = Field(default=None, max_length=1000)
    approved_tax_process_enabled: bool = Field(default=False)
    approved_process_reference: Optional[str] = Field(default=None, max_length=150)


class DonorAcknowledgment(BaseModel):
    id: str
    donation_id: str
    donor_id: str
    acknowledgment_type: AcknowledgmentType
    authorized_by: str
    channel: str
    message: str
    tax_deductibility_determined: bool = False
    tax_receipt_issued: bool = False
    approved_process_reference: Optional[str] = None
    disclaimer: str
    issued_at: datetime


class Donation(BaseModel):
    id: str
    donor_id: str
    donor_name: str
    donation_type: DonationType
    donation_source: DonationSource
    source_detail: Optional[str] = None
    status: DonationStatus
    items: List[DonationLineItem] = Field(default_factory=list)
    monetary_amount_usd: Optional[float] = None
    currency: str = "USD"
    payment_method: Optional[str] = None
    payment_reference: Optional[str] = None
    fund_designation: Optional[str] = None
    received_by: Optional[str] = None
    received_at: Optional[datetime] = None
    receiving_notes: Optional[str] = None
    acknowledgment_ids: List[str] = Field(default_factory=list)
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class InventoryReconciliationItem(BaseModel):
    donation_id: str
    line_item_id: str
    sku: str
    donated_quantity: float
    inventory_lot_id: Optional[str] = None
    inventory_movement_id: Optional[str] = None
    movement_quantity_delta: Optional[float] = None
    reconciled: bool
    discrepancy_reason: Optional[str] = None


class DonationReport(BaseModel):
    generated_at: datetime
    total_donors: int
    authorized_reporting_donors: int
    total_donations: int
    counts_by_type: Dict[str, int]
    counts_by_source: Dict[str, int]
    counts_by_status: Dict[str, int]
    total_monetary_usd: float
    total_food_units: float
    total_non_food_units: float
    converted_line_items: int
    unconverted_line_items: int
    inventory_reconciled: bool
    reconciliation_discrepancies: List[InventoryReconciliationItem]
    authorized_donor_summaries: List[Dict[str, object]]
