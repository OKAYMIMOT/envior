"""Unit & API tests for UI-05 Home / Portfolio & UI-06 Project Workspace Shell."""

from __future__ import annotations

from app.foundry_home_routes import get_foundry_command_center, reset_foundry_command_center
from app.home_portfolio_workspace_routes import reset_home_portfolio_engine
from app.workspace_shell_routes import get_workspace_shell_engine, reset_workspace_shell_engine
from fastapi.testclient import TestClient

from app.main import app as control_plane_app
from packages.common_models.foundry_home import (
    FoundryCommandCenter,
    RecoveryState,
    RequirementSummary,
    WorkItemStatus,
)
from packages.common_models.home_portfolio_workspace import (
    ActionPriority,
    ProgressCalculation,
    ProjectWorkspaceTab,
    SuggestedNextAction,
    VerificationRollupStatus,
    VerificationSummary,
)
from packages.common_models.project_contract import RequirementStatus
from packages.foundry_ui.home_portfolio_workspace import (
    L3_VERIFIED_CAPABILITIES,
    HomePortfolioWorkspaceEngine,
)

REQUIRED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def test_l3_capabilities_reused_and_exposed() -> None:
    """All 8 required L3-verified ENVIOR capabilities are registered and exposed."""
    assert REQUIRED_L3_CAPABILITIES.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap_id in REQUIRED_L3_CAPABILITIES:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"

    client = TestClient(control_plane_app)
    resp = client.get("/api/v1/ux/home-portfolio/capabilities/l3")
    assert resp.status_code == 200
    body = resp.json()
    assert REQUIRED_L3_CAPABILITIES.issubset(set(body.keys()))


def test_verification_summary_never_reports_not_run_as_pass() -> None:
    """Truthfulness invariant: NOT_RUN is never PASS; any failure yields FAIL."""
    not_run = VerificationSummary(passed=0, failed=0, not_run=3, unverified=0)
    assert not_run.overall_status == VerificationRollupStatus.NOT_RUN

    empty = VerificationSummary()
    assert empty.overall_status == VerificationRollupStatus.NOT_RUN

    partial = VerificationSummary(passed=2, failed=0, not_run=1, unverified=0)
    assert partial.overall_status == VerificationRollupStatus.PARTIAL

    failed = VerificationSummary(passed=5, failed=1, not_run=0, unverified=0)
    assert failed.overall_status == VerificationRollupStatus.FAIL

    passed = VerificationSummary(passed=4, failed=0, not_run=0, unverified=0)
    assert passed.overall_status == VerificationRollupStatus.PASS


def test_progress_calculation_unreported_when_zero_units() -> None:
    """Progress is None (unreported) when no requirements/milestones exist."""
    empty_prog = ProgressCalculation(
        completed_units=0,
        total_units=0,
        formula_explanation="No requirements recorded.",
    )
    assert empty_prog.percent is None
    assert empty_prog.source == "unreported"

    real_prog = ProgressCalculation(
        completed_units=3,
        total_units=4,
        formula_explanation="3 of 4 requirements verified.",
    )
    assert real_prog.percent == 75.0
    assert real_prog.source == "requirements_and_milestones"


def test_unsupported_action_requires_disabled_reason() -> None:
    """No fake integrations: unsupported actions must explain why they are disabled."""
    try:
        SuggestedNextAction(
            action_id="act-bad",
            project_id="proj-1",
            title="Deploy",
            rationale="Ready",
            supported=False,
            disabled_reason="",
        )
        raise AssertionError("Expected ValueError for missing disabled_reason")
    except ValueError:
        pass


