"""Unit tests for MechanismExperimentGenerator (PR 5.5)."""

import pytest
from pydantic import ValidationError

from packages.pattern.experiment import (
    ExperimentSuite,
    ExperimentVariable,
    MechanismExperiment,
    MechanismExperimentGenerator,
    OutcomeMeasure,
    SampleDataRequirement,
    StopCondition,
)
from packages.pattern.transfer import (
    BoundaryCondition,
    DisconfirmingTest,
    FailureMode,
    TransferCondition,
    TransferHypothesis,
    TransferabilityEvaluation,
)


def test_generate_for_assumption_specifies_all_required_fields() -> None:
    generator = MechanismExperimentGenerator()
    exp = generator.generate_for_assumption(
        assumption="Users respond to peer-benchmarking notifications",
        mechanism_name="social-proof-nudge",
        source_domain="fitness_app",
        target_domain="enterprise_saas",
        index=1,
    )

    assert isinstance(exp, MechanismExperiment)
    assert exp.experiment_id == "exp-001"
    assert exp.target_assumption == "Users respond to peer-benchmarking notifications"
    assert exp.baseline
    assert len(exp.variables) >= 1
    assert any(v.role == "independent" for v in exp.variables)
    assert any(v.role == "dependent" for v in exp.variables)
    assert len(exp.outcome_measures) >= 1
    assert exp.outcome_measures[0].falsification_criterion
    assert len(exp.sample_data_needs) >= 1
    assert exp.sample_data_needs[0].minimum_sample_size >= 1
    assert len(exp.stop_conditions) >= 1
    assert exp.stop_conditions[0].condition
    assert exp.stop_conditions[0].threshold


def test_generate_from_evaluation_and_hypothesis() -> None:
    hypothesis = TransferHypothesis.model_construct(
        hypothesis_id="hyp-001",
        source_mechanism_id="circuit-breaker",
        target_mechanism_id="supply-chain-breaker",
        source_domain="distributed_systems",
        target_domain="supply_chain",
        disconfirming_tests=[
            DisconfirmingTest(
                test_id="dt-1",
                hypothesis_claim="Signal lag is low",
                test_procedure="Measure telemetry lag",
                falsification_criterion="Signal lag exceeds 24 hours",
            ),
            DisconfirmingTest(
                test_id="dt-2",
                hypothesis_claim="Failure signals are fast",
                test_procedure="Audit failure detection",
                falsification_criterion="Failure signals are observable within 100ms",
            ),
        ],
    )
    evaluation = TransferabilityEvaluation.model_construct(
        evaluation_id="eval-001",
        source_mechanism_id="circuit-breaker",
        target_mechanism_id="supply-chain-breaker",
        source_domain="distributed_systems",
        target_domain="supply_chain",
        enabling_conditions=[],
        assumptions=[
            "Failure signals are observable within 100ms",
            "Fallback capacity exists for rerouting",
        ],
        disanalogies=["Physical inventory cannot be shed instantaneously"],
        risks=["Premature tripping causes artificial stockouts"],
        uncertainty_level="high",
        uncertainty_rationale="Lead time variance is high",
        hypothesis=hypothesis,
    )

    generator = MechanismExperimentGenerator()
    suite = generator.generate_from_evaluation(evaluation)

    assert isinstance(suite, ExperimentSuite)
    assert suite.mechanism_name == "circuit-breaker"
    assert suite.source_domain == "distributed_systems"
    assert suite.target_domain == "supply_chain"
    # 2 assumptions + 1 unique disconfirming test signal
    assert suite.total_assumptions_tested == 3
    assert len(suite.experiments) == 3
    assert [e.experiment_id for e in suite.experiments] == ["exp-001", "exp-002", "exp-003"]


def test_experiment_validation_rejects_empty_required_lists() -> None:
    with pytest.raises(ValidationError):
        MechanismExperiment(
            experiment_id="exp-invalid",
            title="Invalid",
            target_assumption="Some assumption",
            falsification_hypothesis="Some hypothesis",
            variables=[],
            baseline="baseline",
            outcome_measures=[
                OutcomeMeasure(name="m", metric="m", falsification_criterion="c")
            ],
            sample_data_needs=[
                SampleDataRequirement(
                    data_source="ds", minimum_sample_size=10, collection_window="7d"
                )
            ],
            stop_conditions=[StopCondition(condition="c", threshold="t")],
        )

    with pytest.raises(ValidationError):
        SampleDataRequirement(
            data_source="ds",
            minimum_sample_size=0,
            collection_window="7d",
        )
