"""PR 17.5 — Autonomous investigation loop.

Runs discovery, evidence, workflow, pattern, consequence, and challenge steps
in sequence and stops deterministically on completion, budget exhaustion,
policy violation, uncertainty threshold, or human decision.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, Field


class InvestigationStep(str, Enum):
    """Ordered steps executed in each autonomous investigation iteration."""

    DISCOVERY = "discovery"
    EVIDENCE = "evidence"
    WORKFLOW = "workflow"
    PATTERN = "pattern"
    CONSEQUENCE = "consequence"
    CHALLENGE = "challenge"


STEP_ORDER: List[InvestigationStep] = [
    InvestigationStep.DISCOVERY,
    InvestigationStep.EVIDENCE,
    InvestigationStep.WORKFLOW,
    InvestigationStep.PATTERN,
    InvestigationStep.CONSEQUENCE,
    InvestigationStep.CHALLENGE,
]


class StopReason(str, Enum):
    """Explicit reasons an autonomous investigation loop can terminate."""

    COMPLETED = "completed"
    BUDGET_EXHAUSTED = "budget_exhausted"
    POLICY_VIOLATION = "policy_violation"
    UNCERTAINTY_THRESHOLD = "uncertainty_threshold"
    HUMAN_DECISION = "human_decision"


HUMAN_STOP_DECISIONS = {"stop", "reject", "cancel", "halt", "pause"}


class InvestigationConfig(BaseModel):
    """Configuration and guardrails for the autonomous investigation loop."""

    max_iterations: int = Field(default=5, ge=1)
    budget_limit: float = Field(default=100.0, ge=0.0)
    uncertainty_threshold: float = Field(default=0.85, ge=0.0, le=1.0)


class StepOutcome(BaseModel):
    """Result of executing a single investigation step."""

    step: InvestigationStep
    iteration: int
    cost: float = Field(default=0.0, ge=0.0)
    uncertainty: float = Field(default=0.0, ge=0.0, le=1.0)
    policy_violation: Optional[str] = None
    human_decision: Optional[str] = None
    completed: bool = False
    findings: Dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InvestigationResult(BaseModel):
    """Final summary of an autonomous investigation loop run."""

    run_id: str
    stop_reason: StopReason
    iterations_executed: int
    total_cost: float
    final_uncertainty: float
    steps_executed: List[StepOutcome] = Field(default_factory=list)
    stopped_at_step: Optional[InvestigationStep] = None
    policy_violation: Optional[str] = None
    human_decision: Optional[str] = None


StepRunner = Callable[[InvestigationStep, int, Dict[str, Any]], StepOutcome]


def _default_step_runner(
    step: InvestigationStep,
    iteration: int,
    context: Dict[str, Any],
) -> StepOutcome:
    """Default deterministic step runner used when no custom runner is provided."""
    return StepOutcome(
        step=step,
        iteration=iteration,
        cost=1.0,
        uncertainty=0.1,
        completed=(step == InvestigationStep.CHALLENGE),
        findings={step.value: f"completed_iter_{iteration}"},
    )


class AutonomousInvestigationLoop:
    """Executes the 6-step investigation loop with explicit stop conditions."""

    def __init__(
        self,
        config: Optional[InvestigationConfig] = None,
        step_runner: Optional[StepRunner] = None,
    ) -> None:
        self.config = config or InvestigationConfig()
        self.step_runner = step_runner or _default_step_runner

    def run(
        self,
        run_id: str,
        initial_context: Optional[Dict[str, Any]] = None,
    ) -> InvestigationResult:
        """Run the investigation loop until a stop condition is reached."""
        context: Dict[str, Any] = dict(initial_context or {})
        steps_executed: List[StepOutcome] = []
        total_cost = 0.0
        final_uncertainty = 0.0
        iterations_executed = 0

        for iteration in range(1, self.config.max_iterations + 1):
            iterations_executed = iteration
            for step in STEP_ORDER:
                outcome = self.step_runner(step, iteration, context)
                steps_executed.append(outcome)
                total_cost += outcome.cost
                final_uncertainty = outcome.uncertainty
                if outcome.findings:
                    context.update(outcome.findings)

                if outcome.policy_violation:
                    return InvestigationResult(
                        run_id=run_id,
                        stop_reason=StopReason.POLICY_VIOLATION,
                        iterations_executed=iterations_executed,
                        total_cost=total_cost,
                        final_uncertainty=final_uncertainty,
                        steps_executed=steps_executed,
                        stopped_at_step=step,
                        policy_violation=outcome.policy_violation,
                    )

                if (
                    outcome.human_decision
                    and outcome.human_decision.lower() in HUMAN_STOP_DECISIONS
                ):
                    return InvestigationResult(
                        run_id=run_id,
                        stop_reason=StopReason.HUMAN_DECISION,
                        iterations_executed=iterations_executed,
                        total_cost=total_cost,
                        final_uncertainty=final_uncertainty,
                        steps_executed=steps_executed,
                        stopped_at_step=step,
                        human_decision=outcome.human_decision,
                    )

                if total_cost >= self.config.budget_limit:
                    return InvestigationResult(
                        run_id=run_id,
                        stop_reason=StopReason.BUDGET_EXHAUSTED,
                        iterations_executed=iterations_executed,
                        total_cost=total_cost,
                        final_uncertainty=final_uncertainty,
                        steps_executed=steps_executed,
                        stopped_at_step=step,
                    )

                if outcome.uncertainty >= self.config.uncertainty_threshold:
                    return InvestigationResult(
                        run_id=run_id,
                        stop_reason=StopReason.UNCERTAINTY_THRESHOLD,
                        iterations_executed=iterations_executed,
                        total_cost=total_cost,
                        final_uncertainty=final_uncertainty,
                        steps_executed=steps_executed,
                        stopped_at_step=step,
                    )

                if outcome.completed:
                    return InvestigationResult(
                        run_id=run_id,
                        stop_reason=StopReason.COMPLETED,
                        iterations_executed=iterations_executed,
                        total_cost=total_cost,
                        final_uncertainty=final_uncertainty,
                        steps_executed=steps_executed,
                        stopped_at_step=step,
                    )

        return InvestigationResult(
            run_id=run_id,
            stop_reason=StopReason.COMPLETED,
            iterations_executed=iterations_executed,
            total_cost=total_cost,
            final_uncertainty=final_uncertainty,
            steps_executed=steps_executed,
        )
