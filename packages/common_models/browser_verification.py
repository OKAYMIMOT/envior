"""Canonical schemas for P4-02 Browser-Based UI Verification.

Defines structured contracts for:
- Stable selectors & test IDs (rejecting brittle selectors)
- Critical user journeys & major UI view navigation/interaction coverage
- Keyboard-only navigation flows
- Responsive viewport matrices
- Cross-browser support policies
- Failure artifacts (screenshots, traces, videos) linked to build & requirement IDs
- Strict separation between automated accessibility checks and manual review checklists
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.common_models.evidence_compiler import EvidenceType, QualityGate

_BRITTLE_CSS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r":nth-child\(", re.IGNORECASE),
    re.compile(r":nth-of-type\(", re.IGNORECASE),
    re.compile(r"\s*>\s*[^>]+\s*>\s*[^>]+\s*>", re.IGNORECASE),  # deep fragile descendant chain
)
_STABLE_CSS_ATTR_PATTERN = re.compile(
    r"\[(?:data-testid|data-test-id|aria-label|aria-labelledby|role|name)\s*=",
    re.IGNORECASE,
)


class BrowserEngine(StrEnum):
    """Supported Playwright browser engines."""

    CHROMIUM = "chromium"
    FIREFOX = "firefox"
    WEBKIT = "webkit"


class VerificationStatus(StrEnum):
    """Honest verification outcome — missing evidence is NEVER passed."""

    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"


class ManualReviewStatus(StrEnum):
    """Human manual accessibility review status (never auto-passed by automation)."""

    PENDING_MANUAL_REVIEW = "pending_manual_review"
    PASSED = "passed"
    FAILED = "failed"
    NOT_APPLICABLE = "not_applicable"


class SelectorStrategy(StrEnum):
    """Playwright locator strategies ordered by stability."""

    TEST_ID = "test_id"
    ROLE = "role"
    LABEL = "label"
    PLACEHOLDER = "placeholder"
    ALT_TEXT = "alt_text"
    CSS = "css"


class JourneyStepAction(StrEnum):
    """Supported real browser interaction and assertion steps."""

    NAVIGATE = "navigate"
    CLICK = "click"
    FILL = "fill"
    PRESS = "press"
    SELECT_OPTION = "select_option"
    ASSERT_VISIBLE = "assert_visible"
    ASSERT_TEXT = "assert_text"
    ASSERT_URL = "assert_url"
    ASSERT_FOCUSED = "assert_focused"
    ASSERT_STATE_CHANGE = "assert_state_change"


INTERACTION_ACTIONS: frozenset[JourneyStepAction] = frozenset(
    {
        JourneyStepAction.CLICK,
        JourneyStepAction.FILL,
        JourneyStepAction.PRESS,
        JourneyStepAction.SELECT_OPTION,
    }
)

SUBSTANTIVE_ASSERTION_ACTIONS: frozenset[JourneyStepAction] = frozenset(
    {
        JourneyStepAction.ASSERT_VISIBLE,
        JourneyStepAction.ASSERT_TEXT,
        JourneyStepAction.ASSERT_URL,
        JourneyStepAction.ASSERT_FOCUSED,
        JourneyStepAction.ASSERT_STATE_CHANGE,
    }
)


class StableSelector(BaseModel):
    """Locator specification with stability classification."""

    model_config = ConfigDict(frozen=True)

    strategy: SelectorStrategy = SelectorStrategy.TEST_ID
    value: str = Field(min_length=1)
    name: str | None = None

    def is_stable(self) -> bool:
        """Return True when the selector uses a resilient test-id/ARIA/label contract."""
        if self.strategy in {
            SelectorStrategy.TEST_ID,
            SelectorStrategy.ROLE,
            SelectorStrategy.LABEL,
            SelectorStrategy.PLACEHOLDER,
            SelectorStrategy.ALT_TEXT,
        }:
            return True
        if any(pat.search(self.value) for pat in _BRITTLE_CSS_PATTERNS):
            return False
        return bool(_STABLE_CSS_ATTR_PATTERN.search(self.value))

    def to_display(self) -> str:
        if self.strategy == SelectorStrategy.ROLE and self.name:
            return f"role={self.value}[name={self.name!r}]"
        return f"{self.strategy.value}={self.value}"


class JourneyStep(BaseModel):
    """Single step inside a browser user journey."""

    action: JourneyStepAction
    selector: StableSelector | None = None
    value: str | None = None
    description: str = ""
    timeout_ms: int = Field(default=5000, ge=250, le=60000)


class UserJourneySpec(BaseModel):
    """Specification for a critical end-to-end user journey."""

    journey_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    view_id: str = Field(min_length=1)
    critical: bool = True
    requirement_ids: list[str] = Field(min_length=1)
    steps: list[JourneyStep] = Field(min_length=1)


class MajorViewSpec(BaseModel):
    """Major UI view requiring both navigation and real interaction coverage."""

    view_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    path: str = Field(min_length=1)
    nav_selector: StableSelector | None = None
    interaction_selector: StableSelector
    interaction_action: JourneyStepAction = JourneyStepAction.CLICK
    interaction_value: str | None = None
    expected_result_selector: StableSelector
    expected_result_text: str = Field(min_length=1)
    requirement_ids: list[str] = Field(min_length=1)


class KeyboardFlowSpec(BaseModel):
    """Keyboard-only user flow (no pointer clicks)."""

    flow_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    start_path: str = "/"
    expected_focus_test_ids: list[str] = Field(min_length=1)
    activation_key: str = "Enter"
    expected_outcome_selector: StableSelector | None = None
    expected_outcome_text: str | None = None
    max_tab_presses: int = Field(default=25, ge=1, le=100)
    requirement_ids: list[str] = Field(default_factory=list)


class ViewportSpec(BaseModel):
    """Responsive viewport definition."""

    name: str = Field(min_length=1)
    width: int = Field(ge=240, le=3840)
    height: int = Field(ge=320, le=2160)
    required_visible_selectors: list[StableSelector] = Field(default_factory=list)


def default_viewport_matrix() -> list[ViewportSpec]:
    """Standard mobile, tablet, and desktop responsive viewport matrix."""
    return [
        ViewportSpec(name="mobile", width=375, height=812),
        ViewportSpec(name="tablet", width=768, height=1024),
        ViewportSpec(name="desktop", width=1440, height=900),
    ]


class BrowserSupportPolicy(BaseModel):
    """Cross-browser coverage and failure-capture policy."""

    required_browsers: list[BrowserEngine] = Field(
        default_factory=lambda: [BrowserEngine.CHROMIUM], min_length=1
    )
    optional_browsers: list[BrowserEngine] = Field(default_factory=list)
    fail_on_console_error: bool = True
    fail_on_page_error: bool = True
    fail_on_failed_request: bool = True
    capture_screenshot_on_failure: bool = True
    capture_trace_on_failure: bool = True
    capture_video_on_failure: bool = False


class BrowserVerificationPlan(BaseModel):
    """Complete input contract for P4-02 browser-based UI verification."""

    project_slug: str = Field(min_length=1)
    build_id: str = Field(min_length=1)
    commit_sha: str = "unknown"
    base_url: str = Field(min_length=1)
    requirement_ids: list[str] = Field(min_length=1)
    major_views: list[MajorViewSpec] = Field(default_factory=list)
    journeys: list[UserJourneySpec] = Field(min_length=1)
    keyboard_flows: list[KeyboardFlowSpec] = Field(default_factory=list)
    viewports: list[ViewportSpec] = Field(default_factory=default_viewport_matrix)
    support_policy: BrowserSupportPolicy = Field(default_factory=BrowserSupportPolicy)
    enforce_stable_selectors: bool = True

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        trimmed = value.strip()
        if not (trimmed.startswith("http://") or trimmed.startswith("https://")):
            raise ValueError("base_url must start with http:// or https://")
        return trimmed.rstrip("/")


class PlanValidationIssue(BaseModel):
    """Validation issue found before running browser verification."""

    code: str
    severity: str = "error"
    target: str
    message: str


class PlanValidationResult(BaseModel):
    """Outcome of pre-execution verification plan validation."""

    valid: bool
    issues: list[PlanValidationIssue] = Field(default_factory=list)


class UIArtifactReference(BaseModel):
    """Captured UI test artifact linked to build and requirement IDs."""

    artifact_id: str
    kind: str  # screenshot | trace | video | console_log
    path: str
    sha256: str
    size_bytes: int
    build_id: str
    requirement_ids: list[str]
    browser: BrowserEngine | None = None
    journey_id: str | None = None
    s3_key: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class A11yViolation(BaseModel):
    """Automated DOM accessibility finding."""

    rule_id: str
    wcag_criterion: str
    severity: str  # critical | serious | moderate | minor
    selector: str
    message: str


class AutomatedAccessibilityReport(BaseModel):
    """Automated accessibility audit results (distinct from manual review)."""

    status: VerificationStatus
    engine: str = "envior-dom-a11y-v1"
    checks_executed: list[str] = Field(default_factory=list)
    violations: list[A11yViolation] = Field(default_factory=list)
    passed_checks: int = 0
    failed_checks: int = 0


class ManualAccessibilityChecklistItem(BaseModel):
    """Single human-reviewed accessibility item."""

    item_id: str
    wcag_criterion: str
    description: str
    status: ManualReviewStatus = ManualReviewStatus.PENDING_MANUAL_REVIEW
    reviewer: str | None = None
    notes: str = ""
    reviewed_at: str | None = None


class ManualAccessibilityChecklist(BaseModel):
    """Manual accessibility review checklist kept strictly separate from automation."""

    items: list[ManualAccessibilityChecklistItem] = Field(default_factory=list)

    @property
    def pending_count(self) -> int:
        return sum(
            1 for item in self.items if item.status == ManualReviewStatus.PENDING_MANUAL_REVIEW
        )

    @property
    def passed_count(self) -> int:
        return sum(1 for item in self.items if item.status == ManualReviewStatus.PASSED)

    @property
    def failed_count(self) -> int:
        return sum(1 for item in self.items if item.status == ManualReviewStatus.FAILED)

    @property
    def all_reviewed(self) -> bool:
        return bool(self.items) and self.pending_count == 0


class ManualAccessibilityUpdateRequest(BaseModel):
    """Payload to record human review decisions on manual checklist items."""

    item_id: str
    status: ManualReviewStatus
    reviewer: str = Field(min_length=1)
    notes: str = ""


class StepExecutionResult(BaseModel):
    """Result of executing one step in a journey."""

    step_index: int
    action: JourneyStepAction
    selector: str | None = None
    status: VerificationStatus
    detail: str = ""
    duration_ms: float = 0.0


class JourneyExecutionResult(BaseModel):
    """Result of executing a user journey in a real browser."""

    journey_id: str
    name: str
    view_id: str
    critical: bool
    requirement_ids: list[str]
    status: VerificationStatus
    substantive_assertions_passed: int = 0
    interactions_executed: int = 0
    step_results: list[StepExecutionResult] = Field(default_factory=list)
    console_errors: list[str] = Field(default_factory=list)
    page_errors: list[str] = Field(default_factory=list)
    failed_requests: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    error_message: str | None = None


class ViewCoverageResult(BaseModel):
    """Navigation and interaction coverage for a major UI view."""

    view_id: str
    name: str
    path: str
    requirement_ids: list[str]
    navigation_verified: bool = False
    interaction_verified: bool = False
    status: VerificationStatus = VerificationStatus.NOT_RUN
    detail: str = ""


class KeyboardFlowResult(BaseModel):
    """Execution result for a keyboard-only flow."""

    flow_id: str
    name: str
    requirement_ids: list[str]
    status: VerificationStatus
    visited_test_ids: list[str] = Field(default_factory=list)
    missing_focus_test_ids: list[str] = Field(default_factory=list)
    keyboard_trap_detected: bool = False
    activation_verified: bool = False
    detail: str = ""


class ViewportCheckResult(BaseModel):
    """Responsive viewport layout verification result."""

    viewport_name: str
    width: int
    height: int
    status: VerificationStatus
    horizontal_overflow_px: int = 0
    missing_or_clipped_selectors: list[str] = Field(default_factory=list)
    detail: str = ""


class BrowserRunResult(BaseModel):
    """Verification results for a single browser engine."""

    browser: BrowserEngine
    required: bool
    browser_version: str | None = None
    status: VerificationStatus
    journey_results: list[JourneyExecutionResult] = Field(default_factory=list)
    view_results: list[ViewCoverageResult] = Field(default_factory=list)
    keyboard_results: list[KeyboardFlowResult] = Field(default_factory=list)
    viewport_results: list[ViewportCheckResult] = Field(default_factory=list)
    detail: str = ""


class BrowserVerificationReport(BaseModel):
    """Top-level P4-02 verification report linking all evidence to build & requirements."""

    report_id: str
    schema_version: str = "1.0.0"
    project_slug: str
    build_id: str
    commit_sha: str
    base_url: str
    evidence_type: EvidenceType = EvidenceType.BROWSER
    quality_gate: QualityGate = QualityGate.GATE_E2E_BROWSER
    requirement_ids: list[str]
    reused_capabilities: list[str] = Field(default_factory=list)
    overall_status: VerificationStatus
    browser_results: list[BrowserRunResult] = Field(default_factory=list)
    view_coverage: list[ViewCoverageResult] = Field(default_factory=list)
    automated_a11y: AutomatedAccessibilityReport
    manual_a11y_checklist: ManualAccessibilityChecklist
    artifacts: list[UIArtifactReference] = Field(default_factory=list)
    summary: str
    started_at: str
    completed_at: str
    metadata: dict[str, Any] = Field(default_factory=dict)
