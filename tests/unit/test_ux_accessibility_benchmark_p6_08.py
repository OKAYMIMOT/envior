"""Unit and API tests for P6-08 UX Accessibility and Usability Benchmark."""

from __future__ import annotations

from pathlib import Path

from app.ux_accessibility_benchmark_routes import reset_ux_benchmark_service
from fastapi.testclient import TestClient

from app.main import app
from packages.common_models.ux_accessibility_benchmark import (
    ErrorComprehensionScenario,
    ManualAccessibilityUpdateRequest,
    ManualReviewStatus,
    RepresentativePersona,
    UsabilityTaskRunCreate,
    UXRegressionBaseline,
    VerificationStatus,
)
from packages.foundry_ui.ux_accessibility_benchmark import (
    L3_VERIFIED_CAPABILITIES,
    UXAccessibilityBenchmarkService,
    audit_html_surface,
    compute_contrast_ratio,
    evaluate_contrast_pairs,
    evaluate_error_comprehension_scenario,
    render_ux_benchmark_html,
)

EXPECTED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def test_reuses_all_eight_l3_verified_capabilities() -> None:
    service = UXAccessibilityBenchmarkService()
    caps = service.list_l3_capabilities()
    assert set(caps.keys()) == EXPECTED_L3_CAPABILITIES
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == EXPECTED_L3_CAPABILITIES
    assert all(entry["maturity"] == "L3" for entry in caps.values())


def test_wcag_contrast_ratio_math_and_envior_tokens() -> None:
    assert compute_contrast_ratio("#ffffff", "#000000") == 21.0
    assert compute_contrast_ratio("#777777", "#888888") < 4.5

    checks = evaluate_contrast_pairs()
    assert len(checks) >= 10
    assert all(c.passed for c in checks), [c for c in checks if not c.passed]


def test_dogfood_rendered_benchmark_ui_passes_full_accessibility_and_responsive_audit() -> None:
    html_doc = render_ux_benchmark_html()
    audit = audit_html_surface(html_doc, target_id="dogfood-p6-08-ui")

    assert audit.automated_a11y.status == VerificationStatus.PASSED
    assert audit.automated_a11y.violations == []
    assert audit.screen_reader.status == VerificationStatus.PASSED
    assert audit.screen_reader.h1_count == 1
    assert audit.screen_reader.heading_hierarchy_valid is True
    assert audit.screen_reader.live_regions_count >= 1
    assert audit.visual_a11y.status == VerificationStatus.PASSED
    assert audit.visual_a11y.focus_visible_rule_present is True
    assert audit.visual_a11y.reduced_motion_media_query_present is True
    assert len(audit.responsive_viewports) == 3
    assert all(vp.status == VerificationStatus.PASSED for vp in audit.responsive_viewports)


def test_html_audit_catches_screen_reader_focus_motion_and_responsive_defects() -> None:
    broken_html = """<!DOCTYPE html>
<html>
<head>
  <style>
    button:focus { outline: none; }
  </style>
</head>
<body>
  <h1>Title</h1>
  <h3>Skipped H2</h3>
  <button tabindex="3"></button>
  <img src="diagram.png" />
</body>
</html>
"""
    audit = audit_html_surface(broken_html, target_id="broken-surface")

    assert audit.automated_a11y.status == VerificationStatus.FAILED
    rule_ids = {v.rule_id for v in audit.automated_a11y.violations}
    assert {
        "html-has-lang",
        "document-title",
        "region-landmarks",
        "heading-order",
        "control-accessible-name",
        "image-alt",
        "tabindex-positive",
        "aria-live-region",
        "focus-visible",
        "no-outline-none",
        "reduced-motion",
        "responsive-mobile",
    }.issubset(rule_ids)
    assert audit.screen_reader.status == VerificationStatus.FAILED
    assert audit.visual_a11y.focus_outline_removed_without_fallback is True
    assert audit.visual_a11y.reduced_motion_media_query_present is False


