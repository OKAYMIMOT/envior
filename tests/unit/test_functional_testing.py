"""Unit tests for PR 14.3 — Functional testing."""

from __future__ import annotations

import json

import pytest

from workers.testing.functional_testing import (
    FunctionalTestRunner,
    WorkflowStep,
)


def test_run_workflow_passes_and_links_build_revision() -> None:
    runner = FunctionalTestRunner()
    steps = [
        WorkflowStep(
            name="create_order",
            action=lambda ctx: {"order_id": "ord-123", "status": "created"},
            expected_outcomes={"status": "created"},
        ),
        WorkflowStep(
            name="pay_order",
            action=lambda ctx: {"paid_order": ctx["order_id"], "status": "paid"},
            expected_outcomes={"paid_order": "ord-123", "status": "paid"},
        ),
    ]

    report = runner.run_workflow(
        workflow_name="checkout_e2e",
        steps=steps,
        build_revision="abc1234",
    )

    assert report.passed is True
    assert report.build_revision == "abc1234"
    assert report.total_steps == 2
    assert report.passed_steps == 2
    assert report.failed_steps == 0
    assert report.duration_ms >= 0

    payload = json.loads(report.to_json())
    assert payload["workflow_name"] == "checkout_e2e"
    assert payload["build_revision"] == "abc1234"
    assert payload["passed"] is True
    assert len(payload["step_results"]) == 2


def test_run_workflow_detects_outcome_mismatch() -> None:
    runner = FunctionalTestRunner()
    steps = [
        WorkflowStep(
            name="check_health",
            action=lambda ctx: {"status": "degraded"},
            expected_outcomes={"status": "healthy"},
        )
    ]

    report = runner.run_workflow(
        workflow_name="health_check",
        steps=steps,
        build_revision="rev-999",
    )

    assert report.passed is False
    assert report.passed_steps == 0
    assert report.failed_steps == 1
    assert report.step_results[0].error is not None
    assert "Outcome mismatch" in report.step_results[0].error


def test_run_workflow_captures_step_exception() -> None:
    def failing_step(_ctx: dict) -> dict:
        raise RuntimeError("database unreachable")

    runner = FunctionalTestRunner()
    steps = [WorkflowStep(name="db_query", action=failing_step)]

    report = runner.run_workflow(
        workflow_name="db_e2e",
        steps=steps,
        build_revision="rev-err",
    )

    assert report.passed is False
    assert report.failed_steps == 1
    assert report.step_results[0].error == "RuntimeError: database unreachable"


def test_run_workflow_requires_build_revision() -> None:
    runner = FunctionalTestRunner()
    with pytest.raises(ValueError, match="build_revision"):
        runner.run_workflow(
            workflow_name="empty_rev",
            steps=[],
            build_revision="   ",
        )


def test_run_suite_executes_multiple_workflows() -> None:
    runner = FunctionalTestRunner()
    workflows = {
        "wf_a": [
            WorkflowStep(
                name="step_a",
                action=lambda ctx: {"ok": True},
                expected_outcomes={"ok": True},
            )
        ],
        "wf_b": [
            WorkflowStep(
                name="step_b",
                action=lambda ctx: {"count": ctx.get("seed", 0) + 1},
                expected_outcomes={"count": 2},
            )
        ],
    }

    reports = runner.run_suite(
        workflows=workflows,
        build_revision="build-42",
        initial_context={"seed": 1},
    )

    assert len(reports) == 2
    assert all(r.passed for r in reports)
    assert all(r.build_revision == "build-42" for r in reports)
