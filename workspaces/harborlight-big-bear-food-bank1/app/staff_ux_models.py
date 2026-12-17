"""Pydantic models for PR QA-40 — Big Bear Staff Experience and Accessibility."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

StaffRole = Literal[
    "pantry_staff",
    "intake_worker",
    "distribution_lead",
    "inventory_clerk",
    "case_manager",
    "volunteer",
    "admin",
]

FeedbackSeverity = Literal["info", "success", "warning", "error"]
AccessibilityCategory = Literal[
    "keyboard",
    "screen_reader",
    "contrast",
    "responsive",
    "forms",
    "feedback",
]
BlockerStatus = Literal["open", "resolved"]


class NavItem(BaseModel):
    """Simplified navigation item tailored to pantry staff roles."""

    id: str
    label: str
    href: str
    description: str
    roles: list[StaffRole] = Field(default_factory=list)
    shortcut_key: str = ""
    priority: int = 1


class StaffWorkflowStep(BaseModel):
    """Single plain-language step in a guided staff workflow."""

    step_number: int
    title: str
    action_label: str
    route: str
    estimated_seconds: int = 30
    required_fields: list[str] = Field(default_factory=list)
    auto_filled_fields: list[str] = Field(default_factory=list)


class StaffWorkflow(BaseModel):
    """End-to-end pantry staff workflow designed for minimal data entry."""

    workflow_id: str
    title: str
    summary: str
    roles: list[StaffRole] = Field(default_factory=list)
    reduces_entry_notes: str
    steps: list[StaffWorkflowStep] = Field(default_factory=list)


class FormSmartDefaults(BaseModel):
    """Pre-populated defaults and plain-language hints to reduce manual entry."""

    form_id: str
    title: str
    defaults: dict[str, Any] = Field(default_factory=dict)
    field_hints: dict[str, str] = Field(default_factory=dict)
    required_fields: list[str] = Field(default_factory=list)
    optional_fields: list[str] = Field(default_factory=list)


class ErrorTranslationRequest(BaseModel):
    """Request to translate a technical error into plain staff language."""

    error_code: str
    field: str | None = None
    context: str | None = None


class ConfirmationRequest(BaseModel):
    """Request to build a clear, reassuring staff confirmation message."""

    action: str
    subject: str
    next_step: str | None = None


class FriendlyFeedbackMessage(BaseModel):
    """Plain-language error, warning, or confirmation message for pantry staff."""

    code: str
    severity: FeedbackSeverity
    title: str
    plain_language_message: str
    next_step: str
    technical_details_hidden: bool = True


class AccessibilityCheckItem(BaseModel):
    """Individual WCAG / usability verification check."""

    check_id: str
    category: AccessibilityCategory
    criterion: str
    wcag_ref: str
    passed: bool
    evidence: str


class AccessibilityAuditReport(BaseModel):
    """Result of automated accessibility & staff-UX verification."""

    overall_passed: bool
    total_checks: int
    passed_checks: int
    blockers: list[str] = Field(default_factory=list)
    checks: list[AccessibilityCheckItem] = Field(default_factory=list)


class UsabilityBlockerCreate(BaseModel):
    """Payload to report a usability blocker discovered during staff testing."""

    area: str = Field(..., min_length=2, max_length=100)
    description: str = Field(..., min_length=5, max_length=500)
    severity: Literal["low", "medium", "high"] = "medium"


class UsabilityBlockerResolve(BaseModel):
    """Payload to mark a usability blocker as resolved."""

    resolution: str = Field(..., min_length=5, max_length=500)


class UsabilityBlocker(BaseModel):
    """Tracked staff usability blocker and its resolution."""

    blocker_id: str
    area: str
    description: str
    severity: Literal["low", "medium", "high"]
    status: BlockerStatus = "open"
    resolution: str | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class StaffDashboardSummary(BaseModel):
    """Clear, role-focused dashboard payload for the Big Bear Staff Hub."""

    role: StaffRole
    greeting: str
    primary_actions: list[NavItem]
    simplified_nav: list[NavItem]
    quick_workflows: list[StaffWorkflow]
    open_blockers_count: int
    accessibility_ready: bool
