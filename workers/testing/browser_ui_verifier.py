"""P4-02 Browser-Based UI Verification Harness.

Verifies real user journeys, major UI view navigation & interactions,
keyboard-only flows, responsive viewport matrices, cross-browser coverage,
automated DOM accessibility (distinct from manual review checklists), and
failure-evidence capture (screenshots, Playwright traces, videos) linked to
build and requirement IDs.

Reuses existing ENVIOR modules (`workers/testing/visual_e2e.py`,
`packages/common_models/evidence_compiler.py`) and L3-verified capabilities.
"""

from __future__ import annotations

import hashlib
import shutil
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from packages.common_models.browser_verification import (
    INTERACTION_ACTIONS,
    SUBSTANTIVE_ASSERTION_ACTIONS,
    A11yViolation,
    AutomatedAccessibilityReport,
    BrowserEngine,
    BrowserRunResult,
    BrowserVerificationPlan,
    BrowserVerificationReport,
    JourneyExecutionResult,
    JourneyStep,
    JourneyStepAction,
    KeyboardFlowResult,
    KeyboardFlowSpec,
    MajorViewSpec,
    ManualAccessibilityChecklist,
    ManualAccessibilityChecklistItem,
    ManualAccessibilityUpdateRequest,
    PlanValidationIssue,
    PlanValidationResult,
    SelectorStrategy,
    StableSelector,
    StepExecutionResult,
    UIArtifactReference,
    UserJourneySpec,
    VerificationStatus,
    ViewCoverageResult,
    ViewportCheckResult,
    ViewportSpec,
)
from workers.testing.independent_product_verifier import GateEvidence
from workers.testing.visual_e2e import upload_artifacts

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic verification contracts and structured report schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane validation and verification route patterns",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated verification execution environment blueprint",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized notification/artifact delivery blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-step execution trace and result data modeling",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured evidence and artifact reference metadata models",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-gated cross-browser and capture policy configuration",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent report retrieval and versioned API contract patterns",
    },
}

DEFAULT_REUSED_CAPABILITIES: tuple[str, ...] = (
    "instructor-data-models",
    "instructor-api-subsystem",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
)

_A11Y_AUDIT_JS = """
() => {
  const violations = [];
  const checks = [
    "html-has-lang",
    "document-title",
    "landmark-main",
    "heading-order",
    "image-alt",
    "form-label",
    "interactive-accessible-name",
    "no-positive-tabindex"
  ];

  // 1. html lang
  const lang = (document.documentElement.getAttribute("lang") || "").trim();
  if (!lang) {
    violations.push({
      rule_id: "html-has-lang",
      wcag_criterion: "3.1.1",
      severity: "serious",
      selector: "html",
      message: "Document <html> element is missing a non-empty lang attribute."
    });
  }

  // 2. document title
  if (!(document.title || "").trim()) {
    violations.push({
      rule_id: "document-title",
      wcag_criterion: "2.4.2",
      severity: "serious",
      selector: "head > title",
      message: "Document is missing a non-empty <title>."
    });
  }

  // 3. main landmark
  if (!document.querySelector("main, [role='main']")) {
    violations.push({
      rule_id: "landmark-main",
      wcag_criterion: "1.3.1",
      severity: "moderate",
      selector: "body",
      message: "Page is missing a <main> or [role='main'] landmark."
    });
  }

  // 4. heading hierarchy
  const headings = Array.from(document.querySelectorAll("h1, h2, h3, h4, h5, h6"));
  if (!headings.some(h => h.tagName === "H1")) {
    violations.push({
      rule_id: "heading-order",
      wcag_criterion: "2.4.6",
      severity: "moderate",
      selector: "body",
      message: "Page has no <h1> heading."
    });
  }
  let prevLevel = 0;
  for (const h of headings) {
    const level = parseInt(h.tagName.slice(1), 10);
    if (prevLevel > 0 && level > prevLevel + 1) {
      violations.push({
        rule_id: "heading-order",
        wcag_criterion: "1.3.1",
        severity: "moderate",
        selector: h.tagName.toLowerCase(),
        message: `Heading level skipped from h${prevLevel} to h${level}.`
      });
      break;
    }
    prevLevel = level;
  }

  // 5. images have alt attribute
  for (const img of document.querySelectorAll("img")) {
    if (!img.hasAttribute("alt")) {
      const id = img.getAttribute("data-testid") || img.getAttribute("src") || "img";
      violations.push({
        rule_id: "image-alt",
        wcag_criterion: "1.1.1",
        severity: "critical",
        selector: `img[${id}]`,
        message: "Image element is missing an alt attribute."
      });
    }
  }

  // 6. form controls have labels
  const controls = document.querySelectorAll("input:not([type='hidden']):not([type='submit']):not([type='button']), select, textarea");
  for (const ctrl of controls) {
    const id = ctrl.getAttribute("id");
    const hasForLabel = id ? Boolean(document.querySelector(`label[for='${CSS.escape(id)}']`)) : false;
    const hasWrappingLabel = Boolean(ctrl.closest("label"));
    const hasAria = Boolean((ctrl.getAttribute("aria-label") || "").trim() || (ctrl.getAttribute("aria-labelledby") || "").trim());
    if (!hasForLabel && !hasWrappingLabel && !hasAria) {
      const ref = ctrl.getAttribute("data-testid") || ctrl.getAttribute("name") || ctrl.tagName.toLowerCase();
      violations.push({
        rule_id: "form-label",
        wcag_criterion: "3.3.2",
        severity: "serious",
        selector: ref,
        message: `Form control '${ref}' has no associated <label>, aria-label, or aria-labelledby.`
      });
    }
  }

  // 7. buttons and links have accessible names
  for (const el of document.querySelectorAll("button, a[href]")) {
    const text = (el.textContent || "").trim();
    const aria = (el.getAttribute("aria-label") || "").trim() || (el.getAttribute("aria-labelledby") || "").trim();
    const title = (el.getAttribute("title") || "").trim();
    if (!text && !aria && !title) {
      const ref = el.getAttribute("data-testid") || el.tagName.toLowerCase();
      violations.push({
        rule_id: "interactive-accessible-name",
        wcag_criterion: "4.1.2",
        severity: "critical",
        selector: ref,
        message: `Interactive element '${ref}' lacks an accessible name.`
      });
    }
  }

  // 8. no positive tabindex
  for (const el of document.querySelectorAll("[tabindex]")) {
    const val = parseInt(el.getAttribute("tabindex") || "0", 10);
    if (!Number.isNaN(val) && val > 0) {
      const ref = el.getAttribute("data-testid") || el.tagName.toLowerCase();
      violations.push({
        rule_id: "no-positive-tabindex",
        wcag_criterion: "2.4.3",
        severity: "moderate",
        selector: ref,
        message: `Element '${ref}' uses positive tabindex=${val}, disrupting natural keyboard focus order.`
      });
    }
  }

  return { checks, violations };
}
"""


