"""Pydantic models for PR QA-42 — Big Bear Operational Acceptance Testing."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

WorkflowDomain = Literal[
    "operational_requirements",
    "organization_configuration",
    "household_intake",
    "assistance_management",
    "inventory",
    "food_safety",
    "distribution",
    "volunteer_operations",
    "donor_operations",
    "referrals",
    "communications",
    "reporting",
    "ai_assistant_permissions",
    "administrative_controls",
]

VerificationStatus = Literal["pending", "passed", "failed", "blocked"]
BlockerSeverity = Literal["critical", "high", "medium", "low"]
BlockerStatus = Literal["open", "resolved"]
AcceptanceStatus = Literal["in_progress", "blocked", "ready_for_signoff", "accepted"]


class WorkflowVerificationItem(BaseModel):
    """Single operational workflow verification item for Big Bear Food Bank."""

    domain: WorkflowDomain
    title: str
    requirement_ref: str
    expected_route_prefix: str
    status: VerificationStatus = "pending"
    verified_by: str | None = None
    verified_at: datetime | None = None
    evidence_notes: str = ""


class WorkflowVerificationUpdate(BaseModel):
    """Payload to record verification outcome for an operational workflow."""

    status: VerificationStatus
    verified_by: str = Field(..., min_length=1, max_length=120)
    evidence_notes: str = Field(default="", max_length=1000)


class LiveRouteProbeResult(BaseModel):
    """Evidence result from probing mounted FastAPI routes for a domain."""

    domain: WorkflowDomain
    expected_route_prefix: str
    matched_routes: list[str] = Field(default_factory=list)
    mounted: bool


class StaffFeedbackCreate(BaseModel):
    """Payload for recording staff feedback during operational acceptance testing."""

    domain: WorkflowDomain
    staff_name: str = Field(..., min_length=1, max_length=120)
    staff_role: str = Field(default="pantry_staff", min_length=1, max_length=80)
    rating: int = Field(..., ge=1, le=5)
    comments: str = Field(..., min_length=1, max_length=2000)


class StaffFeedbackRecord(StaffFeedbackCreate):
    """Stored staff feedback record."""

    feedback_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AcceptanceBlockerCreate(BaseModel):
    """Payload for logging an acceptance blocker."""

    domain: WorkflowDomain
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=2000)
    severity: BlockerSeverity = "high"
    reported_by: str = Field(..., min_length=1, max_length=120)


class AcceptanceBlockerResolve(BaseModel):
    """Payload for resolving an acceptance blocker."""

    resolution_notes: str = Field(..., min_length=1, max_length=2000)
    resolved_by: str = Field(..., min_length=1, max_length=120)


class AcceptanceBlocker(BaseModel):
    """Tracked operational acceptance blocker."""

    blocker_id: str
    domain: WorkflowDomain
    title: str
    description: str
    severity: BlockerSeverity
    status: BlockerStatus = "open"
    reported_by: str
    resolution_notes: str | None = None
    resolved_by: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    resolved_at: datetime | None = None


class OrganizationalSignoffRequest(BaseModel):
    """Formal Big Bear Food Bank organizational acceptance sign-off request."""

    organization_name: str = Field(default="Big Bear Food Bank", min_length=1, max_length=200)
    signer_name: str = Field(..., min_length=1, max_length=120)
    signer_title: str = Field(..., min_length=1, max_length=120)
    approved: bool = True
    conditions_or_notes: str = Field(default="", max_length=2000)


class OrganizationalSignoff(OrganizationalSignoffRequest):
    """Documented organizational acceptance sign-off record."""

    signed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    verified_domains_count: int
    total_domains_count: int


class AcceptanceSummary(BaseModel):
    """Executive summary of Big Bear Operational Acceptance Testing (PR QA-42)."""

    overall_status: AcceptanceStatus
    total_domains: int
    passed_domains: int
    failed_domains: int
    pending_domains: int
    open_blockers_count: int
    feedback_count: int
    ready_for_signoff: bool
    blocking_reasons: list[str] = Field(default_factory=list)
    signoff: OrganizationalSignoff | None = None
    workflows: list[WorkflowVerificationItem] = Field(default_factory=list)
