"""Unit and real Playwright browser integration tests for P4-02 Browser-Based UI Verification."""

from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.browser_verification_routes import (  # noqa: E402
    reset_browser_verification_registry,
)
from app.browser_verification_routes import (  # noqa: E402
    router as browser_verification_router,
)
from fastapi import FastAPI  # noqa: E402

from packages.common_models.browser_verification import (  # noqa: E402
    BrowserEngine,
    BrowserSupportPolicy,
    BrowserVerificationPlan,
    JourneyStep,
    JourneyStepAction,
    KeyboardFlowSpec,
    MajorViewSpec,
    ManualReviewStatus,
    SelectorStrategy,
    StableSelector,
    UserJourneySpec,
    VerificationStatus,
    ViewportSpec,
)
from workers.testing.browser_ui_verifier import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    BrowserUIVerifier,
    to_independent_gate_evidence,
    validate_verification_plan,
)

GOOD_APP_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR Verification Fixture App</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, sans-serif; padding: 16px; max-width: 100vw; overflow-x: hidden; }
    nav { display: flex; gap: 12px; margin-bottom: 16px; flex-wrap: wrap; }
    main { max-width: 720px; width: 100%; }
    input, button { padding: 8px 12px; font-size: 14px; }
  </style>
</head>
<body>
  <header>
    <nav aria-label="Primary">
      <a href="/" data-testid="nav-home">Home</a>
      <a href="/settings" data-testid="nav-settings">Settings</a>
    </nav>
  </header>
  <main>
    <h1 data-testid="page-heading">Task Workspace</h1>
    <img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7" alt="Workspace badge" width="16" height="16" />
    <form id="task-form">
      <label for="task-input">Task title</label>
      <input id="task-input" data-testid="task-input" type="text" placeholder="Enter task" />
      <button type="submit" data-testid="add-task-btn">Add Task</button>
    </form>
    <div data-testid="task-status" role="status">Ready</div>
    <ul data-testid="task-list"></ul>
  </main>
  <script>
    document.getElementById("task-form").addEventListener("submit", function (e) {
      e.preventDefault();
      const val = document.getElementById("task-input").value.trim();
      const status = document.querySelector("[data-testid='task-status']");
      const list = document.querySelector("[data-testid='task-list']");
      if (val) {
        const li = document.createElement("li");
        li.textContent = val;
        list.appendChild(li);
        status.textContent = "Created: " + val;
      } else {
        status.textContent = "Quick action triggered";
      }
    });
  </script>
</body>
</html>
"""

SETTINGS_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Settings — ENVIOR Fixture</title>
</head>
<body>
  <main>
    <h1>Settings</h1>
    <button type="button" data-testid="toggle-alerts-btn">Enable Alerts</button>
    <p data-testid="alerts-state">Alerts disabled</p>
  </main>
  <script>
    document.querySelector("[data-testid='toggle-alerts-btn']").addEventListener("click", function () {
      document.querySelector("[data-testid='alerts-state']").textContent = "Alerts enabled";
    });
  </script>
</body>
</html>
"""

INACCESSIBLE_OVERFLOW_HTML = """<!doctype html>
<html>
<head><title></title></head>
<body>
  <div style="width: 1200px; height: 40px;">Wide element causing mobile overflow</div>
  <img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7" />
  <input type="text" data-testid="unlabeled-input" tabindex="5" />
  <button data-testid="nameless-btn"></button>
  <div data-testid="marker">Loaded</div>
</body>
</html>
"""

CONSOLE_ERROR_HTML = """<!doctype html>
<html lang="en">
<head><title>Error Page</title></head>
<body>
  <main>
    <h1>Broken View</h1>
    <div data-testid="status-box">Broken</div>
  </main>
  <script>
    console.error("Simulated runtime UI error");
  </script>
</body>
</html>
"""


class _FixtureHandler(BaseHTTPRequestHandler):
    routes: dict[str, str] = {}

    def do_GET(self) -> None:  # noqa: N802
        body = self.routes.get(self.path, GOOD_APP_HTML)
        encoded = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