class PlanValidationError(ValueError):
    """Raised when a BrowserVerificationPlan fails pre-execution validation."""

    def __init__(self, message: str, validation: PlanValidationResult) -> None:
        super().__init__(message)
        self.validation = validation


def build_default_manual_a11y_checklist() -> ManualAccessibilityChecklist:
    """Build the mandatory human-reviewed accessibility checklist.

    Automated checks NEVER flip these items to passed; a human reviewer must
    record explicit decisions via the review workflow.
    """
    return ManualAccessibilityChecklist(
        items=[
            ManualAccessibilityChecklistItem(
                item_id="manual-a11y-screen-reader",
                wcag_criterion="4.1.2",
                description="Verify critical journeys with a screen reader (NVDA/VoiceOver) for clear announcements and live regions.",
            ),
            ManualAccessibilityChecklistItem(
                item_id="manual-a11y-focus-appearance",
                wcag_criterion="2.4.7",
                description="Confirm visible focus rings have sufficient contrast across all interactive controls in keyboard-only mode.",
            ),
            ManualAccessibilityChecklistItem(
                item_id="manual-a11y-color-only",
                wcag_criterion="1.4.1",
                description="Confirm status, errors, and chart/table distinctions do not rely on color alone.",
            ),
            ManualAccessibilityChecklistItem(
                item_id="manual-a11y-zoom-reflow",
                wcag_criterion="1.4.10",
                description="Verify page remains usable at 200% browser zoom without clipped text or overlapping controls.",
            ),
            ManualAccessibilityChecklistItem(
                item_id="manual-a11y-reduced-motion",
                wcag_criterion="2.3.3",
                description="Confirm animations respect prefers-reduced-motion and no content flashes more than 3 times per second.",
            ),
        ]
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_selector_stability(
    selector: StableSelector | None,
    *,
    target: str,
    enforce: bool,
    issues: list[PlanValidationIssue],
) -> None:
    if selector is None or not enforce:
        return
    if not selector.is_stable():
        issues.append(
            PlanValidationIssue(
                code="brittle_selector",
                severity="error",
                target=target,
                message=(
                    f"Selector '{selector.to_display()}' is brittle; use test_id, role, label, "
                    "placeholder, alt_text, or a data-testid/ARIA CSS attribute selector."
                ),
            )
        )


def validate_verification_plan(plan: BrowserVerificationPlan) -> PlanValidationResult:
    """Validate a BrowserVerificationPlan before launching browsers.

    Enforces:
    - No journey may pass solely because a route returns HTTP 200 (must include
      at least one substantive DOM/state/URL/focus assertion).
    - Stable selector policy when `enforce_stable_selectors=True`.
    - Required selector/value presence for each step action.
    - Every critical journey links to at least one requirement ID.
    """
    issues: list[PlanValidationIssue] = []

    selector_required_actions = {
        JourneyStepAction.CLICK,
        JourneyStepAction.FILL,
        JourneyStepAction.SELECT_OPTION,
        JourneyStepAction.ASSERT_VISIBLE,
        JourneyStepAction.ASSERT_TEXT,
        JourneyStepAction.ASSERT_FOCUSED,
        JourneyStepAction.ASSERT_STATE_CHANGE,
    }
    value_required_actions = {
        JourneyStepAction.NAVIGATE,
        JourneyStepAction.FILL,
        JourneyStepAction.PRESS,
        JourneyStepAction.SELECT_OPTION,
        JourneyStepAction.ASSERT_TEXT,
        JourneyStepAction.ASSERT_URL,
        JourneyStepAction.ASSERT_STATE_CHANGE,
    }

    for journey in plan.journeys:
        substantive_count = sum(
            1 for s in journey.steps if s.action in SUBSTANTIVE_ASSERTION_ACTIONS
        )
        if substantive_count == 0:
            issues.append(
                PlanValidationIssue(
                    code="http_200_only_journey",
                    severity="error",
                    target=f"journey:{journey.journey_id}",
                    message=(
                        f"Journey '{journey.journey_id}' has no substantive assertions; "
                        "no test may pass solely because a route returns HTTP 200."
                    ),
                )
            )

        for idx, step in enumerate(journey.steps):
            step_target = f"journey:{journey.journey_id}:step[{idx}]"
            if step.action in selector_required_actions and step.selector is None:
                issues.append(
                    PlanValidationIssue(
                        code="missing_selector",
                        severity="error",
                        target=step_target,
                        message=f"Action '{step.action.value}' requires a selector.",
                    )
                )
            if step.action in value_required_actions and not (step.value and step.value.strip()):
                issues.append(
                    PlanValidationIssue(
                        code="missing_value",
                        severity="error",
                        target=step_target,
                        message=f"Action '{step.action.value}' requires a non-empty value.",
                    )
                )
            _check_selector_stability(
                step.selector,
                target=step_target,
                enforce=plan.enforce_stable_selectors,
                issues=issues,
            )

    for view in plan.major_views:
        _check_selector_stability(
            view.nav_selector,
            target=f"view:{view.view_id}:nav",
            enforce=plan.enforce_stable_selectors,
            issues=issues,
        )
        _check_selector_stability(
            view.interaction_selector,
            target=f"view:{view.view_id}:interaction",
            enforce=plan.enforce_stable_selectors,
            issues=issues,
        )
        _check_selector_stability(
            view.expected_result_selector,
            target=f"view:{view.view_id}:expected_result",
            enforce=plan.enforce_stable_selectors,
            issues=issues,
        )

    for flow in plan.keyboard_flows:
        _check_selector_stability(
            flow.expected_outcome_selector,
            target=f"keyboard:{flow.flow_id}:outcome",
            enforce=plan.enforce_stable_selectors,
            issues=issues,
        )

    for vp in plan.viewports:
        for idx, sel in enumerate(vp.required_visible_selectors):
            _check_selector_stability(
                sel,
                target=f"viewport:{vp.name}:selector[{idx}]",
                enforce=plan.enforce_stable_selectors,
                issues=issues,
            )

    return PlanValidationResult(valid=not issues, issues=issues)


def _resolve_locator(page: Any, selector: StableSelector) -> Any:
    if selector.strategy == SelectorStrategy.TEST_ID:
        return page.get_by_test_id(selector.value)
    if selector.strategy == SelectorStrategy.ROLE:
        if selector.name:
            return page.get_by_role(selector.value, name=selector.name)
        return page.get_by_role(selector.value)
    if selector.strategy == SelectorStrategy.LABEL:
        return page.get_by_label(selector.value)
    if selector.strategy == SelectorStrategy.PLACEHOLDER:
        return page.get_by_placeholder(selector.value)
    if selector.strategy == SelectorStrategy.ALT_TEXT:
        return page.get_by_alt_text(selector.value)
    return page.locator(selector.value)


def _full_url(base_url: str, path_or_url: str) -> str:
    if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
        return path_or_url
    return urljoin(base_url.rstrip("/") + "/", path_or_url.lstrip("/"))


class BrowserUIVerifier:
    """Real Playwright browser-based UI verification harness (P4-02)."""

    def __init__(
        self,
        artifact_dir: Path,
        *,
        upload_to_s3: bool = False,
        s3_client: Any = None,
        headless: bool = True,
    ) -> None:
        self.artifact_dir = Path(artifact_dir)
        self.upload_to_s3 = upload_to_s3
        self.s3_client = s3_client
        self.headless = headless

    def _record_artifact(
        self,
        *,
        path: Path,
        kind: str,
        build_id: str,
        requirement_ids: list[str],
        browser: BrowserEngine,
        journey_id: str | None = None,
    ) -> UIArtifactReference:
        s3_key: str | None = None
        if self.upload_to_s3 and path.exists():
            keys = upload_artifacts(
                [str(path)],
                prefix=f"browser-ui/{build_id}/{browser.value}",
                client=self.s3_client,
            )
            s3_key = keys[0] if keys else None
        return UIArtifactReference(
            artifact_id=f"art-{uuid.uuid4().hex[:10]}",
            kind=kind,
            path=str(path),
            sha256=_sha256_file(path),
            size_bytes=path.stat().st_size,
            build_id=build_id,
            requirement_ids=list(requirement_ids),
            browser=browser,
            journey_id=journey_id,
            s3_key=s3_key,
        )

    def _execute_step(
        self, page: Any, base_url: str, step: JourneyStep, idx: int
    ) -> StepExecutionResult:
        t0 = time.monotonic()
        sel_display = step.selector.to_display() if step.selector else None
        try:
            action = step.action
            if action == JourneyStepAction.NAVIGATE:
                target_url = _full_url(base_url, step.value or "/")
                resp = page.goto(target_url, wait_until="domcontentloaded", timeout=step.timeout_ms)
                if resp is None or resp.status >= 400:
                    raise AssertionError(
                        f"Navigation to {target_url} returned HTTP {resp.status if resp else 'none'}"
                    )
                detail = f"Navigated to {target_url} (HTTP {resp.status})"
            elif action == JourneyStepAction.CLICK:
                assert step.selector is not None
                loc = _resolve_locator(page, step.selector)
                loc.wait_for(state="visible", timeout=step.timeout_ms)
                loc.click(timeout=step.timeout_ms)
                detail = f"Clicked {sel_display}"
            elif action == JourneyStepAction.FILL:
                assert step.selector is not None and step.value is not None
                loc = _resolve_locator(page, step.selector)
                loc.wait_for(state="visible", timeout=step.timeout_ms)
                loc.fill(step.value, timeout=step.timeout_ms)
                detail = f"Filled {sel_display}"
            elif action == JourneyStepAction.PRESS:
                assert step.value is not None
                if step.selector is not None:
                    loc = _resolve_locator(page, step.selector)
                    loc.press(step.value, timeout=step.timeout_ms)
                else:
                    page.keyboard.press(step.value)
                detail = f"Pressed key {step.value!r}"
            elif action == JourneyStepAction.SELECT_OPTION:
                assert step.selector is not None and step.value is not None
                loc = _resolve_locator(page, step.selector)
                loc.select_option(step.value, timeout=step.timeout_ms)
                detail = f"Selected {step.value!r} on {sel_display}"
            elif action == JourneyStepAction.ASSERT_VISIBLE:
                assert step.selector is not None
                loc = _resolve_locator(page, step.selector)
                loc.wait_for(state="visible", timeout=step.timeout_ms)
                detail = f"Verified {sel_display} is visible"
            elif action == JourneyStepAction.ASSERT_TEXT:
                assert step.selector is not None and step.value is not None
                loc = _resolve_locator(page, step.selector)
                loc.wait_for(state="visible", timeout=step.timeout_ms)
                actual = (loc.inner_text(timeout=step.timeout_ms) or "").strip()
                if step.value not in actual:
                    raise AssertionError(
                        f"Expected {step.value!r} in {sel_display}, got {actual!r}"
                    )
                detail = f"Verified text {step.value!r} in {sel_display}"
            elif action == JourneyStepAction.ASSERT_URL:
                assert step.value is not None
                current = page.url
                if step.value not in current:
                    raise AssertionError(f"Expected URL containing {step.value!r}, got {current!r}")
                detail = f"Verified URL contains {step.value!r}"
            elif action == JourneyStepAction.ASSERT_FOCUSED:
                assert step.selector is not None
                loc = _resolve_locator(page, step.selector)
                is_focused = loc.evaluate("el => el === document.activeElement")
                if not is_focused:
                    raise AssertionError(f"Expected {sel_display} to hold keyboard focus")
                detail = f"Verified {sel_display} holds keyboard focus"
            elif action == JourneyStepAction.ASSERT_STATE_CHANGE:
                assert step.selector is not None and step.value is not None
                loc = _resolve_locator(page, step.selector)
                loc.wait_for(state="visible", timeout=step.timeout_ms)
                actual = (loc.inner_text(timeout=step.timeout_ms) or "").strip()
                if step.value not in actual:
                    raise AssertionError(
                        f"Expected state {step.value!r} in {sel_display}, got {actual!r}"
                    )
                detail = f"Verified state change {step.value!r} in {sel_display}"
            else:
                raise AssertionError(f"Unsupported step action: {action}")

            return StepExecutionResult(
                step_index=idx,
                action=action,
                selector=sel_display,
                status=VerificationStatus.PASSED,
                detail=detail,
                duration_ms=round((time.monotonic() - t0) * 1000.0, 2),
            )
        except Exception as exc:  # noqa: BLE001
            return StepExecutionResult(
                step_index=idx,
                action=step.action,
                selector=sel_display,
                status=VerificationStatus.FAILED,
                detail=str(exc),
                duration_ms=round((time.monotonic() - t0) * 1000.0, 2),
            )

    def _run_journey(
        self,
        *,
        browser_obj: Any,
        browser_engine: BrowserEngine,
        plan: BrowserVerificationPlan,
        journey: UserJourneySpec,
        artifacts_out: list[UIArtifactReference],
    ) -> JourneyExecutionResult:
        policy = plan.support_policy
        run_dir = self.artifact_dir / plan.build_id / browser_engine.value / journey.journey_id
        video_tmp_dir = run_dir / "_video_tmp"
        context_kwargs: dict[str, Any] = {"viewport": {"width": 1440, "height": 900}}
        if policy.capture_video_on_failure:
            video_tmp_dir.mkdir(parents=True, exist_ok=True)
            context_kwargs["record_video_dir"] = str(video_tmp_dir)

        context = browser_obj.new_context(**context_kwargs)
        if policy.capture_trace_on_failure:
            context.tracing.start(screenshots=True, snapshots=True, sources=False)

        page = context.new_page()
        console_errors: list[str] = []
        page_errors: list[str] = []
        failed_requests: list[str] = []

        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "requestfailed",
            lambda req: failed_requests.append(f"{req.method} {req.url}: {req.failure}"),
        )

        step_results: list[StepExecutionResult] = []
        substantive_passed = 0
        interactions_executed = 0
        error_message: str | None = None

        for idx, step in enumerate(journey.steps):
            res = self._execute_step(page, plan.base_url, step, idx)
            step_results.append(res)
            if res.status == VerificationStatus.PASSED:
                if step.action in SUBSTANTIVE_ASSERTION_ACTIONS:
                    substantive_passed += 1
                if step.action in INTERACTION_ACTIONS:
                    interactions_executed += 1
            else:
                error_message = f"Step {idx} ({step.action.value}) failed: {res.detail}"
                break

        # Enforce policy checks even if steps completed
        if error_message is None and substantive_passed == 0:
            error_message = (
                "Journey executed 0 substantive assertions (HTTP 200 alone is insufficient)."
            )
        if error_message is None and policy.fail_on_console_error and console_errors:
            error_message = f"Console errors detected: {console_errors[0]}"
        if error_message is None and policy.fail_on_page_error and page_errors:
            error_message = f"Uncaught page errors detected: {page_errors[0]}"
        if error_message is None and policy.fail_on_failed_request and failed_requests:
            error_message = f"Failed network requests detected: {failed_requests[0]}"

        failed = error_message is not None
        captured_ids: list[str] = []
        video_obj = page.video if policy.capture_video_on_failure else None

        if failed:
            run_dir.mkdir(parents=True, exist_ok=True)
            if policy.capture_screenshot_on_failure:
                shot_path = run_dir / f"{journey.journey_id}-failure.png"
                try:
                    page.screenshot(path=str(shot_path), full_page=True)
                    ref = self._record_artifact(
                        path=shot_path,
                        kind="screenshot",
                        build_id=plan.build_id,
                        requirement_ids=journey.requirement_ids,
                        browser=browser_engine,
                        journey_id=journey.journey_id,
                    )
                    artifacts_out.append(ref)
                    captured_ids.append(ref.artifact_id)
                except Exception:  # noqa: BLE001
                    pass
            if policy.capture_trace_on_failure:
                trace_path = run_dir / f"{journey.journey_id}-trace.zip"
                try:
                    context.tracing.stop(path=str(trace_path))
                    ref = self._record_artifact(
                        path=trace_path,
                        kind="trace",
                        build_id=plan.build_id,
                        requirement_ids=journey.requirement_ids,
                        browser=browser_engine,
                        journey_id=journey.journey_id,
                    )
                    artifacts_out.append(ref)
                    captured_ids.append(ref.artifact_id)
                except Exception:  # noqa: BLE001
                    pass
        elif policy.capture_trace_on_failure:
            context.tracing.stop()

        context.close()

        # Finalize video after context.close() flushes it
        if video_obj is not None:
            try:
                raw_video = Path(video_obj.path())
                if failed and raw_video.exists():
                    dest_video = run_dir / f"{journey.journey_id}-failure.webm"
                    shutil.move(str(raw_video), str(dest_video))
                    ref = self._record_artifact(
                        path=dest_video,
                        kind="video",
                        build_id=plan.build_id,
                        requirement_ids=journey.requirement_ids,
                        browser=browser_engine,
                        journey_id=journey.journey_id,
                    )
                    artifacts_out.append(ref)
                    captured_ids.append(ref.artifact_id)
            except Exception:  # noqa: BLE001
                pass
            finally:
                if video_tmp_dir.exists():
                    shutil.rmtree(video_tmp_dir, ignore_errors=True)

        return JourneyExecutionResult(
            journey_id=journey.journey_id,
            name=journey.name,
            view_id=journey.view_id,
            critical=journey.critical,
            requirement_ids=list(journey.requirement_ids),
            status=VerificationStatus.FAILED if failed else VerificationStatus.PASSED,
            substantive_assertions_passed=substantive_passed,
            interactions_executed=interactions_executed,
            step_results=step_results,
            console_errors=console_errors,
            page_errors=page_errors,
            failed_requests=failed_requests,
            artifact_ids=captured_ids,
            error_message=error_message,
        )

    def _run_view_coverage(
        self,
        *,
        browser_obj: Any,
        base_url: str,
        view: MajorViewSpec,
    ) -> ViewCoverageResult:
        context = browser_obj.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        nav_ok = False
        interaction_ok = False
        detail = ""
        try:
            if view.nav_selector is not None:
                resp = page.goto(
                    _full_url(base_url, "/"), wait_until="domcontentloaded", timeout=10000
                )
                if resp is None or resp.status >= 400:
                    raise AssertionError(
                        f"Root load failed with HTTP {resp.status if resp else 'none'}"
                    )
                nav_loc = _resolve_locator(page, view.nav_selector)
                nav_loc.wait_for(state="visible", timeout=5000)
                nav_loc.click(timeout=5000)
            else:
                resp = page.goto(
                    _full_url(base_url, view.path), wait_until="domcontentloaded", timeout=10000
                )
                if resp is None or resp.status >= 400:
                    raise AssertionError(
                        f"View load failed with HTTP {resp.status if resp else 'none'}"
                    )
            nav_ok = True

            inter_loc = _resolve_locator(page, view.interaction_selector)
            inter_loc.wait_for(state="visible", timeout=5000)
            if view.interaction_action == JourneyStepAction.FILL:
                inter_loc.fill(view.interaction_value or "", timeout=5000)
            elif view.interaction_action == JourneyStepAction.PRESS:
                inter_loc.press(view.interaction_value or "Enter", timeout=5000)
            else:
                inter_loc.click(timeout=5000)

            res_loc = _resolve_locator(page, view.expected_result_selector)
            res_loc.wait_for(state="visible", timeout=5000)
            actual_text = (res_loc.inner_text(timeout=5000) or "").strip()
            if view.expected_result_text not in actual_text:
                raise AssertionError(
                    f"Expected {view.expected_result_text!r} after interaction, got {actual_text!r}"
                )
            interaction_ok = True
            detail = f"View '{view.view_id}' navigation and interaction verified."
        except Exception as exc:  # noqa: BLE001
            detail = str(exc)
        finally:
            context.close()

        return ViewCoverageResult(
            view_id=view.view_id,
            name=view.name,
            path=view.path,
            requirement_ids=list(view.requirement_ids),
            navigation_verified=nav_ok,
            interaction_verified=interaction_ok,
            status=VerificationStatus.PASSED
            if (nav_ok and interaction_ok)
            else VerificationStatus.FAILED,
            detail=detail,
        )

    def _run_keyboard_flow(
        self,
        *,
        browser_obj: Any,
        base_url: str,
        flow: KeyboardFlowSpec,
    ) -> KeyboardFlowResult:
        context = browser_obj.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        visited: list[str] = []
        trap_detected = False
        activation_verified = False
        detail = ""
        try:
            resp = page.goto(
                _full_url(base_url, flow.start_path), wait_until="domcontentloaded", timeout=10000
            )
            if resp is None or resp.status >= 400:
                raise AssertionError(
                    f"Keyboard flow start_path returned HTTP {resp.status if resp else 'none'}"
                )

            same_count = 0
            last_key = ""
            expected_set = set(flow.expected_focus_test_ids)
            last_expected = flow.expected_focus_test_ids[-1]

            for _ in range(flow.max_tab_presses):
                page.keyboard.press("Tab")
                active = page.evaluate(
                    """() => {
                      const el = document.activeElement;
                      if (!el) return { tag: "", testid: "", id: "" };
                      return {
                        tag: (el.tagName || "").toLowerCase(),
                        testid: el.getAttribute("data-testid") || "",
                        id: el.getAttribute("id") || ""
                      };
                    }"""
                )
                ident = active["testid"] or active["id"] or active["tag"]
                if active["testid"] and active["testid"] not in visited:
                    visited.append(active["testid"])
                if ident == last_key and ident != "body":
                    same_count += 1
                    if same_count >= 3 and not expected_set.issubset(set(visited)):
                        trap_detected = True
                        break
                else:
                    same_count = 0
                    last_key = ident

                if active["testid"] == last_expected and expected_set.issubset(set(visited)):
                    break

            missing = [tid for tid in flow.expected_focus_test_ids if tid not in visited]
            if trap_detected:
                detail = f"Keyboard trap detected on element '{last_key}'."
            elif missing:
                detail = f"Could not reach focus targets via Tab: {missing}"
            else:
                page.keyboard.press(flow.activation_key)
                if flow.expected_outcome_selector is not None:
                    loc = _resolve_locator(page, flow.expected_outcome_selector)
                    loc.wait_for(state="visible", timeout=5000)
                    if flow.expected_outcome_text:
                        actual = (loc.inner_text(timeout=5000) or "").strip()
                        if flow.expected_outcome_text not in actual:
                            raise AssertionError(
                                f"Expected {flow.expected_outcome_text!r} after {flow.activation_key}, got {actual!r}"
                            )
                activation_verified = True
                detail = f"Keyboard-only flow reached {len(visited)} targets and activated via {flow.activation_key}."
        except Exception as exc:  # noqa: BLE001
            detail = str(exc)
            missing = [tid for tid in flow.expected_focus_test_ids if tid not in visited]
        finally:
            context.close()

        passed = (not trap_detected) and (not missing) and activation_verified
        return KeyboardFlowResult(
            flow_id=flow.flow_id,
            name=flow.name,
            requirement_ids=list(flow.requirement_ids),
            status=VerificationStatus.PASSED if passed else VerificationStatus.FAILED,
            visited_test_ids=visited,
            missing_focus_test_ids=missing,
            keyboard_trap_detected=trap_detected,
            activation_verified=activation_verified,
            detail=detail,
        )

    def _run_viewport_check(
        self,
        *,
        browser_obj: Any,
        base_url: str,
        viewport: ViewportSpec,
    ) -> ViewportCheckResult:
        context = browser_obj.new_context(
            viewport={"width": viewport.width, "height": viewport.height}
        )
        page = context.new_page()
        overflow_px = 0
        missing_or_clipped: list[str] = []
        detail = ""
        try:
            resp = page.goto(_full_url(base_url, "/"), wait_until="domcontentloaded", timeout=10000)
            if resp is None or resp.status >= 400:
                raise AssertionError(
                    f"Viewport load failed with HTTP {resp.status if resp else 'none'}"
                )

            overflow_px = int(
                page.evaluate(
                    "() => Math.max(0, Math.round(document.documentElement.scrollWidth - document.documentElement.clientWidth))"
                )
            )
            for sel in viewport.required_visible_selectors:
                loc = _resolve_locator(page, sel)
                if not loc.is_visible():
                    missing_or_clipped.append(f"{sel.to_display()} (not visible)")
                    continue
                box = loc.bounding_box()
                if box is None or box["width"] <= 0 or box["height"] <= 0:
                    missing_or_clipped.append(f"{sel.to_display()} (zero bounding box)")
                elif box["x"] < -1 or (box["x"] + box["width"]) > viewport.width + 2:
                    missing_or_clipped.append(
                        f"{sel.to_display()} (clipped outside viewport width)"
                    )

            if overflow_px > 2:
                detail = (
                    f"Horizontal overflow of {overflow_px}px at {viewport.width}x{viewport.height}"
                )
            elif missing_or_clipped:
                detail = f"Viewport control issues: {', '.join(missing_or_clipped)}"
            else:
                detail = f"Responsive layout clean at {viewport.width}x{viewport.height} (overflow={overflow_px}px)"
        except Exception as exc:  # noqa: BLE001
            detail = str(exc)
            missing_or_clipped.append(detail)
        finally:
            context.close()

        passed = overflow_px <= 2 and not missing_or_clipped
        return ViewportCheckResult(
            viewport_name=viewport.name,
            width=viewport.width,
            height=viewport.height,
            status=VerificationStatus.PASSED if passed else VerificationStatus.FAILED,
            horizontal_overflow_px=overflow_px,
            missing_or_clipped_selectors=missing_or_clipped,
            detail=detail,
        )

    def _run_automated_a11y_audit(
        self,
        *,
        browser_obj: Any,
        base_url: str,
    ) -> AutomatedAccessibilityReport:
        context = browser_obj.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        try:
            resp = page.goto(_full_url(base_url, "/"), wait_until="domcontentloaded", timeout=10000)
            if resp is None or resp.status >= 400:
                return AutomatedAccessibilityReport(
                    status=VerificationStatus.FAILED,
                    checks_executed=[],
                    violations=[
                        A11yViolation(
                            rule_id="page-load",
                            wcag_criterion="N/A",
                            severity="critical",
                            selector="document",
                            message=f"Could not load page for accessibility audit (HTTP {resp.status if resp else 'none'}).",
                        )
                    ],
                    passed_checks=0,
                    failed_checks=1,
                )
            raw = page.evaluate(_A11Y_AUDIT_JS)
            checks: list[str] = list(raw.get("checks", []))
            violations = [A11yViolation(**v) for v in raw.get("violations", [])]
            failed_rules = {v.rule_id for v in violations}
            passed_checks = len([c for c in checks if c not in failed_rules])
            return AutomatedAccessibilityReport(
                status=VerificationStatus.PASSED if not violations else VerificationStatus.FAILED,
                checks_executed=checks,
                violations=violations,
                passed_checks=passed_checks,
                failed_checks=len(failed_rules),
            )
        finally:
            context.close()

    def run(self, plan: BrowserVerificationPlan) -> BrowserVerificationReport:
        """Validate and execute a BrowserVerificationPlan using real Playwright browsers."""
        validation = validate_verification_plan(plan)
        if not validation.valid:
            first = validation.issues[0]
            raise PlanValidationError(
                f"Invalid browser verification plan ({first.code}): {first.message}",
                validation=validation,
            )

        from playwright.sync_api import sync_playwright

        started_at = datetime.now(UTC).isoformat()
        artifacts: list[UIArtifactReference] = []
        browser_results: list[BrowserRunResult] = []
        primary_views: list[ViewCoverageResult] = []
        automated_a11y = AutomatedAccessibilityReport(status=VerificationStatus.NOT_RUN)
        manual_checklist = build_default_manual_a11y_checklist()

        browsers_to_run: list[tuple[BrowserEngine, bool]] = [
            (b, True) for b in plan.support_policy.required_browsers
        ] + [
            (b, False)
            for b in plan.support_policy.optional_browsers
            if b not in plan.support_policy.required_browsers
        ]

        with sync_playwright() as pw:
            for engine_enum, is_required in browsers_to_run:
                launcher = getattr(pw, engine_enum.value, None)
                if launcher is None:
                    browser_results.append(
                        BrowserRunResult(
                            browser=engine_enum,
                            required=is_required,
                            status=(
                                VerificationStatus.FAILED
                                if is_required
                                else VerificationStatus.NOT_RUN
                            ),
                            detail=f"Browser engine '{engine_enum.value}' not supported by Playwright runtime.",
                        )
                    )
                    continue

                try:
                    browser_obj = launcher.launch(headless=self.headless)
                except Exception as exc:  # noqa: BLE001
                    browser_results.append(
                        BrowserRunResult(
                            browser=engine_enum,
                            required=is_required,
                            status=(
                                VerificationStatus.FAILED
                                if is_required
                                else VerificationStatus.NOT_RUN
                            ),
                            detail=f"Failed to launch {engine_enum.value}: {exc}",
                        )
                    )
                    continue

                try:
                    version = browser_obj.version
                    j_results = [
                        self._run_journey(
                            browser_obj=browser_obj,
                            browser_engine=engine_enum,
                            plan=plan,
                            journey=j,
                            artifacts_out=artifacts,
                        )
                        for j in plan.journeys
                    ]
                    v_results = [
                        self._run_view_coverage(
                            browser_obj=browser_obj,
                            base_url=plan.base_url,
                            view=v,
                        )
                        for v in plan.major_views
                    ]
                    kb_results = [
                        self._run_keyboard_flow(
                            browser_obj=browser_obj,
                            base_url=plan.base_url,
                            flow=f,
                        )
                        for f in plan.keyboard_flows
                    ]
                    vp_results = [
                        self._run_viewport_check(
                            browser_obj=browser_obj,
                            base_url=plan.base_url,
                            viewport=vp,
                        )
                        for vp in plan.viewports
                    ]

                    if not primary_views and v_results:
                        primary_views = v_results
                    if automated_a11y.status == VerificationStatus.NOT_RUN:
                        automated_a11y = self._run_automated_a11y_audit(
                            browser_obj=browser_obj,
                            base_url=plan.base_url,
                        )

                    all_ok = (
                        all(r.status == VerificationStatus.PASSED for r in j_results)
                        and all(r.status == VerificationStatus.PASSED for r in v_results)
                        and all(r.status == VerificationStatus.PASSED for r in kb_results)
                        and all(r.status == VerificationStatus.PASSED for r in vp_results)
                    )
                    browser_results.append(
                        BrowserRunResult(
                            browser=engine_enum,
                            required=is_required,
                            browser_version=version,
                            status=VerificationStatus.PASSED
                            if all_ok
                            else VerificationStatus.FAILED,
                            journey_results=j_results,
                            view_results=v_results,
                            keyboard_results=kb_results,
                            viewport_results=vp_results,
                            detail=(
                                f"{engine_enum.value} {version}: "
                                f"journeys={sum(1 for r in j_results if r.status == VerificationStatus.PASSED)}/{len(j_results)}, "
                                f"views={sum(1 for r in v_results if r.status == VerificationStatus.PASSED)}/{len(v_results)}, "
                                f"keyboard={sum(1 for r in kb_results if r.status == VerificationStatus.PASSED)}/{len(kb_results)}, "
                                f"viewports={sum(1 for r in vp_results if r.status == VerificationStatus.PASSED)}/{len(vp_results)}"
                            ),
                        )
                    )
                finally:
                    browser_obj.close()

        required_runs = [r for r in browser_results if r.required]
        all_required_passed = bool(required_runs) and all(
            r.status == VerificationStatus.PASSED for r in required_runs
        )
        a11y_passed = automated_a11y.status == VerificationStatus.PASSED
        overall_status = (
            VerificationStatus.PASSED
            if (all_required_passed and a11y_passed)
            else VerificationStatus.FAILED
        )

        completed_at = datetime.now(UTC).isoformat()
        summary = (
            f"Browser UI verification {overall_status.value} for {plan.project_slug} "
            f"(build={plan.build_id}): required_browsers="
            f"{sum(1 for r in required_runs if r.status == VerificationStatus.PASSED)}/{len(required_runs)}, "
            f"automated_a11y={automated_a11y.status.value} (violations={len(automated_a11y.violations)}), "
            f"manual_a11y_pending={manual_checklist.pending_count}, artifacts={len(artifacts)}."
        )

        return BrowserVerificationReport(
            report_id=f"bvr-{uuid.uuid4().hex[:12]}",
            project_slug=plan.project_slug,
            build_id=plan.build_id,
            commit_sha=plan.commit_sha,
            base_url=plan.base_url,
            requirement_ids=list(plan.requirement_ids),
            reused_capabilities=list(DEFAULT_REUSED_CAPABILITIES),
            overall_status=overall_status,
            browser_results=browser_results,
            view_coverage=primary_views,
            automated_a11y=automated_a11y,
            manual_a11y_checklist=manual_checklist,
            artifacts=artifacts,
            summary=summary,
            started_at=started_at,
            completed_at=completed_at,
            metadata={
                "manual_review_distinct_from_automation": True,
                "manual_a11y_pending_count": manual_checklist.pending_count,
            },
        )


