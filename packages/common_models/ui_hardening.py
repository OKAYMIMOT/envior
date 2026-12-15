"""UI-23 — Pydantic v2 schemas for Cross-Workflow E2E, Accessibility, Responsive,
Visual Token Consistency, and Performance Hardening.

Reuses canonical ENVIOR models from `packages.common_models.ux_accessibility_benchmark`
(`ContrastPairCheck`, `HtmlAuditResult`, `VerificationStatus`, `ViewportSpec`) and
aligns with ENVIOR UI/UX Master Specification Sections 11.4, 15, and 17.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from packages.common_models.ux_accessibility_benchmark import (
    ContrastPairCheck,
    HtmlAuditResult,
    VerificationStatus,
)


class HardeningStatus(StrEnum):
    """Explicit hardening status — `not_run` is never treated as `pass`."""

    PASS = "pass"
    FAIL = "fail"
    WARN = "warn"
    NOT_RUN = "not_run"
    BLOCKED = "blocked"


class ViewportBreakpoint(StrEnum):
    """Canonical ENVIOR responsive breakpoints (Master Spec Section 11.4)."""

    WIDE_DESKTOP = "wide_desktop"
    STANDARD_LAPTOP = "standard_laptop"
    TABLET = "tablet"
    MOBILE = "mobile"


class ResponsiveBreakpointCheck(BaseModel):
    """Responsive layout evaluation for a single viewport breakpoint."""

    breakpoint: ViewportBreakpoint
    width_px: int = Field(ge=320, le=3840)
    height_px: int = Field(ge=480, le=2160)
    has_viewport_meta: bool
    has_responsive_rules: bool
    avoids_fixed_overflow: bool
    status: HardeningStatus
    notes: str = ""


class ResponsiveSurfaceAudit(BaseModel):
    """Aggregated responsive audit across all 4 canonical breakpoints."""

    route_path: str
    breakpoints: list[ResponsiveBreakpointCheck] = Field(default_factory=list)
    passed_breakpoints: int = 0
    total_breakpoints: int = 0
    status: HardeningStatus = HardeningStatus.NOT_RUN


class VisualTokenConsistencyAudit(BaseModel):
    """Visual token & WCAG 2.2 AA contrast consistency check for a UI surface."""

    route_path: str
    required_tokens_checked: int = 0
    required_tokens_present: list[str] = Field(default_factory=list)
    missing_tokens: list[str] = Field(default_factory=list)
    contrast_checks: list[ContrastPairCheck] = Field(default_factory=list)
    contrast_passed: bool = False
    color_only_status_detected: bool = False
    status: HardeningStatus = HardeningStatus.NOT_RUN


class PerformanceBudgetConfig(BaseModel):
    """Measurable performance budgets (Master Spec Section 17.4)."""

    max_render_latency_ms: float = Field(default=250.0, gt=0.0)
    max_payload_bytes: int = Field(default=180_000, gt=0)
    max_api_latency_ms: float = Field(default=150.0, gt=0.0)


class PerformanceSurfaceMeasurement(BaseModel):
    """Observed performance measurement for a rendered UI or API route."""

    route_path: str
    render_latency_ms: float = Field(ge=0.0)
    payload_bytes: int = Field(ge=0)
    within_latency_budget: bool
    within_payload_budget: bool
    status: HardeningStatus


class SurfaceHardeningAudit(BaseModel):
    """Complete hardening audit for a single rendered ENVIOR UI surface."""

    route_path: str
    audited_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    accessibility: HtmlAuditResult
    responsive: ResponsiveSurfaceAudit
    visual_tokens: VisualTokenConsistencyAudit
    performance: PerformanceSurfaceMeasurement
    overall_status: HardeningStatus


class E2EWorkflowStep(BaseModel):
    """Single verified step inside a cross-workflow E2E journey."""

    step_name: str = Field(min_length=1, max_length=160)
    endpoint: str = Field(default="", max_length=256)
    http_status: int | None = None
    passed: bool = False
    latency_ms: float = Field(default=0.0, ge=0.0)
    detail: str = ""


class E2EWorkflowRecord(BaseModel):
    """Execution record for one of the 15 mandatory E2E workflows (Section 17.2)."""

    workflow_id: str = Field(min_length=1, max_length=64)
    workflow_number: int = Field(ge=1, le=15)
    title: str = Field(min_length=1, max_length=200)
    status: HardeningStatus = HardeningStatus.NOT_RUN
    duration_ms: float = Field(default=0.0, ge=0.0)
    steps: list[E2EWorkflowStep] = Field(default_factory=list)
    evidence_summary: str = ""
    executed_at: datetime | None = None


class E2EWorkflowRecordRequest(BaseModel):
    """Request payload to record a real E2E workflow execution result."""

    workflow_id: str = Field(min_length=1, max_length=64)
    status: HardeningStatus
    duration_ms: float = Field(default=0.0, ge=0.0)
    steps: list[E2EWorkflowStep] = Field(default_factory=list)
    evidence_summary: str = Field(default="", max_length=512)


class SurfaceAuditRequest(BaseModel):
    """Request payload to audit an HTML surface for UI-23 hardening."""

    route_path: str = Field(min_length=1, max_length=256)
    html: str = Field(min_length=1)
    render_latency_ms: float = Field(default=10.0, ge=0.0)


class UIHardeningGateResult(BaseModel):
    """Release-readiness hardening gate enforcing Section 17.3 No False Completion."""

    release_ready: bool
    e2e_passed: int
    e2e_total: int
    e2e_not_run: int
    surfaces_audited: int
    surfaces_passed: int
    accessibility_status: VerificationStatus
    responsive_status: HardeningStatus
    visual_status: HardeningStatus
    performance_status: HardeningStatus
    blocking_reasons: list[str] = Field(default_factory=list)


class UIHardeningReport(BaseModel):
    """Authoritative UI-23 hardening report across E2E, a11y, responsive, visual & perf."""

    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    budgets: PerformanceBudgetConfig = Field(default_factory=PerformanceBudgetConfig)
    workflows: list[E2EWorkflowRecord] = Field(default_factory=list)
    surface_audits: list[SurfaceHardeningAudit] = Field(default_factory=list)
    gate: UIHardeningGateResult
    l3_capabilities_reused: list[str] = Field(default_factory=list)