@pytest.fixture()
def fixture_server():
    """Start a local multi-route HTTP server for real Playwright browser tests."""
    routes = {
        "/": GOOD_APP_HTML,
        "/settings": SETTINGS_HTML,
        "/bad-a11y": INACCESSIBLE_OVERFLOW_HTML,
        "/console-error": CONSOLE_ERROR_HTML,
    }

    handler_cls = type(
        "DynamicFixtureHandler",
        (_FixtureHandler,),
        {"routes": routes},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", routes
    finally:
        server.shutdown()
        server.server_close()


def _make_valid_plan(
    base_url: str, *, build_id: str = "build-p4-02-001"
) -> BrowserVerificationPlan:
    return BrowserVerificationPlan(
        project_slug="envior-fixture-app",
        build_id=build_id,
        commit_sha="deadbeef1234",
        base_url=base_url,
        requirement_ids=["REQ-UI-001", "REQ-UI-002", "REQ-A11Y-001"],
        major_views=[
            MajorViewSpec(
                view_id="home",
                name="Task Workspace",
                path="/",
                interaction_selector=StableSelector(
                    strategy=SelectorStrategy.TEST_ID, value="add-task-btn"
                ),
                expected_result_selector=StableSelector(
                    strategy=SelectorStrategy.TEST_ID, value="task-status"
                ),
                expected_result_text="Quick action triggered",
                requirement_ids=["REQ-UI-001"],
            ),
            MajorViewSpec(
                view_id="settings",
                name="Settings View",
                path="/settings",
                nav_selector=StableSelector(
                    strategy=SelectorStrategy.TEST_ID, value="nav-settings"
                ),
                interaction_selector=StableSelector(
                    strategy=SelectorStrategy.TEST_ID, value="toggle-alerts-btn"
                ),
                expected_result_selector=StableSelector(
                    strategy=SelectorStrategy.TEST_ID, value="alerts-state"
                ),
                expected_result_text="Alerts enabled",
                requirement_ids=["REQ-UI-002"],
            ),
        ],
        journeys=[
            UserJourneySpec(
                journey_id="create-task-journey",
                name="Create a task and verify state update",
                view_id="home",
                critical=True,
                requirement_ids=["REQ-UI-001"],
                steps=[
                    JourneyStep(action=JourneyStepAction.NAVIGATE, value="/"),
                    JourneyStep(
                        action=JourneyStepAction.FILL,
                        selector=StableSelector(
                            strategy=SelectorStrategy.TEST_ID, value="task-input"
                        ),
                        value="Ship P4-02 verifier",
                    ),
                    JourneyStep(
                        action=JourneyStepAction.CLICK,
                        selector=StableSelector(
                            strategy=SelectorStrategy.TEST_ID, value="add-task-btn"
                        ),
                    ),
                    JourneyStep(
                        action=JourneyStepAction.ASSERT_STATE_CHANGE,
                        selector=StableSelector(
                            strategy=SelectorStrategy.TEST_ID, value="task-status"
                        ),
                        value="Created: Ship P4-02 verifier",
                    ),
                ],
            )
        ],
        keyboard_flows=[
            KeyboardFlowSpec(
                flow_id="kb-submit-task",
                name="Keyboard-only navigation to Add Task button",
                start_path="/",
                expected_focus_test_ids=["nav-home", "nav-settings", "task-input", "add-task-btn"],
                activation_key="Enter",
                expected_outcome_selector=StableSelector(
                    strategy=SelectorStrategy.TEST_ID, value="task-status"
                ),
                expected_outcome_text="Quick action triggered",
                requirement_ids=["REQ-A11Y-001"],
            )
        ],
        viewports=[
            ViewportSpec(
                name="mobile",
                width=375,
                height=812,
                required_visible_selectors=[
                    StableSelector(strategy=SelectorStrategy.TEST_ID, value="add-task-btn")
                ],
            ),
            ViewportSpec(
                name="tablet",
                width=768,
                height=1024,
                required_visible_selectors=[
                    StableSelector(strategy=SelectorStrategy.TEST_ID, value="add-task-btn")
                ],
            ),
            ViewportSpec(
                name="desktop",
                width=1440,
                height=900,
                required_visible_selectors=[
                    StableSelector(strategy=SelectorStrategy.TEST_ID, value="add-task-btn")
                ],
            ),
        ],
        support_policy=BrowserSupportPolicy(required_browsers=[BrowserEngine.CHROMIUM]),
    )


def test_plan_validation_rejects_http_200_only_journey() -> None:
    """Acceptance criterion: no test may pass solely because a route returns HTTP 200."""
    plan = BrowserVerificationPlan(
        project_slug="demo",
        build_id="build-200-only",
        base_url="http://127.0.0.1:9999",
        requirement_ids=["REQ-1"],
        journeys=[
            UserJourneySpec(
                journey_id="only-nav",
                name="Only navigates without assertions",
                view_id="home",
                requirement_ids=["REQ-1"],
                steps=[JourneyStep(action=JourneyStepAction.NAVIGATE, value="/")],
            )
        ],
    )
    result = validate_verification_plan(plan)
    assert not result.valid
    assert any(issue.code == "http_200_only_journey" for issue in result.issues)


def test_plan_validation_rejects_brittle_css_selectors() -> None:
    """Stable selectors and test IDs are enforced when enforce_stable_selectors=True."""
    plan = BrowserVerificationPlan(
        project_slug="demo",
        build_id="build-brittle",
        base_url="http://127.0.0.1:9999",
        requirement_ids=["REQ-1"],
        enforce_stable_selectors=True,
        journeys=[
            UserJourneySpec(
                journey_id="brittle-journey",
                name="Uses brittle nth-child selector",
                view_id="home",
                requirement_ids=["REQ-1"],
                steps=[
                    JourneyStep(action=JourneyStepAction.NAVIGATE, value="/"),
                    JourneyStep(
                        action=JourneyStepAction.ASSERT_VISIBLE,
                        selector=StableSelector(
                            strategy=SelectorStrategy.CSS,
                            value="div > ul > li:nth-child(2)",
                        ),
                    ),
                ],
            )
        ],
    )
    result = validate_verification_plan(plan)
    assert not result.valid
    assert any(issue.code == "brittle_selector" for issue in result.issues)


def test_real_playwright_full_verification_passes(fixture_server, tmp_path: Path) -> None:
    """End-to-end real Chromium run covering journeys, views, keyboard, viewports, and a11y."""
    base_url, _ = fixture_server
    plan = _make_valid_plan(base_url)
    verifier = BrowserUIVerifier(artifact_dir=tmp_path)

    report = verifier.run(plan)

    assert report.overall_status == VerificationStatus.PASSED
    assert report.build_id == "build-p4-02-001"
    assert set(report.requirement_ids) == {"REQ-UI-001", "REQ-UI-002", "REQ-A11Y-001"}
    assert len(report.browser_results) == 1
    cr = report.browser_results[0]
    assert cr.browser == BrowserEngine.CHROMIUM
    assert cr.browser_version
    assert cr.status == VerificationStatus.PASSED

    # Journey executed real interaction + substantive assertion
    assert cr.journey_results[0].status == VerificationStatus.PASSED
    assert cr.journey_results[0].interactions_executed == 2
    assert cr.journey_results[0].substantive_assertions_passed == 1

    # Major views verified for both navigation and interaction
    assert len(report.view_coverage) == 2
    assert all(v.navigation_verified and v.interaction_verified for v in report.view_coverage)

    # Keyboard-only flow verified without mouse
    assert len(cr.keyboard_results) == 1
    assert cr.keyboard_results[0].status == VerificationStatus.PASSED
    assert cr.keyboard_results[0].activation_verified is True
    assert not cr.keyboard_results[0].keyboard_trap_detected

    # Responsive viewport matrix passed across mobile, tablet, desktop
    assert len(cr.viewport_results) == 3
    assert all(vp.status == VerificationStatus.PASSED for vp in cr.viewport_results)

    # Automated a11y passed, while manual review checklist stays distinct & pending
    assert report.automated_a11y.status == VerificationStatus.PASSED
    assert len(report.automated_a11y.violations) == 0
    assert report.manual_a11y_checklist.pending_count == len(report.manual_a11y_checklist.items)
    assert report.manual_a11y_checklist.pending_count >= 4
    assert not report.manual_a11y_checklist.all_reviewed

    # Gate evidence export integrates cleanly with IndependentProductVerifier
    gates = to_independent_gate_evidence(report)
    assert gates["accessibility_and_responsive_ui"].passed is True
    assert gates["ui_controls_navigation_and_forms"].passed is True
    assert gates["browser_console_and_network_clean"].passed is True


def test_failure_captures_screenshot_and_trace_linked_to_build_and_requirements(
    fixture_server, tmp_path: Path
) -> None:
    """On failure, screenshot & Playwright trace are captured, hashed, and linked to build & reqs."""
    base_url, _ = fixture_server
    plan = BrowserVerificationPlan(
        project_slug="envior-fixture-app",
        build_id="build-fail-artifacts",
        base_url=base_url,
        requirement_ids=["REQ-FAIL-99"],
        journeys=[
            UserJourneySpec(
                journey_id="failing-console-journey",
                name="Detects console error and captures artifacts",
                view_id="error-view",
                requirement_ids=["REQ-FAIL-99"],
                steps=[
                    JourneyStep(action=JourneyStepAction.NAVIGATE, value="/console-error"),
                    JourneyStep(
                        action=JourneyStepAction.ASSERT_TEXT,
                        selector=StableSelector(
                            strategy=SelectorStrategy.TEST_ID, value="status-box"
                        ),
                        value="Broken",
                    ),
                ],
            )
        ],
        viewports=[ViewportSpec(name="desktop", width=1440, height=900)],
        support_policy=BrowserSupportPolicy(
            required_browsers=[BrowserEngine.CHROMIUM],
            fail_on_console_error=True,
            capture_screenshot_on_failure=True,
            capture_trace_on_failure=True,
        ),
    )

    report = BrowserUIVerifier(artifact_dir=tmp_path).run(plan)

    assert report.overall_status == VerificationStatus.FAILED
    jr = report.browser_results[0].journey_results[0]
    assert jr.status == VerificationStatus.FAILED
    assert any("Simulated runtime UI error" in e for e in jr.console_errors)

    kinds = {a.kind for a in report.artifacts}
    assert "screenshot" in kinds
    assert "trace" in kinds
    for art in report.artifacts:
        assert art.build_id == "build-fail-artifacts"
        assert art.requirement_ids == ["REQ-FAIL-99"]
        assert len(art.sha256) == 64
        assert Path(art.path).exists()
        assert art.size_bytes > 0


def test_automated_a11y_and_responsive_overflow_catch_real_defects(
    fixture_server, tmp_path: Path
) -> None:
    """Seeded accessibility and mobile overflow defects fail their respective checks."""
    base_url, routes = fixture_server
    routes["/"] = INACCESSIBLE_OVERFLOW_HTML

    plan = BrowserVerificationPlan(
        project_slug="broken-ui-app",
        build_id="build-a11y-overflow",
        base_url=base_url,
        requirement_ids=["REQ-A11Y-002"],
        journeys=[
            UserJourneySpec(
                journey_id="check-marker",
                name="Load inaccessible page",
                view_id="home",
                requirement_ids=["REQ-A11Y-002"],
                steps=[
                    JourneyStep(action=JourneyStepAction.NAVIGATE, value="/"),
                    JourneyStep(
                        action=JourneyStepAction.ASSERT_TEXT,
                        selector=StableSelector(strategy=SelectorStrategy.TEST_ID, value="marker"),
                        value="Loaded",
                    ),
                ],
            )
        ],
        viewports=[ViewportSpec(name="mobile", width=375, height=812)],
    )

    report = BrowserUIVerifier(artifact_dir=tmp_path).run(plan)

    assert report.overall_status == VerificationStatus.FAILED
    assert report.automated_a11y.status == VerificationStatus.FAILED
    violated_rules = {v.rule_id for v in report.automated_a11y.violations}
    assert {
        "html-has-lang",
        "document-title",
        "landmark-main",
        "image-alt",
        "form-label",
        "interactive-accessible-name",
        "no-positive-tabindex",
    }.issubset(violated_rules)

    vp = report.browser_results[0].viewport_results[0]
    assert vp.status == VerificationStatus.FAILED
    assert vp.horizontal_overflow_px > 500


def test_control_plane_browser_verification_routes(fixture_server, tmp_path: Path) -> None:
    """Control-plane API validates plans, runs Playwright verification, and records manual a11y sign-off."""
    base_url, _ = fixture_server
    reset_browser_verification_registry(artifact_dir=tmp_path)

    test_app = FastAPI()
    test_app.include_router(browser_verification_router)
    client = TestClient(test_app)

    # 1. L3 capabilities endpoint
    caps_res = client.get("/api/v1/testing/browser-ui/capabilities/l3")
    assert caps_res.status_code == 200
    assert set(caps_res.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

    # 2. Reject HTTP-200-only plan via API
    bad_plan = {
        "project_slug": "demo",
        "build_id": "b-bad",
        "base_url": base_url,
        "requirement_ids": ["REQ-1"],
        "journeys": [
            {
                "journey_id": "j1",
                "name": "Nav only",
                "view_id": "home",
                "requirement_ids": ["REQ-1"],
                "steps": [{"action": "navigate", "value": "/"}],
            }
        ],
    }
    val_res = client.post("/api/v1/testing/browser-ui/validate-plan", json=bad_plan)
    assert val_res.status_code == 200
    assert val_res.json()["valid"] is False

    run_bad = client.post("/api/v1/testing/browser-ui/run", json=bad_plan)
    assert run_bad.status_code == 422

    # 3. Execute real verification plan via API
    plan_payload = _make_valid_plan(base_url, build_id="build-api-001").model_dump(mode="json")
    run_res = client.post("/api/v1/testing/browser-ui/run", json=plan_payload)
    assert run_res.status_code == 201
    report_data = run_res.json()
    report_id = report_data["report_id"]
    assert report_data["overall_status"] == "passed"
    assert report_data["automated_a11y"]["status"] == "passed"

    # 4. List & retrieve report + gate evidence
    list_res = client.get("/api/v1/testing/browser-ui/reports")
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1

    get_res = client.get(f"/api/v1/testing/browser-ui/reports/{report_id}")
    assert get_res.status_code == 200
    assert get_res.json()["build_id"] == "build-api-001"

    gate_res = client.get(f"/api/v1/testing/browser-ui/reports/{report_id}/gate-evidence")
    assert gate_res.status_code == 200
    assert gate_res.json()["accessibility_and_responsive_ui"]["passed"] is True

    # 5. Record human manual accessibility review separately from automation
    manual_res = client.post(
        f"/api/v1/testing/browser-ui/reports/{report_id}/manual-a11y",
        json={
            "item_id": "manual-a11y-screen-reader",
            "status": ManualReviewStatus.PASSED.value,
            "reviewer": "qa-lead@envior.dev",
            "notes": "Verified with NVDA 2026.1 on Chromium.",
        },
    )
    assert manual_res.status_code == 200
    updated = manual_res.json()
    reviewed_item = next(
        i
        for i in updated["manual_a11y_checklist"]["items"]
        if i["item_id"] == "manual-a11y-screen-reader"
    )
    assert reviewed_item["status"] == "passed"
    assert reviewed_item["reviewer"] == "qa-lead@envior.dev"
    assert (
        updated["metadata"]["manual_a11y_pending_count"]
        == len(updated["manual_a11y_checklist"]["items"]) - 1
    )
