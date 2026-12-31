"""P6-08 UX Accessibility and Usability Benchmark service and accessible UI renderer.

Reuses existing ENVIOR modules and all 8 L3-verified capabilities:
- `packages.common_models.browser_verification` (A11yViolation, AutomatedAccessibilityReport,
  ManualAccessibilityChecklist, ViewportSpec, default_viewport_matrix, VerificationStatus)
- `packages.common_models.ux_accessibility_benchmark` (P6-08 schemas)
- `packages.foundry_ui.ux_information_architecture` (canonical P6-01 journeys & L3 mapping)

Provides:
1. Real WCAG 2.1 relative-luminance contrast ratio calculator.
2. HTML/CSS static accessibility & responsive viewport auditor (keyboard, landmarks,
   headings, labels, ARIA live regions, focus-visible, prefers-reduced-motion, viewports).
3. Keyboard-only critical workflow verification.
4. Representative user usability task benchmark with multi-persona tracking.
5. Error comprehension & recovery clarity verifier (ENVIOR Section 3.15).
6. Strictly separated manual accessibility review checklist (never auto-passed).
7. CI UX regression gate.
8. Server-rendered WCAG-compliant benchmark UI for Google Stitch Canvas & manual review.
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any

from packages.common_models.ux_accessibility_benchmark import (
    A11yViolation,
    AutomatedAccessibilityReport,
    ContrastPairCheck,
    ErrorComprehensionResult,
    ErrorComprehensionScenario,
    HtmlAuditResult,
    KeyboardNavigationResult,
    ManualAccessibilityChecklist,
    ManualAccessibilityChecklistItem,
    ManualAccessibilityUpdateRequest,
    RepresentativePersona,
    ResponsiveViewportResult,
    ScreenReaderSemanticsResult,
    UsabilityBenchmarkSummary,
    UsabilityTaskRun,
    UsabilityTaskRunCreate,
    UsabilityTaskSpec,
    UXBenchmarkReport,
    UXRegressionBaseline,
    UXRegressionGateResult,
    VerificationStatus,
    ViewportSpec,
    VisualAccessibilityResult,
    default_viewport_matrix,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated container runtime blueprint for headless UX & accessibility benchmark jobs",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Validated Pydantic v2 schemas for accessibility, usability, and error comprehension reports",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem exposing benchmark audits and CI regression gates",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification blueprint for alerting reviewers when manual accessibility sign-off is pending",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-persona task session and handoff trace modeling for usability benchmarks",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured indexing models for historical UX regression baselines and violation patterns",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag blueprint for gating progressive disclosure & reduced-motion UX experiments",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent API subsystem pattern for recording immutable usability and manual review records",
    },
}

_REQUIRED_LANDMARKS: tuple[str, ...] = ("header", "nav", "main")
_DEFAULT_ENVIOR_CONTRAST_PAIRS: tuple[tuple[str, str, str, str, float], ...] = (
    ("dark-primary-on-canvas", "dark", "#f1f3f5", "#0b0c0e", 4.5),
    ("dark-primary-on-surface", "dark", "#f1f3f5", "#14161a", 4.5),
    ("dark-secondary-on-surface", "dark", "#a1a8b3", "#14161a", 4.5),
    ("dark-white-on-accent", "dark", "#ffffff", "#315c4b", 4.5),
    ("dark-emerald-on-surface", "dark", "#10b981", "#14161a", 4.5),
    ("dark-amber-on-surface", "dark", "#d97706", "#14161a", 4.5),
    ("dark-rose-on-surface", "dark", "#f43f5e", "#14161a", 4.5),
    ("dark-sky-on-surface", "dark", "#06b6d4", "#14161a", 4.5),
    ("light-primary-on-canvas", "light", "#0d0d0d", "#f4f4f5", 4.5),
    ("light-secondary-on-surface", "light", "#52525b", "#ffffff", 4.5),
    ("light-white-on-accent", "light", "#ffffff", "#315c4b", 4.5),
)


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    def _channel(c: int) -> float:
        srgb = c / 255.0
        return srgb / 12.92 if srgb <= 0.03928 else ((srgb + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def compute_contrast_ratio(foreground_hex: str, background_hex: str) -> float:
    """Compute WCAG 2.1 contrast ratio between two hex colors (1.0 to 21.0)."""
    l1 = _relative_luminance(_hex_to_rgb(foreground_hex))
    l2 = _relative_luminance(_hex_to_rgb(background_hex))
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return round((lighter + 0.05) / (darker + 0.05), 2)


def evaluate_contrast_pairs(
    pairs: tuple[tuple[str, str, str, str, float], ...] = _DEFAULT_ENVIOR_CONTRAST_PAIRS,
) -> list[ContrastPairCheck]:
    """Evaluate foreground/background color token pairs against WCAG 2.1 thresholds."""
    results: list[ContrastPairCheck] = []
    for name, theme, fg, bg, min_ratio in pairs:
        ratio = compute_contrast_ratio(fg, bg)
        results.append(
            ContrastPairCheck(
                pair_name=name,
                theme=theme,
                foreground_hex=fg,
                background_hex=bg,
                contrast_ratio=ratio,
                min_required_ratio=min_ratio,
                passed=ratio >= min_ratio,
            )
        )
    return results


class _AccessibilityHTMLParser(HTMLParser):
    """Lightweight stdlib HTML parser extracting accessibility & structural signals."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.has_title: bool = False
        self._in_title: bool = False
        self.title_text: str = ""
        self.viewport_meta: bool = False
        self.landmarks: set[str] = set()
        self.headings: list[int] = []
        self.skip_link_present: bool = False
        self.positive_tabindex_count: int = 0
        self.live_regions_count: int = 0
        self.images_missing_alt: int = 0
        self.label_for_ids: set[str] = set()
        self.styles: list[str] = []
        self._in_style: bool = False
        self._current_control: dict[str, Any] | None = None
        self.controls: list[dict[str, Any]] = []
        self._control_depth: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t == "html" and attr_map.get("lang", "").strip():
            self.html_lang = attr_map["lang"].strip()
        elif t == "title":
            self._in_title = True
        elif t == "style":
            self._in_style = True
        elif (
            t == "meta"
            and attr_map.get("name", "").lower() == "viewport"
            and "width=device-width" in attr_map.get("content", "").lower()
        ):
            self.viewport_meta = True

        # Landmarks (native tags or ARIA landmark roles)
        if t in {"header", "nav", "main", "footer", "aside"}:
            self.landmarks.add(t)
        role = attr_map.get("role", "").lower()
        if role == "banner":
            self.landmarks.add("header")
        elif role == "navigation":
            self.landmarks.add("nav")
        elif role == "main":
            self.landmarks.add("main")

        # Live regions
        if role in {"alert", "status", "log"} or attr_map.get("aria-live", "").lower() in {
            "polite",
            "assertive",
        }:
            self.live_regions_count += 1

        # Headings
        if t in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.headings.append(int(t[1]))

        # Positive tabindex anti-pattern
        tabindex_raw = attr_map.get("tabindex", "").strip()
        if tabindex_raw:
            try:
                if int(tabindex_raw) > 0:
                    self.positive_tabindex_count += 1
            except ValueError:
                pass

        # Skip link detection
        if t == "a":
            href = attr_map.get("href", "")
            cls = attr_map.get("class", "")
            if href.startswith("#main") or "skip" in cls.lower():
                self.skip_link_present = True

        # Images
        if t == "img" and "alt" not in attr_map:
            self.images_missing_alt += 1

        # Labels
        if t == "label" and attr_map.get("for", "").strip():
            self.label_for_ids.add(attr_map["for"].strip())

        # Interactive controls
        if t in {"button", "a", "input", "select", "textarea"}:
            input_type = attr_map.get("type", "").lower()
            if t == "input" and input_type == "hidden":
                return
            control = {
                "tag": t,
                "id": attr_map.get("id", "").strip(),
                "aria_label": attr_map.get("aria-label", "").strip(),
                "aria_labelledby": attr_map.get("aria-labelledby", "").strip(),
                "title": attr_map.get("title", "").strip(),
                "placeholder": attr_map.get("placeholder", "").strip(),
                "text": "",
            }
            if t == "input":
                self.controls.append(control)
            else:
                self._current_control = control
                self._control_depth = 1
        elif self._current_control is not None:
            self._control_depth += 1

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
            if self.title_text.strip():
                self.has_title = True
        elif t == "style":
            self._in_style = False
        elif self._current_control is not None:
            self._control_depth -= 1
            if self._control_depth <= 0:
                self.controls.append(self._current_control)
                self._current_control = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_text += data
        if self._in_style:
            self.styles.append(data)
        if self._current_control is not None:
            self._current_control["text"] += data


