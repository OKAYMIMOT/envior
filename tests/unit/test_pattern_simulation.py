"""Unit tests for PATTERN deterministic transfer simulation (PR 5.5)."""

from __future__ import annotations

from packages.pattern.simulation import (
    DeterministicTransferSimulator,
    TransferClassification,
)
from packages.pattern.transfer import (
    BoundaryCondition,
    DisconfirmingTest,
    FailureMode,
    TransferCondition,
    TransferHypothesis,
)


def _sample_hypothesis() -> TransferHypothesis:
    return TransferHypothesis(
        hypothesis_id="hyp-001",
        source_mechanism_id="mech-src",
        source_domain="epidemiology",
        target_mechanism_id="mech-tgt",
        target_domain="supply_chain",
        structural_score=0.82,
        summary="Buffer inventory acts like herd immunity threshold.",
        transfer_conditions=[
            TransferCondition(
                condition_id="cond-1",
                category="threshold",
                description="Minimum buffer coverage >= 70%",
                required_in_target=True,
            ),
        ],
        boundary_conditions=[
            BoundaryCondition(
                boundary_id="bound-1",
                dimension="lead_time",
                limit_description="Lead time must remain under 14 days",
                breaks_when="Lead time >= 14 days",
            ),
        ],
        disconfirming_tests=[
            DisconfirmingTest(
                test_id="test-1",
                hypothesis_claim="Buffer prevents cascade stockouts",
                test_procedure="Simulate 20% demand shock on prototype graph",
                falsification_criterion="Cascade rate > 0.15",
            ),
        ],
        failure_modes=[
            FailureMode(
                mode_id="fail-1",
                trigger="Correlated supplier outage",
                consequence="Buffer exhausted simultaneously",
                mitigation="Multi-region sourcing",
            ),
        ],
    )


def test_demonstrated_transfer_when_conditions_and_prototype_pass() -> None:
    simulator = DeterministicTransferSimulator()
    result = simulator.simulate(
        _sample_hypothesis(),
        target_conditions={"cond-1": True},
        boundary_states={"bound-1": True},
        prototype_metrics={"test-1": ("cascade_containment", 0.91, 0.85)},
    )

    assert result.classification == TransferClassification.DEMONSTRATED_TRANSFER
    assert result.is_demonstrated is True
    assert result.passed_test_count == 1
    assert result.total_test_count == 1


def test_conceptual_analogy_when_conditions_unmet_or_no_tests() -> None:
    simulator = DeterministicTransferSimulator()
    result = simulator.simulate(
        _sample_hypothesis(),
        target_conditions={"cond-1": False},
        boundary_states={"bound-1": True},
        prototype_metrics={},
    )

    assert result.classification == TransferClassification.CONCEPTUAL_ANALOGY
    assert result.is_demonstrated is False
    assert result.total_test_count == 0


def test_refuted_transfer_when_prototype_falsified_or_boundary_violated() -> None:
    simulator = DeterministicTransferSimulator()

    falsified = simulator.simulate(
        _sample_hypothesis(),
        target_conditions={"cond-1": True},
        boundary_states={"bound-1": True},
        prototype_metrics={"test-1": ("cascade_containment", 0.40, 0.85)},
    )
    assert falsified.classification == TransferClassification.REFUTED_TRANSFER
    assert falsified.is_demonstrated is False
    assert falsified.prototype_outcomes[0].falsified is True

    boundary_broken = simulator.simulate(
        _sample_hypothesis(),
        target_conditions={"cond-1": True},
        boundary_states={"bound-1": False},
        prototype_metrics={"test-1": ("cascade_containment", 0.91, 0.85)},
    )
    assert boundary_broken.classification == TransferClassification.REFUTED_TRANSFER
    assert boundary_broken.is_demonstrated is False
