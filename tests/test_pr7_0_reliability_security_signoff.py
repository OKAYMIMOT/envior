"""Tests for PR 7.0 — Reliability, Security & Operational Sign-Off."""

from packages.failure_lab.signoff import (
    EvidenceStatus,
    FailureInjectionResult,
    OperationalSignOffReport,
    SecurityCheckResult,
    TestInventorySummary,
    authorize_project_action,
    enforce_job_limits,
    redact_secrets,
)


def _passing_report() -> OperationalSignOffReport:
    return OperationalSignOffReport(
        commit_sha="abc1234",
        environment="local-ci",
        test_inventory=TestInventorySummary(total=100, passed=100, failed=0, skipped=0),
        failure_injections=[
            FailureInjectionResult(
                domain="ui_api",
                scenario="timeout_and_stale_state",
                safe_outcome=True,
                false_success_detected=False,
                recovered=True,
                evidence=EvidenceStatus.VERIFIED,
            ),
            FailureInjectionResult(
                domain="discovery",
                scenario="duplicate_request_and_version_mismatch",
                safe_outcome=True,
                false_success_detected=False,
                recovered=True,
                evidence=EvidenceStatus.VERIFIED,
            ),
            FailureInjectionResult(
                domain="job_orchestration",
                scenario="worker_termination_and_lost_heartbeat",
                safe_outcome=True,
                false_success_detected=False,
                recovered=True,
                evidence=EvidenceStatus.VERIFIED,
            ),
            FailureInjectionResult(
                domain="builder",
                scenario="missing_dependency_and_iteration_limit",
                safe_outcome=True,
                false_success_detected=False,
                recovered=True,
                evidence=EvidenceStatus.VERIFIED,
            ),
        ],
        security_checks=[
            SecurityCheckResult(check_name="command_authorization", passed=True),
            SecurityCheckResult(check_name="approval_bypass_prevention", passed=True),
            SecurityCheckResult(check_name="cross_project_isolation", passed=True),
            SecurityCheckResult(check_name="secret_leakage_redaction", passed=True),
        ],
        performance_observations=["Concurrent job queue drained within SLA"],
        resource_cost_notes=["Budget caps enforced per job"],
        recovery_results=["All injected failures recovered cleanly"],
        known_limitations=["Local SQLite used in unit test environment"],
        human_approved=True,
        approved_by="engineering-lead",
    )


def test_operational_signoff_acceptance_passes():
    report = _passing_report()
    ok, reasons = report.evaluate_acceptance()
    assert ok is True
    assert reasons == []
    assert report.test_inventory.pass_rate == 100.0


def test_operational_signoff_rejects_false_success_and_missing_human_approval():
    report = _passing_report()
    report.failure_injections[0].false_success_detected = True
    report.human_approved = False
    ok, reasons = report.evaluate_acceptance()
    assert ok is False
    assert any("False-success" in r for r in reasons)
    assert any("Human sign-off" in r for r in reasons)


def test_operational_signoff_rejects_failing_tests_and_security():
    report = _passing_report()
    report.test_inventory = TestInventorySummary(total=10, passed=9, failed=1, skipped=0)
    report.security_checks[0].passed = False
    ok, reasons = report.evaluate_acceptance()
    assert ok is False
    assert any("failing tests" in r for r in reasons)
    assert any("security boundary" in r for r in reasons)


def test_enforce_job_limits_prevents_budget_and_iteration_overrun():
    ok, reason = enforce_job_limits(
        iterations_used=3, max_iterations=5, budget_used=1.5, max_budget=5.0
    )
    assert ok is True
    assert reason == "within_limits"

    ok, reason = enforce_job_limits(
        iterations_used=6, max_iterations=5, budget_used=1.5, max_budget=5.0
    )
    assert ok is False
    assert reason == "iteration_limit_exceeded"

    ok, reason = enforce_job_limits(
        iterations_used=3, max_iterations=5, budget_used=5.5, max_budget=5.0
    )
    assert ok is False
    assert reason == "budget_exhausted"


def test_authorize_project_action_enforces_isolation_and_approvals():
    allowed = {"pytest", "ruff"}

    ok, reason = authorize_project_action(
        actor_project_id="proj-a",
        target_project_id="proj-b",
        command="pytest",
        allowed_commands=allowed,
        approval_granted=True,
    )
    assert ok is False
    assert reason == "cross_project_access_denied"

    ok, reason = authorize_project_action(
        actor_project_id="proj-a",
        target_project_id="proj-a",
        command="rm -rf /",
        allowed_commands=allowed,
        approval_granted=True,
    )
    assert ok is False
    assert reason == "command_not_authorized"

    ok, reason = authorize_project_action(
        actor_project_id="proj-a",
        target_project_id="proj-a",
        command="pytest",
        allowed_commands=allowed,
        approval_granted=False,
        requires_approval=True,
    )
    assert ok is False
    assert reason == "approval_required"

    ok, reason = authorize_project_action(
        actor_project_id="proj-a",
        target_project_id="proj-a",
        command="pytest",
        allowed_commands=allowed,
        approval_granted=True,
    )
    assert ok is True
    assert reason == "authorized"


def test_redact_secrets_masks_credentials():
    raw = "api_key=super_secret_value_12345 and sk-abcdefghijklmnop1234"
    redacted = redact_secrets(raw)
    assert "super_secret_value_12345" not in redacted
    assert "sk-abcdefghijklmnop1234" not in redacted
    assert "[REDACTED]" in redacted