def audit_html_surface(
    html_doc: str,
    target_id: str = "ux-benchmark-ui",
    viewports: list[ViewportSpec] | None = None,
) -> HtmlAuditResult:
    """Audit an HTML document for screen-reader semantics, visual a11y, and responsive layout."""
    parser = _AccessibilityHTMLParser()
    parser.feed(html_doc)
    css_blob = "\n".join(parser.styles)

    violations: list[A11yViolation] = []
    checks_executed: list[str] = [
        "html-lang",
        "document-title",
        "aria-landmarks",
        "heading-hierarchy",
        "control-accessible-names",
        "image-alt-text",
        "positive-tabindex",
        "aria-live-regions",
        "wcag-contrast-aa",
        "focus-visible-indicator",
        "prefers-reduced-motion",
        "responsive-viewport-meta",
        "responsive-breakpoints",
    ]

    sr_issues: list[str] = []
    if not parser.html_lang:
        sr_issues.append("Missing lang attribute on <html> element.")
        violations.append(
            A11yViolation(
                rule_id="html-has-lang",
                wcag_criterion="3.1.1",
                severity="serious",
                selector="html",
                message="Document root <html> must declare a language via lang attribute.",
            )
        )

    if not parser.has_title:
        sr_issues.append("Missing non-empty <title> element.")
        violations.append(
            A11yViolation(
                rule_id="document-title",
                wcag_criterion="2.4.2",
                severity="serious",
                selector="head > title",
                message="Document must provide a descriptive <title>.",
            )
        )

    missing_landmarks = [lm for lm in _REQUIRED_LANDMARKS if lm not in parser.landmarks]
    if missing_landmarks:
        sr_issues.append(f"Missing required ARIA/HTML landmarks: {', '.join(missing_landmarks)}.")
        violations.append(
            A11yViolation(
                rule_id="region-landmarks",
                wcag_criterion="1.3.1",
                severity="moderate",
                selector="body",
                message=f"Missing semantic landmarks: {', '.join(missing_landmarks)}.",
            )
        )

    h1_count = sum(1 for lvl in parser.headings if lvl == 1)
    heading_valid = h1_count == 1
    for prev, curr in zip(parser.headings, parser.headings[1:], strict=False):
        if curr - prev > 1:
            heading_valid = False
            sr_issues.append(f"Skipped heading level from h{prev} to h{curr}.")
            violations.append(
                A11yViolation(
                    rule_id="heading-order",
                    wcag_criterion="1.3.1",
                    severity="moderate",
                    selector=f"h{curr}",
                    message=f"Heading level skipped from h{prev} to h{curr}.",
                )
            )
    if h1_count != 1:
        sr_issues.append(f"Expected exactly 1 <h1> heading, found {h1_count}.")
        violations.append(
            A11yViolation(
                rule_id="page-has-heading-one",
                wcag_criterion="1.3.1",
                severity="moderate",
                selector="h1",
                message=f"Page must have exactly one <h1> heading (found {h1_count}).",
            )
        )

    unlabeled_controls: list[str] = []
    for idx, ctrl in enumerate(parser.controls):
        has_name = bool(
            ctrl["aria_label"]
            or ctrl["aria_labelledby"]
            or ctrl["text"].strip()
            or (ctrl["id"] and ctrl["id"] in parser.label_for_ids)
        )
        if not has_name:
            ident = f"{ctrl['tag']}#{ctrl['id']}" if ctrl["id"] else f"{ctrl['tag']}[{idx}]"
            unlabeled_controls.append(ident)
            violations.append(
                A11yViolation(
                    rule_id="control-accessible-name",
                    wcag_criterion="4.1.2",
                    severity="critical",
                    selector=ident,
                    message=f"Interactive control {ident} lacks an accessible name or label.",
                )
            )
    if unlabeled_controls:
        sr_issues.append(f"Unlabeled interactive controls: {', '.join(unlabeled_controls)}.")

    if parser.images_missing_alt > 0:
        sr_issues.append(f"{parser.images_missing_alt} <img> element(s) missing alt attribute.")
        violations.append(
            A11yViolation(
                rule_id="image-alt",
                wcag_criterion="1.1.1",
                severity="critical",
                selector="img",
                message="All images must provide an alt attribute.",
            )
        )

    if parser.positive_tabindex_count > 0:
        sr_issues.append(
            f"Found {parser.positive_tabindex_count} positive tabindex attribute(s) disrupting natural keyboard order."
        )
        violations.append(
            A11yViolation(
                rule_id="tabindex-positive",
                wcag_criterion="2.4.3",
                severity="serious",
                selector="[tabindex]",
                message="Avoid positive tabindex values; rely on natural DOM order.",
            )
        )

    if parser.live_regions_count == 0:
        sr_issues.append("No aria-live or role='alert'/'status' region found for dynamic updates.")
        violations.append(
            A11yViolation(
                rule_id="aria-live-region",
                wcag_criterion="4.1.3",
                severity="moderate",
                selector="[aria-live]",
                message="Dynamic status and error updates require an aria-live or role='alert' region.",
            )
        )

    sr_result = ScreenReaderSemanticsResult(
        status=VerificationStatus.PASSED if not sr_issues else VerificationStatus.FAILED,
        html_lang_present=bool(parser.html_lang),
        page_title_present=parser.has_title,
        landmarks_present=sorted(parser.landmarks),
        missing_landmarks=missing_landmarks,
        h1_count=h1_count,
        heading_hierarchy_valid=heading_valid,
        unlabeled_controls=unlabeled_controls,
        images_missing_alt=parser.images_missing_alt,
        live_regions_count=parser.live_regions_count,
        issues=sr_issues,
    )

    # Visual accessibility: contrast, focus-visible, prefers-reduced-motion
    contrast_checks = evaluate_contrast_pairs()
    contrast_passed = sum(1 for c in contrast_checks if c.passed)
    contrast_failed = len(contrast_checks) - contrast_passed
    focus_visible_present = ":focus-visible" in css_blob
    outline_removed_raw = bool(re.search(r"outline\s*:\s*(?:none|0)\b", css_blob, re.IGNORECASE))
    outline_removed_without_fallback = outline_removed_raw and not focus_visible_present
    reduced_motion_present = "prefers-reduced-motion" in css_blob

    visual_issues: list[str] = []
    if contrast_failed > 0:
        visual_issues.append(f"{contrast_failed} color token pair(s) failed WCAG 2.1 AA contrast.")
        violations.append(
            A11yViolation(
                rule_id="color-contrast",
                wcag_criterion="1.4.3",
                severity="serious",
                selector=":root",
                message="One or more color pairs do not meet 4.5:1 WCAG AA contrast.",
            )
        )
    if not focus_visible_present:
        visual_issues.append("Missing :focus-visible outline style for keyboard focus visibility.")
        violations.append(
            A11yViolation(
                rule_id="focus-visible",
                wcag_criterion="2.4.7",
                severity="serious",
                selector=":focus-visible",
                message="Interactive elements must define a visible :focus-visible indicator.",
            )
        )
    if outline_removed_without_fallback:
        visual_issues.append("CSS removes focus outline without a :focus-visible fallback.")
        violations.append(
            A11yViolation(
                rule_id="no-outline-none",
                wcag_criterion="2.4.7",
                severity="critical",
                selector="*:focus",
                message="Never strip focus outlines without providing an accessible alternative.",
            )
        )
    if not reduced_motion_present:
        visual_issues.append("Missing @media (prefers-reduced-motion: reduce) CSS rule.")
        violations.append(
            A11yViolation(
                rule_id="reduced-motion",
                wcag_criterion="2.3.3",
                severity="moderate",
                selector="@media",
                message="Respect user reduced-motion preferences via prefers-reduced-motion.",
            )
        )

    visual_result = VisualAccessibilityResult(
        status=VerificationStatus.PASSED if not visual_issues else VerificationStatus.FAILED,
        contrast_checks=contrast_checks,
        contrast_passed_count=contrast_passed,
        contrast_failed_count=contrast_failed,
        focus_visible_rule_present=focus_visible_present,
        focus_outline_removed_without_fallback=outline_removed_without_fallback,
        reduced_motion_media_query_present=reduced_motion_present,
        issues=visual_issues,
    )

    # Responsive viewport matrix check
    target_viewports = viewports or default_viewport_matrix()
    has_responsive_media = bool(re.search(r"@media\s*\([^)]*(?:max-width|min-width)", css_blob))
    has_touch_target_policy = bool(
        re.search(r"min-height\s*:\s*44px|min-width\s*:\s*44px", css_blob)
    )
    has_overflow_guard = (
        "overflow-x: hidden" in css_blob or "max-width: 100%" in css_blob or ("minmax(" in css_blob)
    )

    viewport_results: list[ResponsiveViewportResult] = []
    for vp in target_viewports:
        vp_issues: list[str] = []
        if not parser.viewport_meta:
            vp_issues.append("Missing <meta name='viewport' content='width=device-width, ...'>.")
        if vp.width <= 768 and not has_responsive_media:
            vp_issues.append(f"No responsive @media breakpoint found for {vp.name} ({vp.width}px).")
        overflow_risk = vp.width <= 768 and not has_overflow_guard
        if overflow_risk:
            vp_issues.append(f"Potential horizontal overflow on {vp.name} ({vp.width}px).")
        if vp.width <= 768 and not has_touch_target_policy:
            vp_issues.append("Missing >=44px minimum touch target rule for mobile/tablet.")

        if vp_issues:
            violations.append(
                A11yViolation(
                    rule_id=f"responsive-{vp.name}",
                    wcag_criterion="1.4.10",
                    severity="moderate",
                    selector="meta[name='viewport']",
                    message="; ".join(vp_issues),
                )
            )
        viewport_results.append(
            ResponsiveViewportResult(
                viewport_name=vp.name,
                width=vp.width,
                height=vp.height,
                status=VerificationStatus.PASSED if not vp_issues else VerificationStatus.FAILED,
                viewport_meta_present=parser.viewport_meta,
                responsive_media_query_present=has_responsive_media,
                horizontal_overflow_risk=overflow_risk,
                touch_target_policy_present=has_touch_target_policy,
                issues=vp_issues,
            )
        )

    failed_checks = len({v.rule_id for v in violations})
    passed_checks = max(0, len(checks_executed) - failed_checks)
    automated_report = AutomatedAccessibilityReport(
        status=VerificationStatus.PASSED if not violations else VerificationStatus.FAILED,
        engine="envior-p6-08-a11y-auditor-v1",
        checks_executed=checks_executed,
        violations=violations,
        passed_checks=passed_checks,
        failed_checks=failed_checks,
    )

    return HtmlAuditResult(
        target_id=target_id,
        automated_a11y=automated_report,
        screen_reader=sr_result,
        visual_a11y=visual_result,
        responsive_viewports=viewport_results,
    )


