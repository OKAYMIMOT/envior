"""Unit tests for PR 7.6 — Rejection and escalation workflow."""

from __future__ import annotations

import pytest

from packages.failure_lab.rejection_escalation import (
    CheckResult,
    RejectionEscalationWorkflow,
    WorkflowOutcome,
)


def test_reject_persists_rejection_reasons() -> None:
    workflow = RejectionEscalationWorkflow()
    checks = [
        CheckResult(
            check_id="chk-1",
            name="unit_tests",
            passed=False,
            blocking=True,
            reason="2 unit tests failed",
        )
    ]

    decision = workflow.evaluate(
        target_id="artifact-123",
        proposed_outcome=WorkflowOutcome.REJECT,
        rationale="Critical test failures block release.",
        checks=checks,
        rejection_reasons=["Missing regression coverage"],
    )

    assert decision.outcome == WorkflowOutcome.REJECT
    assert "Missing regression coverage" in decision.rejection_reasons
    assert "2 unit tests failed" in decision.rejection_reasons
    assert workflow.get_rejection_reasons("artifact-123") == [
        "Missing regression coverage",
        "2 unit tests failed",
    ]
    assert len(workflow.get_history("artifact-123")) == 1


def test_failed_checks_cannot_be_bypassed_silently() -> None:
    workflow = RejectionEscalationWorkflow()
    checks = [
        CheckResult(
            check_id="chk-sec",
            name="security_scan",
            passed=False,
            blocking=True,
            reason="High-severity vulnerability detected",
        )
    ]

    with pytest.raises(ValueError, match="failed checks cannot be bypassed silently"):
        workflow.evaluate(
            target_id="artifact-999",
            proposed_outcome=WorkflowOutcome.ACCEPTED,
            rationale="Attempting to accept anyway.",
            checks=checks,
        )


def test_conditional_acceptance_blocks_on_blocking_failures_and_requires_conditions() -> None:
    workflow = RejectionEscalationWorkflow()
    blocking_check = [
        CheckResult(
            check_id="chk-block",
            name="lint",
            passed=False,
            blocking=True,
            reason="Syntax error",
        )
    ]
    with pytest.raises(ValueError, match="blocking failed checks"):
        workflow.evaluate(
            target_id="artifact-2",
            proposed_outcome=WorkflowOutcome.CONDITIONAL_ACCEPTANCE,
            rationale="Conditionally accept",
            checks=blocking_check,
            conditions=["Fix lint within 24h"],
        )

    non_blocking_check = [
        CheckResult(
            check_id="chk-warn",
            name="docs_coverage",
            passed=False,
            blocking=False,
            reason="Docstring coverage below 80%",
        )
    ]
    with pytest.raises(ValueError, match="at least one explicit condition"):
        workflow.evaluate(
            target_id="artifact-2",
            proposed_outcome=WorkflowOutcome.CONDITIONAL_ACCEPTANCE,
            rationale="Conditionally accept",
            checks=non_blocking_check,
        )

    decision = workflow.evaluate(
        target_id="artifact-2",
        proposed_outcome=WorkflowOutcome.CONDITIONAL_ACCEPTANCE,
        rationale="Non-blocking docs gap acceptable with follow-up.",
        checks=non_blocking_check,
        conditions=["Add docstrings in follow-up PR"],
    )
    assert decision.outcome == WorkflowOutcome.CONDITIONAL_ACCEPTANCE
    assert decision.conditions == ["Add docstrings in follow-up PR"]


def test_revise_and_human_escalation_outcomes() -> None:
    workflow = RejectionEscalationWorkflow()

    revise_decision = workflow.evaluate(
        target_id="artifact-3",
        proposed_outcome=WorkflowOutcome.REVISE,
        rationale="Needs clearer error handling.",
        conditions=["Handle timeout exceptions explicitly"],
    )
    assert revise_decision.outcome == WorkflowOutcome.REVISE

    esc_decision = workflow.evaluate(
        target_id="artifact-3",
        proposed_outcome=WorkflowOutcome.HUMAN_ESCALATION,
        rationale="Ambiguous security boundary requires human sign-off.",
        escalation_target="security-lead",
    )
    assert esc_decision.outcome == WorkflowOutcome.HUMAN_ESCALATION
    assert esc_decision.escalation_target == "security-lead"
    assert len(workflow.get_history("artifact-3")) == 2


def test_accepted_succeeds_when_all_checks_pass() -> None:
    workflow = RejectionEscalationWorkflow()
    checks = [
        CheckResult(check_id="chk-1", name="pytest", passed=True, blocking=True),
    ]
    decision = workflow.evaluate(
        target_id="artifact-4",
        proposed_outcome=WorkflowOutcome.ACCEPTED,
        rationale="All checks passed.",
        checks=checks,
    )
    assert decision.outcome == WorkflowOutcome.ACCEPTED
    assert decision.failed_checks == []
