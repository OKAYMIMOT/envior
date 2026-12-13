"""Unit tests for AFTERMATH simulation-to-experiment handoff (PR 6.6)."""

import pytest

from packages.aftermath.handoff import (
    ExperimentHandoffEngine,
    ExternalTestEvidence,
    ExternalTestRequiredError,
    ExternalTestType,
    FindingStatus,
)
from packages.aftermath.scenarios import ScenarioComparison, ScenarioDelta
from packages.aftermath.sensitivity import SensitivityAnalysisReport, UncertaintyRange


def _sample_comparison() -> ScenarioComparison:
    return ScenarioComparison(
        baseline_scenario_id="baseline",
        compared_scenario_id="batch_dispatch_v2",
        deltas=[
            ScenarioDelta(
                metric="throughput",
                baseline_value=100.0,
                scenario_value=125.0,
                absolute_delta=25.0,
            ),
            ScenarioDelta(
                metric="error_rate",
                baseline_value=0.05,
                scenario_value=0.03,
                absolute_delta=-0.02,
            ),
        ],
    )


def test_create_proposal_from_comparison_and_sensitivity():
    engine = ExperimentHandoffEngine()
    comparison = _sample_comparison()
    sensitivity = SensitivityAnalysisReport(
        analysis_id="sens-6.6-001",
        baseline_model_id="baseline",
        uncertainty_ranges={
            "throughput": UncertaintyRange(
                metric="throughput",
                baseline_value=100.0,
                min_value=115.0,
                max_value=135.0,
                mean_value=125.0,
                p10=118.0,
                p50=125.0,
                p90=132.0,
                spread=20.0,
            ),
        },
        parameter_sensitivities=[],
        structural_sensitivities=[],
        alternative_comparisons=[],
        dominant_assumptions=["queue_arrival_rate_stationary"],
    )

    proposal = engine.create_proposal(
        proposal_id="exp-6.6-001",
        comparison=comparison,
        required_test_type=ExternalTestType.CONTROLLED_AB_TEST,
        sensitivity_report=sensitivity,
        extra_assumptions=["no_seasonal_spike"],
    )

    assert proposal.proposal_id == "exp-6.6-001"
    assert proposal.is_real_world_finding is False
    assert proposal.status == FindingStatus.EXPERIMENT_PROPOSED
    assert len(proposal.target_metrics) == 2
    assert proposal.target_metrics[0].name == "throughput"
    assert proposal.target_metrics[0].direction == "increase"
    assert proposal.target_metrics[0].uncertainty_range is not None
    assert proposal.target_metrics[1].direction == "decrease"
    assert "queue_arrival_rate_stationary" in proposal.assumptions_to_validate
    assert "no_seasonal_spike" in proposal.assumptions_to_validate


def test_cannot_promote_without_appropriate_external_test():
    engine = ExperimentHandoffEngine()
    proposal = engine.create_proposal(
        proposal_id="exp-6.6-002",
        comparison=_sample_comparison(),
        required_test_type=ExternalTestType.CONTROLLED_AB_TEST,
    )

    with pytest.raises(ExternalTestRequiredError):
        engine.promote_to_finding(proposal, None)

    wrong_type = ExternalTestEvidence(
        test_id="t-1",
        test_type=ExternalTestType.SHADOW_DEPLOYMENT,
        passed=True,
        observed_metrics={"throughput": 124.0, "error_rate": 0.03},
        sample_size=500,
    )
    with pytest.raises(ExternalTestRequiredError):
        engine.promote_to_finding(proposal, wrong_type)

    failed_test = ExternalTestEvidence(
        test_id="t-2",
        test_type=ExternalTestType.CONTROLLED_AB_TEST,
        passed=False,
        observed_metrics={"throughput": 101.0, "error_rate": 0.05},
        sample_size=500,
    )
    with pytest.raises(ExternalTestRequiredError):
        engine.promote_to_finding(proposal, failed_test)

    missing_metric = ExternalTestEvidence(
        test_id="t-3",
        test_type=ExternalTestType.CONTROLLED_AB_TEST,
        passed=True,
        observed_metrics={"throughput": 124.0},
        sample_size=500,
    )
    with pytest.raises(ExternalTestRequiredError):
        engine.promote_to_finding(proposal, missing_metric)


def test_promote_to_real_world_finding_with_valid_external_test():
    engine = ExperimentHandoffEngine()
    proposal = engine.create_proposal(
        proposal_id="exp-6.6-003",
        comparison=_sample_comparison(),
        required_test_type=ExternalTestType.FIELD_TRIAL,
    )
    evidence = ExternalTestEvidence(
        test_id="field-trial-99",
        test_type=ExternalTestType.FIELD_TRIAL,
        passed=True,
        observed_metrics={"throughput": 123.5, "error_rate": 0.031},
        sample_size=1200,
        notes="2-week randomized field trial",
    )

    finding = engine.promote_to_finding(proposal, evidence)
    assert finding.is_real_world_finding is True
    assert finding.status == FindingStatus.VERIFIED_REAL_WORLD_FINDING
    assert finding.external_test.test_id == "field-trial-99"