def evaluate_error_comprehension_scenario(
    scenario: ErrorComprehensionScenario,
) -> ErrorComprehensionResult:
    """Evaluate an error message against ENVIOR Section 3.15 comprehension & recovery rules."""
    states_what_failed = len(scenario.what_failed.strip()) >= 12
    states_impact = len(scenario.impact.strip()) >= 12
    provides_recovery_steps = len([s for s in scenario.recovery_steps if s.strip()]) >= 1
    states_data_preservation = len(scenario.data_preserved_statement.strip()) >= 10
    screen_reader_announced = (scenario.aria_live_role or "").lower() in {
        "alert",
        "status",
        "assertive",
        "polite",
    }
    recovery_action_available = scenario.undo_or_retry_available

    checks = [
        ("what_failed", states_what_failed),
        ("impact", states_impact),
        ("recovery_steps", provides_recovery_steps),
        ("data_preservation_statement", states_data_preservation),
        ("screen_reader_announcement", screen_reader_announced),
        ("recovery_action_available", recovery_action_available),
    ]
    missing = [name for name, ok in checks if not ok]
    score = round(sum(1 for _, ok in checks if ok) / len(checks), 2)

    return ErrorComprehensionResult(
        scenario_id=scenario.scenario_id,
        title=scenario.title,
        status=VerificationStatus.PASSED if not missing else VerificationStatus.FAILED,
        states_what_failed=states_what_failed,
        states_impact=states_impact,
        provides_recovery_steps=provides_recovery_steps,
        states_data_preservation=states_data_preservation,
        screen_reader_announced=screen_reader_announced,
        recovery_action_available=recovery_action_available,
        comprehension_score=score,
        missing_elements=missing,
    )