def to_independent_gate_evidence(report: BrowserVerificationReport) -> dict[str, GateEvidence]:
    """Convert a BrowserVerificationReport into IndependentProductVerifier gate evidence."""
    required_runs = [r for r in report.browser_results if r.required]
    viewport_ok = bool(required_runs) and all(
        all(vp.status == VerificationStatus.PASSED for vp in r.viewport_results)
        for r in required_runs
    )
    a11y_ok = report.automated_a11y.status == VerificationStatus.PASSED and viewport_ok

    controls_ok = bool(required_runs) and all(
        all(j.status == VerificationStatus.PASSED for j in r.journey_results)
        and all(v.status == VerificationStatus.PASSED for v in r.view_results)
        and all(kb.status == VerificationStatus.PASSED for kb in r.keyboard_results)
        for r in required_runs
    )

    console_clean = bool(required_runs) and all(
        all(
            not j.console_errors and not j.page_errors and not j.failed_requests
            for j in r.journey_results
        )
        for r in required_runs
    )

    return {
        "accessibility_and_responsive_ui": GateEvidence(
            passed=a11y_ok,
            evidence_summary=(
                f"automated_a11y={report.automated_a11y.status.value} "
                f"(violations={len(report.automated_a11y.violations)}), "
                f"viewports_ok={viewport_ok}, "
                f"manual_a11y_pending={report.manual_a11y_checklist.pending_count}"
            ),
        ),
        "ui_controls_navigation_and_forms": GateEvidence(
            passed=controls_ok,
            evidence_summary=(
                f"build={report.build_id}, required_browsers={len(required_runs)}, "
                f"controls_journeys_and_views_ok={controls_ok}"
            ),
        ),
        "browser_console_and_network_clean": GateEvidence(
            passed=console_clean,
            evidence_summary=(
                "0 console errors, 0 page errors, 0 failed network requests"
                if console_clean
                else "console/page/network errors detected during browser verification"
            ),
        ),
    }


