"""Unit tests for PR 17.5 — Autonomous investigation loop."""

from __future__ import annotations

from typing import Any, Dict

from packages.network_orchestration.investigation_loop import (
    STEP_ORDER,
    AutonomousInvestigationLoop,
    InvestigationConfig,
    InvestigationStep,
    StepOutcome,
    StopReason,
)


def test_runs_all_six_steps_in_order_and_completes() -> None:
    loop = AutonomousInvestigationLoop()
    result = loop.run("inv-001")

    assert result.stop_reason == StopReason.COMPLETED
    assert result.iterations_executed == 1
    assert [s.step for s in result.steps_executed] == STEP_ORDER
    assert result.stopped_at_step == InvestigationStep.CHALLENGE
    assert result.total_cost == 6.0


def test_stops_on_budget_exhaustion() -> None:
    def runner(
        step: InvestigationStep, iteration: int, context: Dict[str, Any]
    ) -> StepOutcome:
        return StepOutcome(step=step, iteration=iteration, cost=4.0, uncertainty=0.1)

    loop = AutonomousInvestigationLoop(
        config=InvestigationConfig(budget_limit=10.0),
        step_runner=runner,
    )
    result = loop.run("inv-budget")

    assert result.stop_reason == StopReason.BUDGET_EXHAUSTED
    assert result.total_cost == 12.0
    assert result.stopped_at_step == InvestigationStep.WORKFLOW
    assert len(result.steps_executed) == 3


def test_stops_on_policy_violation() -> None:
    def runner(
        step: InvestigationStep, iteration: int, context: Dict[str, Any]
    ) -> StepOutcome:
        violation = "restricted_repo_access" if step == InvestigationStep.EVIDENCE else None
        return StepOutcome(
            step=step,
            iteration=iteration,
            cost=1.0,
            policy_violation=violation,
        )

    loop = AutonomousInvestigationLoop(step_runner=runner)
    result = loop.run("inv-policy")

    assert result.stop_reason == StopReason.POLICY_VIOLATION
    assert result.policy_violation == "restricted_repo_access"
    assert result.stopped_at_step == InvestigationStep.EVIDENCE
    assert len(result.steps_executed) == 2


def test_stops_on_uncertainty_threshold() -> None:
    def runner(
        step: InvestigationStep, iteration: int, context: Dict[str, Any]
    ) -> StepOutcome:
        uncertainty = 0.9 if step == InvestigationStep.PATTERN else 0.2
        return StepOutcome(
            step=step,
            iteration=iteration,
            cost=1.0,
            uncertainty=uncertainty,
        )

    loop = AutonomousInvestigationLoop(
        config=InvestigationConfig(uncertainty_threshold=0.85),
        step_runner=runner,
    )
    result = loop.run("inv-uncertainty")

    assert result.stop_reason == StopReason.UNCERTAINTY_THRESHOLD
    assert result.final_uncertainty == 0.9
    assert result.stopped_at_step == InvestigationStep.PATTERN
    assert len(result.steps_executed) == 4


def test_stops_on_human_decision() -> None:
    def runner(
        step: InvestigationStep, iteration: int, context: Dict[str, Any]
    ) -> StepOutcome:
        decision = "stop" if step == InvestigationStep.CONSEQUENCE else "continue"
        return StepOutcome(
            step=step,
            iteration=iteration,
            cost=1.0,
            human_decision=decision,
        )

    loop = AutonomousInvestigationLoop(step_runner=runner)
    result = loop.run("inv-human")

    assert result.stop_reason == StopReason.HUMAN_DECISION
    assert result.human_decision == "stop"
    assert result.stopped_at_step == InvestigationStep.CONSEQUENCE
    assert len(result.steps_executed) == 5


def test_propagates_findings_across_steps_and_completes_max_iterations() -> None:
    def runner(
        step: InvestigationStep, iteration: int, context: Dict[str, Any]
    ) -> StepOutcome:
        seen_count = context.get("seen_count", 0) + 1
        return StepOutcome(
            step=step,
            iteration=iteration,
            cost=0.5,
            uncertainty=0.1,
            findings={"seen_count": seen_count},
        )

    loop = AutonomousInvestigationLoop(
        config=InvestigationConfig(max_iterations=2, budget_limit=100.0),
        step_runner=runner,
    )
    result = loop.run("inv-max-iter", initial_context={"seen_count": 0})

    assert result.stop_reason == StopReason.COMPLETED
    assert result.iterations_executed == 2
    assert len(result.steps_executed) == 12
    assert result.steps_executed[-1].findings["seen_count"] == 12