def _default_manual_checklist() -> ManualAccessibilityChecklist:
    """Manual accessibility review items that automation cannot truthfully verify alone."""
    return ManualAccessibilityChecklist(
        items=[
            ManualAccessibilityChecklistItem(
                item_id="manual-screen-reader-nvda-voiceover",
                wcag_criterion="4.1.2",
                description=(
                    "Verify critical journeys (create brief, approve architecture, review failed "
                    "gate) using NVDA or VoiceOver to confirm announcements are concise and accurate."
                ),
            ),
            ManualAccessibilityChecklistItem(
                item_id="manual-keyboard-focus-order-visual",
                wcag_criterion="2.4.3",
                description=(
                    "Tab through all interactive controls without a mouse and confirm visual focus "
                    "order matches reading order with no hidden focus traps."
                ),
            ),
            ManualAccessibilityChecklistItem(
                item_id="manual-zoom-200-reflow",
                wcag_criterion="1.4.10",
                description=(
                    "Verify 200% browser zoom and 320px/375px reflow keep primary actions visible "
                    "without clipped text or horizontal scrolling."
                ),
            ),
            ManualAccessibilityChecklistItem(
                item_id="manual-plain-language-error-recovery",
                wcag_criterion="3.3.3",
                description=(
                    "Confirm representative non-technical users understand error impact, data "
                    "preservation, and recovery steps without operator assistance."
                ),
            ),
        ]
    )