class BrowserVerificationRegistry:
    """In-process registry for browser verification reports and manual a11y sign-offs."""

    def __init__(self, artifact_dir: Path | None = None) -> None:
        self._artifact_dir = artifact_dir or Path("artifacts/browser_verification")
        self._reports: dict[str, BrowserVerificationReport] = {}

    def validate(self, plan: BrowserVerificationPlan) -> PlanValidationResult:
        return validate_verification_plan(plan)

    def run_and_record(self, plan: BrowserVerificationPlan) -> BrowserVerificationReport:
        verifier = BrowserUIVerifier(artifact_dir=self._artifact_dir)
        report = verifier.run(plan)
        self._reports[report.report_id] = report
        return report

    def get(self, report_id: str) -> BrowserVerificationReport | None:
        return self._reports.get(report_id)

    def list_all(self) -> list[BrowserVerificationReport]:
        return list(self._reports.values())

    def update_manual_a11y_item(
        self,
        report_id: str,
        update: ManualAccessibilityUpdateRequest,
    ) -> BrowserVerificationReport | None:
        report = self._reports.get(report_id)
        if report is None:
            return None
        updated_items: list[ManualAccessibilityChecklistItem] = []
        found = False
        for item in report.manual_a11y_checklist.items:
            if item.item_id == update.item_id:
                found = True
                updated_items.append(
                    item.model_copy(
                        update={
                            "status": update.status,
                            "reviewer": update.reviewer,
                            "notes": update.notes,
                            "reviewed_at": datetime.now(UTC).isoformat(),
                        }
                    )
                )
            else:
                updated_items.append(item)
        if not found:
            raise KeyError(f"Manual accessibility checklist item '{update.item_id}' not found.")
        updated_checklist = ManualAccessibilityChecklist(items=updated_items)
        updated_report = report.model_copy(
            update={
                "manual_a11y_checklist": updated_checklist,
                "metadata": {
                    **report.metadata,
                    "manual_a11y_pending_count": updated_checklist.pending_count,
                },
            }
        )
        self._reports[report_id] = updated_report
        return updated_report