def test_keyboard_only_critical_tasks_pass_and_detect_regressions() -> None:
    service = UXAccessibilityBenchmarkService()
    good_results = service.evaluate_keyboard_navigation(render_ux_benchmark_html())
    assert len(good_results) == 5
    assert all(r.status == VerificationStatus.PASSED for r in good_results)
    assert all(r.keyboard_only_completable for r in good_results)

    no_skip_html = (
        "<html lang='en'><body><main><button tabindex='2'>Go</button></main></body></html>"
    )
    bad_results = service.evaluate_keyboard_navigation(no_skip_html)
    assert all(r.status == VerificationStatus.FAILED for r in bad_results)
    assert any("Skip-to-main-content" in issue for issue in bad_results[0].issues)
    assert any("Positive tabindex" in issue for issue in bad_results[0].issues)


def test_manual_review_supplements_automation_and_is_never_auto_passed() -> None:
    service = UXAccessibilityBenchmarkService()
    report = service.run_benchmark()

    assert report.automated_a11y.status == VerificationStatus.PASSED
    assert report.manual_review_supplements_automation is True
    # Automated passing must NEVER auto-pass manual checklist items
    assert report.manual_review.pending_count == len(report.manual_review.items)
    assert report.manual_review.passed_count == 0
    assert report.regression_gate.passed is True
    assert any("pending human sign-off" in w for w in report.regression_gate.warnings)

    # Human reviewer records a manual failure -> CI regression gate must fail
    first_item_id = report.manual_review.items[0].item_id
    updated = service.record_manual_review(
        ManualAccessibilityUpdateRequest(
            item_id=first_item_id,
            status=ManualReviewStatus.FAILED,
            reviewer="a11y-specialist",
            notes="VoiceOver did not announce drawer state change.",
        )
    )
    assert updated.status == ManualReviewStatus.FAILED
    assert updated.reviewer == "a11y-specialist"

    after_fail = service.run_benchmark()
    assert after_fail.regression_gate.passed is False
    assert after_fail.overall_status == VerificationStatus.FAILED


def test_error_comprehension_and_recovery_clarity_enforcement() -> None:
    clear_error = ErrorComprehensionScenario(
        scenario_id="err-clear",
        title="Build failed",
        error_code="BUILD_FAIL",
        headline="Unit test suite failed",
        what_failed="Pytest failed on tests/test_auth.py::test_token_expiry with AssertionError.",
        impact="Preview deployment was halted; existing production preview remains live.",
        recovery_steps=["Fix token expiry calculation", "Click Re-run Verification"],
        data_preserved_statement="All workspace edits and prior build artifacts were preserved.",
        aria_live_role="alert",
        undo_or_retry_available=True,
    )
    clear_res = evaluate_error_comprehension_scenario(clear_error)
    assert clear_res.status == VerificationStatus.PASSED
    assert clear_res.comprehension_score == 1.0
    assert clear_res.missing_elements == []

    vague_error = ErrorComprehensionScenario(
        scenario_id="err-vague",
        title="Generic error",
        error_code="ERR_500",
        headline="Something went wrong",
        what_failed="Error",
        impact="",
        recovery_steps=[],
        data_preserved_statement="",
        aria_live_role=None,
        undo_or_retry_available=False,
    )
    vague_res = evaluate_error_comprehension_scenario(vague_error)
    assert vague_res.status == VerificationStatus.FAILED
    assert vague_res.comprehension_score == 0.0
    assert set(vague_res.missing_elements) == {
        "what_failed",
        "impact",
        "recovery_steps",
        "data_preservation_statement",
        "screen_reader_announcement",
        "recovery_action_available",
    }


def test_usability_benchmark_and_regression_gate_catch_abandonment_drop() -> None:
    service = UXAccessibilityBenchmarkService(
        baseline=UXRegressionBaseline(min_usability_completion_rate=0.90)
    )
    initial = service.run_benchmark()
    assert initial.usability_benchmark.status == VerificationStatus.PASSED
    assert initial.usability_benchmark.completion_rate == 1.0
    assert initial.usability_benchmark.keyboard_only_completion_rate == 1.0
    assert len(initial.usability_benchmark.personas_represented) == 4
    assert initial.regression_gate.passed is True

    # Record two abandoned runs so completion rate drops below 90%
    for _ in range(2):
        service.record_usability_run(
            UsabilityTaskRunCreate(
                task_id="task-approve-architecture",
                persona=RepresentativePersona.NON_TECHNICAL_FOUNDER,
                completed=False,
                keyboard_only=False,
                steps_taken=9,
                duration_seconds=210.0,
                clarifications_needed=3,
                abandonment_reason="Could not tell which architecture option was recommended.",
            )
        )

    regressed = service.run_benchmark()
    assert regressed.usability_benchmark.completion_rate < 0.90
    assert regressed.regression_gate.passed is False
    assert any("Usability completion rate" in r for r in regressed.regression_gate.regressions)