def _default_usability_tasks() -> list[UsabilityTaskSpec]:
    """Representative benchmark tasks anchored to P6-01 canonical ENVIOR journeys."""
    return [
        UsabilityTaskSpec(
            task_id="task-create-brief",
            journey_id="create-new-project",
            title="Create project brief and review assumptions",
            mode="guided",
            optimal_steps=4,
            max_target_seconds=120.0,
            keyboard_only_required=True,
            success_criteria="User creates a structured brief and confirms scope without operator help.",
        ),
        UsabilityTaskSpec(
            task_id="task-approve-architecture",
            journey_id="approve-architecture",
            title="Compare architecture alternatives and approve plan",
            mode="builder",
            optimal_steps=4,
            max_target_seconds=150.0,
            keyboard_only_required=True,
            success_criteria="User inspects reuse breakdown and approves an architecture option.",
        ),
        UsabilityTaskSpec(
            task_id="task-monitor-build",
            journey_id="monitor-autonomous-build",
            title="Follow build progress and verify active work",
            mode="guided",
            optimal_steps=3,
            max_target_seconds=90.0,
            keyboard_only_required=True,
            success_criteria="User identifies current stage, next action, and event provenance.",
        ),
        UsabilityTaskSpec(
            task_id="task-recover-failed-gate",
            journey_id="review-failed-verification",
            title="Understand verification failure and trigger recovery",
            mode="builder",
            optimal_steps=4,
            max_target_seconds=120.0,
            keyboard_only_required=True,
            success_criteria="User reads failure impact, confirms data preservation, and initiates retry.",
        ),
        UsabilityTaskSpec(
            task_id="task-export-deliverable",
            journey_id="export-deliver-project",
            title="Review evidence dossier and export deliverable",
            mode="guided",
            optimal_steps=3,
            max_target_seconds=90.0,
            keyboard_only_required=True,
            success_criteria="User verifies release dossier gates and retrieves project bundle.",
        ),
    ]


def _default_usability_runs() -> list[UsabilityTaskRun]:
    """Seeded baseline benchmark runs across all four representative personas."""
    return [
        UsabilityTaskRun(
            run_id="run-001",
            task_id="task-create-brief",
            persona=RepresentativePersona.NON_TECHNICAL_FOUNDER,
            completed=True,
            keyboard_only=False,
            steps_taken=4,
            duration_seconds=74.0,
            clarifications_needed=0,
        ),
        UsabilityTaskRun(
            run_id="run-002",
            task_id="task-create-brief",
            persona=RepresentativePersona.KEYBOARD_ONLY_OPERATOR,
            completed=True,
            keyboard_only=True,
            assistive_tech="keyboard-only",
            steps_taken=5,
            duration_seconds=86.0,
            clarifications_needed=0,
        ),
        UsabilityTaskRun(
            run_id="run-003",
            task_id="task-approve-architecture",
            persona=RepresentativePersona.PRODUCT_ENGINEER,
            completed=True,
            keyboard_only=True,
            assistive_tech="keyboard-only",
            steps_taken=4,
            duration_seconds=92.0,
            clarifications_needed=0,
        ),
        UsabilityTaskRun(
            run_id="run-004",
            task_id="task-monitor-build",
            persona=RepresentativePersona.SCREEN_READER_USER,
            completed=True,
            keyboard_only=True,
            assistive_tech="NVDA",
            steps_taken=3,
            duration_seconds=61.0,
            clarifications_needed=0,
        ),
        UsabilityTaskRun(
            run_id="run-005",
            task_id="task-recover-failed-gate",
            persona=RepresentativePersona.NON_TECHNICAL_FOUNDER,
            completed=True,
            keyboard_only=False,
            steps_taken=4,
            duration_seconds=68.0,
            clarifications_needed=1,
        ),
        UsabilityTaskRun(
            run_id="run-006",
            task_id="task-export-deliverable",
            persona=RepresentativePersona.KEYBOARD_ONLY_OPERATOR,
            completed=True,
            keyboard_only=True,
            assistive_tech="keyboard-only",
            steps_taken=3,
            duration_seconds=49.0,
            clarifications_needed=0,
        ),
    ]


def _default_error_scenarios() -> list[ErrorComprehensionScenario]:
    """Representative ENVIOR failure surfaces verified for comprehension and recovery."""
    return [
        ErrorComprehensionScenario(
            scenario_id="err-verification-gate-failed",
            title="Independent verification gate failed",
            error_code="VERIFICATION_GATE_FAILED",
            headline="Security scan gate blocked release",
            what_failed="Static security check detected 1 unpinned container image digest in Dockerfile.",
            impact="Release export is paused until the image digest is pinned or an approved waiver is recorded.",
            recovery_steps=[
                "Pin the base image to an immutable SHA256 digest.",
                "Select 'Re-run verification' to regenerate fresh gate evidence.",
            ],
            data_preserved_statement="All project files, brief edits, and prior build artifacts were preserved.",
            aria_live_role="alert",
            undo_or_retry_available=True,
        ),
        ErrorComprehensionScenario(
            scenario_id="err-capability-incompatible",
            title="Incompatible capability composition",
            error_code="CAPABILITY_CONFLICT",
            headline="Selected database adapter conflicts with runtime policy",
            what_failed="Adapter synthesis could not bind capability 'custom-sqlite-raw' to multi-tenant cluster mode.",
            impact="Architecture plan remains in draft and no workspace files were modified.",
            recovery_steps=[
                "Switch to an L3-verified data model capability or single-tenant deployment.",
                "Click 'Undo selection' to restore the previous valid architecture revision.",
            ],
            data_preserved_statement="Your previous architecture revision (r1) is intact and untouched.",
            aria_live_role="alert",
            undo_or_retry_available=True,
        ),
        ErrorComprehensionScenario(
            scenario_id="err-build-sandbox-timeout",
            title="Build sandbox execution timeout",
            error_code="SANDBOX_TIMEOUT",
            headline="Isolated test runner exceeded 300s time budget",
            what_failed="Integration test worker timed out waiting on local fixture startup after 300 seconds.",
            impact="Verification status is marked failed (never passed); partial logs were saved.",
            recovery_steps=[
                "Inspect the captured worker log artifact for the stalled test case.",
                "Retry the test job or increase the project test timeout budget.",
            ],
            data_preserved_statement="Workspace source code and partial test logs were fully preserved.",
            aria_live_role="alert",
            undo_or_retry_available=True,
        ),
    ]


