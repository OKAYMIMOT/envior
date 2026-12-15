"""Canonical schemas for P6-08 UX Accessibility and Usability Benchmark.

Reuses P4-02 browser verification primitives (`A11yViolation`,
`AutomatedAccessibilityReport`, `KeyboardFlowSpec`, `ManualAccessibilityChecklist`,
`ManualAccessibilityChecklistItem`, `ManualAccessibilityUpdateRequest`,
`ManualReviewStatus`, `VerificationStatus`, `ViewportSpec`,
`default_viewport_matrix`) to avoid schema duplication while adding:
- Keyboard-only critical task verification
- Screen-reader semantics & ARIA landmark/live-region auditing
- WCAG 2.1 AA contrast, focus visibility, and reduced-motion checks
- Responsive viewport compliance across mobile/tablet/desktop
- Representative user usability task benchmarking
- Error comprehension and recovery clarity checks
- CI UX regression gating
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.browser_verification import (
    A11yViolation,
    AutomatedAccessibilityReport,
    KeyboardFlowSpec,
    ManualAccessibilityChecklist,
    ManualAccessibilityChecklistItem,
    ManualAccessibilityUpdateRequest,
    ManualReviewStatus,
    VerificationStatus,
    ViewportSpec,
    default_viewport_matrix,
)

__all__ = [
    "A11yViolation",
    "AutomatedAccessibilityReport",
    "ContrastPairCheck",
    "ErrorComprehensionResult",
    "ErrorComprehensionScenario",
    "HtmlAuditRequest",
    "HtmlAuditResult",
    "KeyboardFlowSpec",
    "KeyboardNavigationResult",
    "ManualAccessibilityChecklist",
    "ManualAccessibilityChecklistItem",
    "ManualAccessibilityUpdateRequest",
    "ManualReviewStatus",
    "RepresentativePersona",
    "ResponsiveViewportResult",
    "ScreenReaderSemanticsResult",
    "UXBenchmarkReport",
    "UXRegressionBaseline",
    "UXRegressionGateResult",
    "UsabilityBenchmarkSummary",
    "UsabilityTaskRun",
    "UsabilityTaskRunCreate",
    "UsabilityTaskSpec",
    "VerificationStatus",
    "ViewportSpec",
    "VisualAccessibilityResult",
    "default_viewport_matrix",
]


class RepresentativePersona(StrEnum):
    """Representative user cohorts for usability and assistive-tech benchmarking."""

    NON_TECHNICAL_FOUNDER = "non_technical_founder"
    PRODUCT_ENGINEER = "product_engineer"
    KEYBOARD_ONLY_OPERATOR = "keyboard_only_operator"
    SCREEN_READER_USER = "screen_reader_user"


class KeyboardNavigationResult(BaseModel):
    """Result of testing a critical workflow with keyboard-only operation."""

    flow_id: str = Field(min_length=1)
    journey_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    status: VerificationStatus
    keyboard_only_completable: bool
    tab_stops_verified: int = Field(ge=0)
    expected_tab_stops: int = Field(ge=1)
    skip_link_present: bool = False
    focus_trap_detected: bool = False
    positive_tabindex_count: int = Field(default=0, ge=0)
    activation_keys_supported: list[str] = Field(default_factory=lambda: ["Enter", "Space"])
    escape_dismiss_supported: bool = True
    issues: list[str] = Field(default_factory=list)


class ScreenReaderSemanticsResult(BaseModel):
    """Result of auditing semantic HTML, ARIA landmarks, labels, and live regions."""

    status: VerificationStatus
    html_lang_present: bool
    page_title_present: bool
    landmarks_present: list[str] = Field(default_factory=list)
    missing_landmarks: list[str] = Field(default_factory=list)
    h1_count: int = Field(ge=0)
    heading_hierarchy_valid: bool
    unlabeled_controls: list[str] = Field(default_factory=list)
    images_missing_alt: int = Field(default=0, ge=0)
    live_regions_count: int = Field(default=0, ge=0)
    issues: list[str] = Field(default_factory=list)


class ContrastPairCheck(BaseModel):
    """WCAG 2.1 contrast ratio verification for a foreground/background token pair."""

    pair_name: str = Field(min_length=1)
    theme: str = Field(default="dark")
    foreground_hex: str = Field(min_length=4)
    background_hex: str = Field(min_length=4)
    contrast_ratio: float = Field(ge=1.0)
    min_required_ratio: float = Field(default=4.5, ge=1.0)
    passed: bool


class VisualAccessibilityResult(BaseModel):
    """WCAG contrast, focus visibility, and reduced-motion verification result."""

    status: VerificationStatus
    contrast_checks: list[ContrastPairCheck] = Field(default_factory=list)
    contrast_passed_count: int = Field(default=0, ge=0)
    contrast_failed_count: int = Field(default=0, ge=0)
    focus_visible_rule_present: bool = False
    focus_outline_removed_without_fallback: bool = False
    reduced_motion_media_query_present: bool = False
    issues: list[str] = Field(default_factory=list)


class ResponsiveViewportResult(BaseModel):
    """Responsive layout verification outcome for a single viewport."""

    viewport_name: str = Field(min_length=1)
    width: int = Field(ge=240)
    height: int = Field(ge=320)
    status: VerificationStatus
    viewport_meta_present: bool = False
    responsive_media_query_present: bool = False
    horizontal_overflow_risk: bool = False
    touch_target_policy_present: bool = False
    issues: list[str] = Field(default_factory=list)


class UsabilityTaskSpec(BaseModel):
    """Canonical benchmark task representing a key ENVIOR user workflow."""

    task_id: str = Field(min_length=1)
    journey_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    mode: str = Field(default="guided")
    optimal_steps: int = Field(ge=1)
    max_target_seconds: float = Field(gt=0.0)
    keyboard_only_required: bool = True
    success_criteria: str = Field(min_length=1)


class UsabilityTaskRun(BaseModel):
    """Single representative user execution of a usability benchmark task."""

    run_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    persona: RepresentativePersona
    completed: bool
    keyboard_only: bool = False
    assistive_tech: str | None = None
    steps_taken: int = Field(ge=1)
    duration_seconds: float = Field(gt=0.0)
    clarifications_needed: int = Field(default=0, ge=0)
    abandonment_reason: str | None = None
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class UsabilityTaskRunCreate(BaseModel):
    """Request payload for recording a new representative user usability task run."""

    task_id: str = Field(min_length=1)
    persona: RepresentativePersona
    completed: bool
    keyboard_only: bool = False
    assistive_tech: str | None = None
    steps_taken: int = Field(ge=1)
    duration_seconds: float = Field(gt=0.0)
    clarifications_needed: int = Field(default=0, ge=0)
    abandonment_reason: str | None = None


class UsabilityBenchmarkSummary(BaseModel):
    """Aggregated usability benchmark metrics across representative users."""

    status: VerificationStatus
    tasks: list[UsabilityTaskSpec] = Field(default_factory=list)
    runs: list[UsabilityTaskRun] = Field(default_factory=list)
    total_runs: int = Field(default=0, ge=0)
    completed_runs: int = Field(default=0, ge=0)
    completion_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    keyboard_only_runs: int = Field(default=0, ge=0)
    keyboard_only_completion_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    avg_time_seconds: float = Field(default=0.0, ge=0.0)
    avg_step_efficiency: float = Field(default=0.0, ge=0.0)
    personas_represented: list[RepresentativePersona] = Field(default_factory=list)


class ErrorComprehensionScenario(BaseModel):
    """Error message and recovery surface tested for user comprehension."""

    scenario_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    error_code: str = Field(min_length=1)
    headline: str = Field(min_length=1)
    what_failed: str = ""
    impact: str = ""
    recovery_steps: list[str] = Field(default_factory=list)
    data_preserved_statement: str = ""
    aria_live_role: str | None = "alert"
    undo_or_retry_available: bool = True


class ErrorComprehensionResult(BaseModel):
    """Evaluation of an error scenario against ENVIOR Section 3.15 clarity rules."""

    scenario_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    status: VerificationStatus
    states_what_failed: bool
    states_impact: bool
    provides_recovery_steps: bool
    states_data_preservation: bool
    screen_reader_announced: bool
    recovery_action_available: bool
    comprehension_score: float = Field(ge=0.0, le=1.0)
    missing_elements: list[str] = Field(default_factory=list)


class UXRegressionBaseline(BaseModel):
    """Minimum quality thresholds enforced by the CI UX regression gate."""

    max_automated_violations: int = Field(default=0, ge=0)
    min_keyboard_pass_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    min_usability_completion_rate: float = Field(default=0.85, ge=0.0, le=1.0)
    min_error_comprehension_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    require_manual_checklist_present: bool = True
    require_reduced_motion_support: bool = True
    require_focus_visible_support: bool = True


class UXRegressionGateResult(BaseModel):
    """CI regression gate decision comparing live benchmark against baseline."""

    passed: bool
    ci_gate_status: VerificationStatus
    baseline: UXRegressionBaseline
    regressions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    evaluated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class HtmlAuditRequest(BaseModel):
    """Payload to audit an HTML document for accessibility and responsive compliance."""

    target_id: str = Field(default="custom-surface", min_length=1)
    html: str = Field(min_length=1)


class HtmlAuditResult(BaseModel):
    """Structured accessibility and responsive audit of a single HTML surface."""

    target_id: str
    automated_a11y: AutomatedAccessibilityReport
    screen_reader: ScreenReaderSemanticsResult
    visual_a11y: VisualAccessibilityResult
    responsive_viewports: list[ResponsiveViewportResult] = Field(default_factory=list)


class UXBenchmarkReport(BaseModel):
    """Complete P6-08 UX Accessibility and Usability Benchmark report."""

    benchmark_id: str = Field(default="p6-08-envior-ux-benchmark")
    generated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    overall_status: VerificationStatus
    automated_a11y: AutomatedAccessibilityReport
    manual_review: ManualAccessibilityChecklist
    manual_review_supplements_automation: bool = True
    keyboard_navigation: list[KeyboardNavigationResult] = Field(default_factory=list)
    screen_reader: ScreenReaderSemanticsResult
    visual_a11y: VisualAccessibilityResult
    responsive_viewports: list[ResponsiveViewportResult] = Field(default_factory=list)
    usability_benchmark: UsabilityBenchmarkSummary
    error_comprehension: list[ErrorComprehensionResult] = Field(default_factory=list)
    regression_gate: UXRegressionGateResult
    reused_l3_capabilities: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
