"""Deterministic transfer simulation and prototype testing for PATTERN (PR 5.5)."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from packages.pattern.transfer import TransferHypothesis


class TransferClassification(str, Enum):
    """Distinguishes conceptual analogy from demonstrated or refuted transfer."""

    CONCEPTUAL_ANALOGY = "conceptual_analogy"
    DEMONSTRATED_TRANSFER = "demonstrated_transfer"
    REFUTED_TRANSFER = "refuted_transfer"


class ConditionCheckResult(BaseModel):
    """Evaluation of a single transfer condition in the target prototype."""

    model_config = ConfigDict(extra="forbid")

    condition_id: str = Field(..., min_length=1)
    satisfied: bool
    observed_value: str = Field(..., min_length=1)


class BoundaryCheckResult(BaseModel):
    """Evaluation of a boundary condition during bounded transfer simulation."""

    model_config = ConfigDict(extra="forbid")

    boundary_id: str = Field(..., min_length=1)
    within_bounds: bool
    observed_state: str = Field(..., min_length=1)


class PrototypeTestOutcome(BaseModel):
    """Result of running a deterministic prototype test for a disconfirming test."""

    model_config = ConfigDict(extra="forbid")

    test_id: str = Field(..., min_length=1)
    passed: bool
    falsified: bool
    metric_name: str = Field(..., min_length=1)
    measured_value: float
    threshold: float
    notes: str = Field(..., min_length=1)


class TransferSimulationResult(BaseModel):
    """Aggregated outcome of bounded transfer simulation/prototype testing."""

    model_config = ConfigDict(extra="forbid")

    simulation_id: str = Field(..., min_length=1)
    hypothesis_id: str = Field(..., min_length=1)
    classification: TransferClassification
    is_demonstrated: bool
    condition_checks: list[ConditionCheckResult] = Field(default_factory=list)
    boundary_checks: list[BoundaryCheckResult] = Field(default_factory=list)
    prototype_outcomes: list[PrototypeTestOutcome] = Field(default_factory=list)
    passed_test_count: int = Field(..., ge=0)
    total_test_count: int = Field(..., ge=0)
    summary: str = Field(..., min_length=1)


class DeterministicTransferSimulator:
    """Runs deterministic prototype checks to test bounded cross-domain transfer."""

    def simulate(
        self,
        hypothesis: TransferHypothesis,
        *,
        target_conditions: dict[str, bool] | None = None,
        boundary_states: dict[str, bool] | None = None,
        prototype_metrics: dict[str, tuple[str, float, float]] | None = None,
    ) -> TransferSimulationResult:
        """Evaluate a transfer hypothesis against deterministic prototype inputs.

        Args:
            hypothesis: The PR 5.4 TransferHypothesis to test.
            target_conditions: Mapping of condition_id -> whether satisfied in target.
            boundary_states: Mapping of boundary_id -> whether within bounds.
            prototype_metrics: Mapping of test_id -> (metric_name, measured, threshold).
                A test passes when measured >= threshold; otherwise it is falsified.
        """
        cond_map = target_conditions or {}
        bound_map = boundary_states or {}
        metric_map = prototype_metrics or {}

        condition_checks = [
            ConditionCheckResult(
                condition_id=cond.condition_id,
                satisfied=bool(cond_map.get(cond.condition_id, False)),
                observed_value=(
                    "satisfied"
                    if cond_map.get(cond.condition_id, False)
                    else "unmet_in_target"
                ),
            )
            for cond in hypothesis.transfer_conditions
        ]

        boundary_checks = [
            BoundaryCheckResult(
                boundary_id=bound.boundary_id,
                within_bounds=bool(bound_map.get(bound.boundary_id, True)),
                observed_state=(
                    "within_bounds"
                    if bound_map.get(bound.boundary_id, True)
                    else "boundary_violated"
                ),
            )
            for bound in hypothesis.boundary_conditions
        ]

        prototype_outcomes: list[PrototypeTestOutcome] = []
        for test in hypothesis.disconfirming_tests:
            if test.test_id in metric_map:
                metric_name, measured, threshold = metric_map[test.test_id]
                passed = measured >= threshold
                prototype_outcomes.append(
                    PrototypeTestOutcome(
                        test_id=test.test_id,
                        passed=passed,
                        falsified=not passed,
                        metric_name=metric_name,
                        measured_value=measured,
                        threshold=threshold,
                        notes=(
                            f"Prototype metric '{metric_name}'={measured:.3f} "
                            f"{'>=' if passed else '<'} threshold {threshold:.3f}."
                        ),
                    )
                )

        required_met = all(
            c.satisfied
            for cond, c in zip(hypothesis.transfer_conditions, condition_checks, strict=True)
            if cond.required_in_target
        )
        all_within_bounds = all(b.within_bounds for b in boundary_checks)
        any_falsified = any(o.falsified for o in prototype_outcomes)
        passed_count = sum(1 for o in prototype_outcomes if o.passed)
        total_count = len(prototype_outcomes)

        if any_falsified or not all_within_bounds:
            classification = TransferClassification.REFUTED_TRANSFER
            is_demonstrated = False
            summary = (
                f"Transfer refuted for {hypothesis.hypothesis_id}: "
                f"falsified={any_falsified}, within_bounds={all_within_bounds}."
            )
        elif required_met and total_count > 0 and passed_count == total_count:
            classification = TransferClassification.DEMONSTRATED_TRANSFER
            is_demonstrated = True
            summary = (
                f"Demonstrated bounded transfer for {hypothesis.hypothesis_id}: "
                f"{passed_count}/{total_count} prototype tests passed within bounds."
            )
        else:
            classification = TransferClassification.CONCEPTUAL_ANALOGY
            is_demonstrated = False
            summary = (
                f"Conceptual analogy only for {hypothesis.hypothesis_id}: "
                f"required_conditions_met={required_met}, "
                f"prototype_tests_passed={passed_count}/{total_count}."
            )

        return TransferSimulationResult(
            simulation_id=f"sim-{hypothesis.hypothesis_id}",
            hypothesis_id=hypothesis.hypothesis_id,
            classification=classification,
            is_demonstrated=is_demonstrated,
            condition_checks=condition_checks,
            boundary_checks=boundary_checks,
            prototype_outcomes=prototype_outcomes,
            passed_test_count=passed_count,
            total_test_count=total_count,
            summary=summary,
        )