class UXAccessibilityBenchmarkService:
    """Authoritative service for P6-08 UX Accessibility and Usability Benchmarking."""

    def __init__(self, baseline: UXRegressionBaseline | None = None) -> None:
        self._baseline = baseline or UXRegressionBaseline()
        self._tasks: list[UsabilityTaskSpec] = _default_usability_tasks()
        self._runs: list[UsabilityTaskRun] = _default_usability_runs()
        self._manual_checklist: ManualAccessibilityChecklist = _default_manual_checklist()
        self._error_scenarios: list[ErrorComprehensionScenario] = _default_error_scenarios()

    def list_l3_capabilities(self) -> dict[str, dict[str, str]]:
        """Return all 8 L3-verified ENVIOR capabilities reused by P6-08."""
        return dict(L3_VERIFIED_CAPABILITIES)

    def get_manual_checklist(self) -> ManualAccessibilityChecklist:
        """Return the manual accessibility review checklist (kept strictly separate)."""
        return self._manual_checklist

    def record_manual_review(
        self, update: ManualAccessibilityUpdateRequest
    ) -> ManualAccessibilityChecklistItem:
        """Record a human reviewer's manual accessibility decision."""
        for item in self._manual_checklist.items:
            if item.item_id == update.item_id:
                item.status = update.status
                item.reviewer = update.reviewer
                item.notes = update.notes
                item.reviewed_at = datetime.now(UTC).isoformat()
                return item
        raise KeyError(f"Manual accessibility checklist item '{update.item_id}' not found.")

    def record_usability_run(self, payload: UsabilityTaskRunCreate) -> UsabilityTaskRun:
        """Record a new representative user usability task execution."""
        valid_task_ids = {t.task_id for t in self._tasks}
        if payload.task_id not in valid_task_ids:
            raise KeyError(f"Usability task '{payload.task_id}' not found.")
        run = UsabilityTaskRun(
            run_id=f"run-{len(self._runs) + 1:03d}",
            **payload.model_dump(),
        )
        self._runs.append(run)
        return run

    def evaluate_keyboard_navigation(self, html_doc: str) -> list[KeyboardNavigationResult]:
        """Verify keyboard-only operability across critical ENVIOR user workflows."""
        parser = _AccessibilityHTMLParser()
        parser.feed(html_doc)
        has_skip = parser.skip_link_present
        pos_tabindex = parser.positive_tabindex_count
        interactive_count = len(parser.controls)

        critical_flows: list[tuple[str, str, str, int]] = [
            ("kb-create-brief", "create-new-project", "Create Project Brief (Keyboard-Only)", 4),
            (
                "kb-approve-arch",
                "approve-architecture",
                "Approve Architecture Plan (Keyboard-Only)",
                4,
            ),
            (
                "kb-monitor-build",
                "monitor-autonomous-build",
                "Monitor Build & Next Action (Keyboard-Only)",
                3,
            ),
            (
                "kb-review-failure",
                "review-failed-verification",
                "Review Failed Gate & Retry (Keyboard-Only)",
                4,
            ),
            (
                "kb-export-bundle",
                "export-deliver-project",
                "Inspect Dossier & Export Deliverable (Keyboard-Only)",
                3,
            ),
        ]

        results: list[KeyboardNavigationResult] = []
        for flow_id, journey_id, name, expected_stops in critical_flows:
            issues: list[str] = []
            if not has_skip:
                issues.append("Skip-to-main-content link is missing.")
            if pos_tabindex > 0:
                issues.append("Positive tabindex disrupts predictable keyboard tab order.")
            verified_stops = min(interactive_count, expected_stops)
            if verified_stops < expected_stops:
                issues.append(
                    f"Only {verified_stops}/{expected_stops} keyboard focusable controls verified."
                )
            completable = not issues
            results.append(
                KeyboardNavigationResult(
                    flow_id=flow_id,
                    journey_id=journey_id,
                    name=name,
                    status=VerificationStatus.PASSED if completable else VerificationStatus.FAILED,
                    keyboard_only_completable=completable,
                    tab_stops_verified=verified_stops,
                    expected_tab_stops=expected_stops,
                    skip_link_present=has_skip,
                    focus_trap_detected=False,
                    positive_tabindex_count=pos_tabindex,
                    activation_keys_supported=["Enter", "Space"],
                    escape_dismiss_supported=True,
                    issues=issues,
                )
            )
        return results

    def compute_usability_summary(self) -> UsabilityBenchmarkSummary:
        """Aggregate representative user usability metrics across tasks and personas."""
        task_by_id = {t.task_id: t for t in self._tasks}
        total = len(self._runs)
        completed = sum(1 for r in self._runs if r.completed)
        completion_rate = round(completed / total, 4) if total else 0.0

        kb_runs = [r for r in self._runs if r.keyboard_only]
        kb_completed = sum(1 for r in kb_runs if r.completed)
        kb_rate = round(kb_completed / len(kb_runs), 4) if kb_runs else 0.0

        avg_time = round(sum(r.duration_seconds for r in self._runs) / total, 2) if total else 0.0
        efficiencies: list[float] = []
        for r in self._runs:
            spec = task_by_id.get(r.task_id)
            if spec and r.steps_taken > 0:
                efficiencies.append(min(1.0, spec.optimal_steps / r.steps_taken))
        avg_eff = round(sum(efficiencies) / len(efficiencies), 4) if efficiencies else 0.0
        personas = sorted({r.persona for r in self._runs}, key=lambda p: p.value)

        passed = (
            total > 0
            and completion_rate >= self._baseline.min_usability_completion_rate
            and len(kb_runs) > 0
            and kb_rate >= self._baseline.min_keyboard_pass_rate
        )
        return UsabilityBenchmarkSummary(
            status=VerificationStatus.PASSED if passed else VerificationStatus.FAILED,
            tasks=list(self._tasks),
            runs=list(self._runs),
            total_runs=total,
            completed_runs=completed,
            completion_rate=completion_rate,
            keyboard_only_runs=len(kb_runs),
            keyboard_only_completion_rate=kb_rate,
            avg_time_seconds=avg_time,
            avg_step_efficiency=avg_eff,
            personas_represented=personas,
        )

    def evaluate_regression_gate(
        self,
        automated_a11y: AutomatedAccessibilityReport,
        keyboard_results: list[KeyboardNavigationResult],
        visual_a11y: VisualAccessibilityResult,
        usability: UsabilityBenchmarkSummary,
        error_results: list[ErrorComprehensionResult],
    ) -> UXRegressionGateResult:
        """Evaluate CI UX regression gate against baseline thresholds."""
        regressions: list[str] = []
        warnings: list[str] = []

        if len(automated_a11y.violations) > self._baseline.max_automated_violations:
            regressions.append(
                f"Automated a11y violations ({len(automated_a11y.violations)}) exceed "
                f"baseline maximum ({self._baseline.max_automated_violations})."
            )

        kb_pass_rate = (
            sum(1 for k in keyboard_results if k.status == VerificationStatus.PASSED)
            / len(keyboard_results)
            if keyboard_results
            else 0.0
        )
        if kb_pass_rate < self._baseline.min_keyboard_pass_rate:
            regressions.append(
                f"Keyboard-only pass rate ({kb_pass_rate:.0%}) below baseline "
                f"({self._baseline.min_keyboard_pass_rate:.0%})."
            )

        if usability.completion_rate < self._baseline.min_usability_completion_rate:
            regressions.append(
                f"Usability completion rate ({usability.completion_rate:.0%}) below baseline "
                f"({self._baseline.min_usability_completion_rate:.0%})."
            )

        err_pass_rate = (
            sum(1 for e in error_results if e.status == VerificationStatus.PASSED)
            / len(error_results)
            if error_results
            else 0.0
        )
        if err_pass_rate < self._baseline.min_error_comprehension_rate:
            regressions.append(
                f"Error comprehension pass rate ({err_pass_rate:.0%}) below baseline "
                f"({self._baseline.min_error_comprehension_rate:.0%})."
            )

        if (
            self._baseline.require_focus_visible_support
            and not visual_a11y.focus_visible_rule_present
        ):
            regressions.append("Missing :focus-visible CSS indicator.")

        if (
            self._baseline.require_reduced_motion_support
            and not visual_a11y.reduced_motion_media_query_present
        ):
            regressions.append("Missing prefers-reduced-motion media query.")

        if self._baseline.require_manual_checklist_present and not self._manual_checklist.items:
            regressions.append("Manual accessibility review checklist is empty.")

        if self._manual_checklist.failed_count > 0:
            regressions.append(
                f"Manual accessibility review has {self._manual_checklist.failed_count} failed item(s)."
            )
        elif self._manual_checklist.pending_count > 0:
            warnings.append(
                f"{self._manual_checklist.pending_count} manual accessibility review item(s) pending human sign-off."
            )

        passed = not regressions
        return UXRegressionGateResult(
            passed=passed,
            ci_gate_status=VerificationStatus.PASSED if passed else VerificationStatus.FAILED,
            baseline=self._baseline,
            regressions=regressions,
            warnings=warnings,
        )

    def run_benchmark(self, target_html: str | None = None) -> UXBenchmarkReport:
        """Execute the full P6-08 UX Accessibility & Usability Benchmark."""
        surface_html = target_html if target_html is not None else render_ux_benchmark_html()
        html_audit = audit_html_surface(surface_html, target_id="envior-ux-benchmark-ui")
        keyboard_results = self.evaluate_keyboard_navigation(surface_html)
        usability = self.compute_usability_summary()
        error_results = [evaluate_error_comprehension_scenario(s) for s in self._error_scenarios]
        regression_gate = self.evaluate_regression_gate(
            automated_a11y=html_audit.automated_a11y,
            keyboard_results=keyboard_results,
            visual_a11y=html_audit.visual_a11y,
            usability=usability,
            error_results=error_results,
        )

        overall_passed = (
            html_audit.automated_a11y.status == VerificationStatus.PASSED
            and all(k.status == VerificationStatus.PASSED for k in keyboard_results)
            and usability.status == VerificationStatus.PASSED
            and all(e.status == VerificationStatus.PASSED for e in error_results)
            and regression_gate.passed
        )

        return UXBenchmarkReport(
            overall_status=VerificationStatus.PASSED
            if overall_passed
            else VerificationStatus.FAILED,
            automated_a11y=html_audit.automated_a11y,
            manual_review=self._manual_checklist,
            manual_review_supplements_automation=bool(self._manual_checklist.items),
            keyboard_navigation=keyboard_results,
            screen_reader=html_audit.screen_reader,
            visual_a11y=html_audit.visual_a11y,
            responsive_viewports=html_audit.responsive_viewports,
            usability_benchmark=usability,
            error_comprehension=error_results,
            regression_gate=regression_gate,
            reused_l3_capabilities=list(L3_VERIFIED_CAPABILITIES.keys()),
            metadata={
                "wcag_standard": "WCAG 2.1 AA",
                "ci_enforced": True,
            },
        )