def test_control_plane_api_routes_and_ci_wiring() -> None:
    reset_ux_benchmark_service()
    client = TestClient(app)

    # 1. L3 capabilities
    r_caps = client.get("/api/v1/ux/accessibility-benchmark/capabilities/l3")
    assert r_caps.status_code == 200
    assert set(r_caps.json().keys()) == EXPECTED_L3_CAPABILITIES

    # 2. Full benchmark report
    r_report = client.get("/api/v1/ux/accessibility-benchmark/report")
    assert r_report.status_code == 200
    body = r_report.json()
    assert body["overall_status"] == "passed"
    assert body["regression_gate"]["passed"] is True
    assert set(body["reused_l3_capabilities"]) == EXPECTED_L3_CAPABILITIES

    # 3. Regression gate endpoint
    r_gate = client.get("/api/v1/ux/accessibility-benchmark/regression-gate")
    assert r_gate.status_code == 200
    assert r_gate.json()["ci_gate_status"] == "passed"

    # 4. Accessible UI route dogfoods and passes HTML audit endpoint
    r_ui = client.get("/api/v1/ux/accessibility-benchmark/ui")
    assert r_ui.status_code == 200
    assert "text/html" in r_ui.headers["content-type"]

    r_audit = client.post(
        "/api/v1/ux/accessibility-benchmark/audit-html",
        json={"target_id": "live-ui-route", "html": r_ui.text},
    )
    assert r_audit.status_code == 200
    assert r_audit.json()["automated_a11y"]["status"] == "passed"

    # 5. Record representative user usability run
    r_run = client.post(
        "/api/v1/ux/accessibility-benchmark/usability/runs",
        json={
            "task_id": "task-create-brief",
            "persona": "screen_reader_user",
            "completed": True,
            "keyboard_only": True,
            "assistive_tech": "VoiceOver",
            "steps_taken": 4,
            "duration_seconds": 72.5,
            "clarifications_needed": 0,
        },
    )
    assert r_run.status_code == 201
    assert r_run.json()["completed"] is True

    # 6. Manual review sign-off endpoint
    r_manual_list = client.get("/api/v1/ux/accessibility-benchmark/manual-review")
    assert r_manual_list.status_code == 200
    item_id = r_manual_list.json()["items"][0]["item_id"]

    r_manual_post = client.post(
        "/api/v1/ux/accessibility-benchmark/manual-review",
        json={
            "item_id": item_id,
            "status": "passed",
            "reviewer": "ux-researcher",
            "notes": "Verified with NVDA 2026 on Chromium.",
        },
    )
    assert r_manual_post.status_code == 200
    assert r_manual_post.json()["status"] == "passed"

    # 7. Error comprehension endpoint
    r_err = client.post(
        "/api/v1/ux/accessibility-benchmark/error-comprehension",
        json={
            "scenario_id": "err-api-check",
            "title": "Deploy failed",
            "error_code": "DEPLOY_ERR",
            "headline": "Preview container failed health check",
            "what_failed": "Container health endpoint /health returned HTTP 503 after 30s.",
            "impact": "New preview URL was not promoted; prior preview stays active.",
            "recovery_steps": ["Inspect container logs", "Click Retry Deploy"],
            "data_preserved_statement": "All repository commits and environment variables were preserved.",
            "aria_live_role": "alert",
            "undo_or_retry_available": True,
        },
    )
    assert r_err.status_code == 200
    assert r_err.json()["status"] == "passed"

    # 8. CI workflow enforces UX accessibility regression gate
    ci_path = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"
    ci_text = ci_path.read_text(encoding="utf-8")
    assert "test_ux_accessibility_benchmark_p6_08.py" in ci_text
