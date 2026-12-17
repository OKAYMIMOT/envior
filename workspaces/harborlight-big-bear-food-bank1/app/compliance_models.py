"""Data models for PR QA-29 — USDA, TEFAP and Compliance Support."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


LEGAL_COMPLIANCE_DISCLAIMER = (
    "Harborlight software features support operational recordkeeping and audit readiness; "
    "presence of a software capability does not by itself constitute legal or regulatory compliance."
)


class ProgramCode(str, Enum):
    TEFAP = "tefap"
    USDA_COMMODITY = "usda_commodity"
    CSFP = "csfp"
    CALFOOD = "calfood"
    PRIVATE_DONATION = "private_donation"


class ApplicabilityStatus(str, Enum):
    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"
    PENDING_ORG_CONFIRMATION = "pending_org_confirmation"


class ProgramDetermination(BaseModel):
    program_code: ProgramCode
    program_name: str
    governing_body: str
    applicability: ApplicabilityStatus
    rationale: str
    agreement_reference: Optional[str] = None
    retention_years: int = Field(default=3, ge=1, le=10)
    updated_by: str = "qa-23-baseline"
    updated_at: datetime


class ProgramDeterminationUpdate(BaseModel):
    applicability: ApplicabilityStatus
    rationale: str = Field(..., min_length=3, max_length=500)
    agreement_reference: Optional[str] = Field(default=None, max_length=200)
    retention_years: int = Field(default=3, ge=1, le=10)
    updated_by: str = Field(default="compliance_officer", min_length=1, max_length=100)


class RequirementMapping(BaseModel):
    requirement_id: str
    program_code: ProgramCode
    governing_reference: str
    requirement_summary: str
    feature_module: str
    api_endpoint: str
    verification_method: str
    disclaimer: str = LEGAL_COMPLIANCE_DISCLAIMER


class DistributionRecordCreate(BaseModel):
    distribution_date: date
    program_code: ProgramCode
    site_name: str = Field(..., min_length=1, max_length=150)
    household_code: str = Field(..., min_length=1, max_length=64)
    household_size: int = Field(..., ge=1, le=30)
    is_new_household: bool = False
    pounds_distributed: float = Field(..., gt=0)
    residency_attested: bool = True
    income_self_attested: bool = True
    proxy_pickup: bool = False
    recorded_by: str = Field(default="pantry_staff", min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=500)


class DistributionRecord(DistributionRecordCreate):
    id: str
    recorded_at: datetime


class HouseholdDocumentationCreate(BaseModel):
    household_code: str = Field(..., min_length=1, max_length=64)
    program_code: ProgramCode
    self_attestation_signed: bool = True
    residency_confirmed: bool = True
    proxy_authorization_on_file: bool = False
    proof_of_income_required: bool = False
    verified_by: str = Field(default="intake_staff", min_length=1, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=500)


class HouseholdDocumentationRecord(HouseholdDocumentationCreate):
    id: str
    verified_at: datetime


class ComplianceNotice(BaseModel):
    notice_id: str
    program_code: ProgramCode
    title: str
    languages: List[str]
    posted_location: Optional[str] = None
    verified_posted: bool = False
    last_verified_at: Optional[datetime] = None
    verified_by: Optional[str] = None


class NoticeVerifyRequest(BaseModel):
    posted_location: str = Field(..., min_length=1, max_length=200)
    verified_by: str = Field(default="site_lead", min_length=1, max_length=100)


class CivilRightsTrainingCreate(BaseModel):
    staff_name: str = Field(..., min_length=1, max_length=150)
    role: str = Field(..., min_length=1, max_length=100)
    program_code: ProgramCode = ProgramCode.TEFAP
    completed_date: date
    expires_date: date
    trainer_or_source: str = Field(..., min_length=1, max_length=200)
    certificate_ref: Optional[str] = Field(default=None, max_length=100)


class CivilRightsTrainingRecord(CivilRightsTrainingCreate):
    id: str
    recorded_at: datetime


class ProgramInventoryTagCreate(BaseModel):
    lot_id: str = Field(..., min_length=1, max_length=100)
    sku: str = Field(..., min_length=1, max_length=64)
    item_name: str = Field(..., min_length=1, max_length=200)
    program_code: ProgramCode
    usda_material_code: Optional[str] = Field(default=None, max_length=64)
    commodity_lot_ref: Optional[str] = Field(default=None, max_length=100)
    pounds: float = Field(..., gt=0)
    storage_location: str = Field(..., min_length=1, max_length=100)
    tagged_by: str = Field(default="inventory_lead", min_length=1, max_length=100)


class ProgramInventoryTag(ProgramInventoryTagCreate):
    id: str
    tagged_at: datetime


class MonthlyComplianceReport(BaseModel):
    program_code: ProgramCode
    period: str
    applicability: ApplicabilityStatus
    total_distributions: int
    unique_households: int
    new_households: int
    returning_households: int
    total_individuals_served: int
    total_pounds_distributed: float
    tagged_inventory_lots: int
    tagged_inventory_pounds: float
    notices_verified: int
    notices_total: int
    staff_with_current_training: int
    generated_at: datetime
    disclaimer: str = LEGAL_COMPLIANCE_DISCLAIMER