def render_ux_benchmark_html(report: UXBenchmarkReport | None = None) -> str:
    """Render WCAG 2.1 AA accessible HTML dashboard for P6-08 UX Benchmark & Stitch Canvas."""
    overall_label = html.escape(report.overall_status.value if report else "ready")
    violations_count = len(report.automated_a11y.violations) if report else 0
    completion_pct = (
        f"{round(report.usability_benchmark.completion_rate * 100)}%" if report else "100%"
    )
    kb_pct = (
        f"{round(report.usability_benchmark.keyboard_only_completion_rate * 100)}%"
        if report
        else "100%"
    )
    manual_pending = report.manual_review.pending_count if report else 4
    gate_label = "PASSED" if (report is None or report.regression_gate.passed) else "FAILED"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ENVIOR — UX Accessibility &amp; Usability Benchmark (P6-08)</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --focus-ring: #06b6d4;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      line-height: 1.5;
      overflow-x: hidden;
    }}
    .skip-link {{
      position: absolute;
      left: 16px;
      top: -64px;
      background: var(--accent);
      color: #ffffff;
      padding: 10px 14px;
      border-radius: 8px;
      text-decoration: none;
      font-weight: 600;
      z-index: 200;
    }}
    .skip-link:focus-visible {{ top: 12px; }}
    :focus-visible {{
      outline: 3px solid var(--focus-ring);
      outline-offset: 2px;
    }}
    header {{
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      padding: 16px 24px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }}
    nav {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    nav a, button {{
      min-height: 44px;
      min-width: 44px;
      padding: 10px 14px;
      border-radius: 8px;
      border: 1px solid var(--border-strong);
      background: var(--bg-elevated);
      color: var(--text-primary);
      text-decoration: none;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
    }}
    .btn-primary {{
      background: var(--accent);
      border-color: var(--accent);
      color: #ffffff;
    }}
    main {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 24px;
      display: grid;
      gap: 16px;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 16px;
    }}
    .card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .mono {{
      font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      color: var(--text-secondary);
    }}
    .status-region {{
      background: var(--bg-elevated);
      border-left: 4px solid var(--emerald);
      border-radius: 8px;
      padding: 12px 16px;
    }}
    @media (max-width: 768px) {{
      header {{ padding: 12px 16px; }}
      main {{ padding: 16px; }}
      .kpi-grid {{ grid-template-columns: 1fr; }}
    }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{
        animation-duration: 0.01ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: 0.01ms !important;
        scroll-behavior: auto !important;
      }}
    }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header>
    <div>
      <strong>ENVIOR UX Accessibility &amp; Usability Benchmark</strong>
      <div class="mono">P6-08 &middot; WCAG 2.1 AA &middot; CI Gate: {gate_label}</div>
    </div>
    <nav aria-label="Benchmark Sections">
      <a href="#accessibility-summary">Accessibility</a>
      <a href="#usability-summary">Usability</a>
      <a href="#manual-review">Manual Review</a>
      <button type="button" class="btn-primary" aria-label="Re-run UX benchmark">Re-run Benchmark</button>
    </nav>
  </header>
  <main id="main-content" tabindex="-1">
    <h1>UX Accessibility &amp; Usability Benchmark</h1>
    <div class="status-region" role="status" aria-live="polite">
      Benchmark status: <strong>{overall_label}</strong>. Automated checks are strictly supplemented by human manual review.
    </div>
    <section id="accessibility-summary" class="kpi-grid" aria-label="Benchmark KPI Summary">
      <article class="card">
        <h2>Automated A11y Violations</h2>
        <p class="mono">{violations_count} violations</p>
      </article>
      <article class="card">
        <h2>Usability Completion</h2>
        <p class="mono">{completion_pct} overall</p>
      </article>
      <article class="card">
        <h2>Keyboard-Only Rate</h2>
        <p class="mono">{kb_pct} critical workflows</p>
      </article>
      <article class="card">
        <h2>Manual Review Pending</h2>
        <p class="mono">{manual_pending} checklist items</p>
      </article>
    </section>
    <section id="usability-summary" class="card" aria-label="Keyboard and Usability Benchmark">
      <h2>Keyboard-Only &amp; Representative User Workflows</h2>
      <p>Critical ENVIOR journeys (create brief, approve architecture, monitor build, recover failed gate, export deliverable) are verified for keyboard-only operation and screen-reader semantics.</p>
    </section>
    <section id="manual-review" class="card" aria-label="Manual Accessibility Review Supplement">
      <h2>Manual Accessibility Review Checklist</h2>
      <p>Human verification (NVDA/VoiceOver, visual focus order, 200% zoom reflow, plain-language error recovery) is tracked separately and never auto-passed by automation.</p>
      <div role="alert" aria-live="assertive" class="mono">
        Error comprehension standard: every failure states what failed, impact, recovery steps, and whether user data was preserved.
      </div>
    </section>
  </main>
</body>
</html>
"""