def test_engine_home_portfolio_and_workspace_shell_lifecycle() -> None:
    """Engine aggregates canonical projects, blockers, approvals, and 8 workspace tabs."""
    cc = FoundryCommandCenter()
    cc.create_project(project_id="proj-alpha", name="Alpha Foundry", actor="tester")
    cc.record_work_item(
        project_id="proj-alpha",
        work_id="wk-1",
        title="Build API",
        status=WorkItemStatus.BLOCKED,
        blocker_reason="Missing schema approval",
        resolution_hint="Approve schema in Overview",
        actor="worker",
    )
    cc.record_approval(
        project_id="proj-alpha",
        approval_id="apr-1",
        title="Approve Architecture Blueprint",
        reason="Required before build execution",
        requested_by="architect",
    )
    cc.record_requirements(
        project_id="proj-alpha",
        requirements=[
            RequirementSummary(
                requirement_id="req-1",
                title="Auth boundary",
                status=RequirementStatus.VERIFIED,
            ),
            RequirementSummary(
                requirement_id="req-2",
                title="Audit trail",
                status=RequirementStatus.IN_PROGRESS,
            ),
        ],
        actor="pm",
    )
    cc.record_verified_milestone(
        project_id="proj-alpha",
        milestone_id="ms-1",
        label="Core API Verified",
        evidence_ref="pytest:100%",
        actor="verifier",
    )

    engine = HomePortfolioWorkspaceEngine()
    portfolio = engine.build_home_portfolio(command_center=cc)
    assert portfolio.total_projects == 1
    assert portfolio.has_simulated_data is False
    assert portfolio.open_blockers_count == 1
    assert portfolio.pending_approvals_count == 1
    assert len(portfolio.recent_decisions) == 1
    assert portfolio.suggested_next_actions[0].priority == ActionPriority.HIGH
    assert any("blocker" in n.title.lower() for n in portfolio.system_notices)

    shell = engine.build_project_workspace_shell(
        project_id="proj-alpha",
        experience_mode="builder",
        command_center=cc,
    )
    assert shell is not None
    assert shell.project_id == "proj-alpha"
    assert shell.active_tab == ProjectWorkspaceTab.OVERVIEW
    assert [t.tab for t in shell.tabs] == list(ProjectWorkspaceTab)
    assert shell.progress.percent == 50.0
    assert "1 of 2" in shell.progress.formula_explanation
    assert shell.verification.overall_status == VerificationRollupStatus.PARTIAL
    assert shell.is_simulated is False


def test_engine_prioritizes_unrecovered_failure_as_critical() -> None:
    """Unrecovered failures produce a CRITICAL next action targeting Verification."""
    cc = FoundryCommandCenter()
    cc.create_project(project_id="proj-fail", name="Fail Case", actor="tester")
    cc.record_failure(
        project_id="proj-fail",
        failure_id="fail-1",
        summary="Integration suite failed",
        error_detail="AssertionError on /health",
        recovery_state=RecoveryState.UNRECOVERED,
        recovery_action_hint="Inspect failure trace in Verification Center.",
        actor="ci",
    )

    engine = HomePortfolioWorkspaceEngine()
    shell = engine.build_project_workspace_shell(
        project_id="proj-fail",
        command_center=cc,
    )
    assert shell is not None
    assert shell.verification.overall_status == VerificationRollupStatus.FAIL
    assert shell.next_recommended_action is not None
    assert shell.next_recommended_action.priority == ActionPriority.CRITICAL
    assert shell.next_recommended_action.target_tab == ProjectWorkspaceTab.VERIFICATION


def test_api_home_portfolio_and_project_workspace_shell_endpoints() -> None:
    """FastAPI endpoints serve UI-05 Home / Portfolio and UI-06 Project Workspace Shell."""
    reset_foundry_command_center()
    reset_home_portfolio_engine()
    reset_workspace_shell_engine()

    cc = get_foundry_command_center()
    cc.create_project(project_id="proj-ui05", name="UI05 Demo Project", actor="tester")

    client = TestClient(control_plane_app)

    # 1. Home / Portfolio endpoint
    resp_home = client.get("/api/v1/ux/home-portfolio", params={"q": "UI05"})
    assert resp_home.status_code == 200
    home_data = resp_home.json()
    assert home_data["has_simulated_data"] is False
    assert home_data["total_projects"] == 1
    assert home_data["projects"][0]["project_id"] == "proj-ui05"
    assert home_data["projects"][0]["verification"]["overall_status"] == "NOT_RUN"

    # 2. Project Workspace Shell GET
    resp_shell = client.get(
        "/api/v1/ux/projects/proj-ui05/workspace-shell",
        params={"mode": "builder"},
    )
    assert resp_shell.status_code == 200
    shell_data = resp_shell.json()
    assert shell_data["project_id"] == "proj-ui05"
    assert shell_data["active_tab"] == "overview"
    assert len(shell_data["tabs"]) == 8
    assert shell_data["progress"]["percent"] is None

    # 3. Switch Project Workspace tab & verify UI-04 WorkspaceShell context sync
    resp_patch = client.patch(
        "/api/v1/ux/projects/proj-ui05/workspace-shell/tab",
        params={"workspace_id": "ws-test"},
        json={"active_tab": "verification", "experience_mode": "expert"},
    )
    assert resp_patch.status_code == 200
    patched = resp_patch.json()
    assert patched["active_tab"] == "verification"
    assert patched["experience_mode"] == "expert"

    shell_state = get_workspace_shell_engine().get_state("ws-test")
    assert shell_state.active_project_id == "proj-ui05"
    assert shell_state.active_section == "project-verification"

    # 4. Unknown project returns 404
    resp_404 = client.get("/api/v1/ux/projects/does-not-exist/workspace-shell")
    assert resp_404.status_code == 404

    reset_foundry_command_center()
    reset_home_portfolio_engine()
    reset_workspace_shell_engine()
