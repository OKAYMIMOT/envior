"""AFTERMATH simulation-to-experiment handoff (PR 6.6)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from packages.aftermath.scenarios import ScenarioComparison
from packages.aftermath.sensitivity import SensitivityAnalysisReport, UncertaintyRange


class ExternalTestType(StrEnum):
    """Supported external empirical test types."""

    CONTROLLED_AB_TEST = "controlled_ab_test"
    FIELD_TRIAL = "field_trial"
    SHADOW_DEPLOYMENT = "shadow_deployment"
    OBSERVATIONAL_QUASI_EXPERIMENT = "observational_quasi_experiment"


class FindingStatus(StrEnum):
    """Lifecycle status of a simulation result relative to real-world validity."""

    SIMULATION_ONLY = "simulation_only"
    EXPERIMENT_PROPOSED = "experiment_proposed"
    EXTERNAL_TEST_FAILED = "external_test_failed"
    VERIFIED_REAL_WORLD_FINDING = "verified_real_world_finding"


class ExternalTestRequiredError(ValueError):
    """Raised when attempting to promote a simulation result without a valid external test."""


@dataclass(frozen=True)
class MeasurableMetric:
    """A measurable outcome metric for an experiment proposal."""

    name: str
    expected_delta: float
    baseline_value: float
    simulated_value: float
    uncertainty_range: UncertaintyRange | None = None

    @property
    def direction(self) -> str:
        if self.expected_delta > 0:
            return "increase"
        if self.expected_delta < 0:
            return "decrease"
        return "no_change"


@dataclass(frozen=True)
class ExternalTestEvidence:
    """Recorded evidence from an external empirical test."""

    test_id: str
    test_type: ExternalTestType
    passed: bool
    observed_metrics: dict[str, float] = field(default_factory=dict)
    sample_size: int = 0
    notes: str = ""


@dataclass(frozen=True)
class ExperimentProposal:
    """A measurable experiment proposal derived from a promising simulation result."""

    proposal_id: str
    scenario_id: str
    baseline_scenario_id: str
    hypothesis: str
    target_metrics: tuple[MeasurableMetric, ...]
    required_test_type: ExternalTestType
    success_criteria: dict[str, float]
    assumptions_to_validate: tuple[str, ...] = ()
    status: FindingStatus = FindingStatus.EXPERIMENT_PROPOSED
    is_real_world_finding: bool = False


@dataclass(frozen=True)
class RealWorldFinding:
    """A simulation finding promoted only after passing an appropriate external test."""

    proposal_id: str
    scenario_id: str
    external_test: ExternalTestEvidence
    status: FindingStatus = FindingStatus.VERIFIED_REAL_WORLD_FINDING
    is_real_world_finding: bool = True


class ExperimentHandoffEngine:
    """Converts promising simulation results into measurable experiment proposals."""

    def create_proposal(
        self,
        proposal_id: str,
        comparison: ScenarioComparison,
        required_test_type: ExternalTestType = ExternalTestType.CONTROLLED_AB_TEST,
        min_abs_delta: float = 0.0,
        sensitivity_report: SensitivityAnalysisReport | None = None,
        extra_assumptions: Iterable[str] = (),
    ) -> ExperimentProposal:
        """Convert a scenario comparison into a measurable experiment proposal."""
        if not proposal_id.strip():
            raise ValueError("proposal_id must not be empty")

        promising_deltas = [
            delta
            for delta in comparison.deltas
            if abs(delta.absolute_delta) >= min_abs_delta and delta.absolute_delta != 0.0
        ]
        if not promising_deltas:
            raise ValueError(
                "No promising non-zero deltas meet min_abs_delta to propose an experiment"
            )

        uncertainty_by_metric = self._index_uncertainty(sensitivity_report)
        metrics = tuple(
            MeasurableMetric(
                name=d.metric,
                expected_delta=d.absolute_delta,
                baseline_value=d.baseline_value,
                simulated_value=d.scenario_value,
                uncertainty_range=uncertainty_by_metric.get(d.metric),
            )
            for d in promising_deltas
        )
        success_criteria = {m.name: m.expected_delta for m in metrics}

        assumptions: list[str] = list(extra_assumptions)
        for assumption in comparison.explicit_assumptions:
            assumption_text = str(assumption)
            if assumption_text not in assumptions:
                assumptions.append(assumption_text)
        if sensitivity_report is not None:
            for dom_assumption in sensitivity_report.dominant_assumptions:
                if dom_assumption not in assumptions:
                    assumptions.append(dom_assumption)

        metric_summary = ", ".join(
            f"{m.name} ({m.direction} by {abs(m.expected_delta):.4g})" for m in metrics
        )
        hypothesis = (
            f"Applying scenario '{comparison.compared_scenario_id}' instead of "
            f"'{comparison.baseline_scenario_id}' will produce measurable changes in: {metric_summary}."
        )

        return ExperimentProposal(
            proposal_id=proposal_id,
            scenario_id=comparison.compared_scenario_id,
            baseline_scenario_id=comparison.baseline_scenario_id,
            hypothesis=hypothesis,
            target_metrics=metrics,
            required_test_type=required_test_type,
            success_criteria=success_criteria,
            assumptions_to_validate=tuple(assumptions),
            status=FindingStatus.EXPERIMENT_PROPOSED,
            is_real_world_finding=False,
        )

    def promote_to_finding(
        self,
        proposal: ExperimentProposal,
        external_test: ExternalTestEvidence | None,
    ) -> RealWorldFinding:
        """Promote a proposal to a real-world finding only if an appropriate external test passes."""
        if external_test is None:
            raise ExternalTestRequiredError(
                "Simulation output cannot become a real-world finding without an external test."
            )
        if external_test.test_type != proposal.required_test_type:
            raise ExternalTestRequiredError(
                f"External test type '{external_test.test_type.value}' does not match "
                f"required '{proposal.required_test_type.value}'."
            )
        if external_test.sample_size <= 0:
            raise ExternalTestRequiredError("External test must have a positive sample_size.")
        if not external_test.passed:
            raise ExternalTestRequiredError(
                f"External test '{external_test.test_id}' did not pass; "
                "simulation output cannot become a real-world finding."
            )
        missing_metrics = [
            m.name for m in proposal.target_metrics if m.name not in external_test.observed_metrics
        ]
        if missing_metrics:
            raise ExternalTestRequiredError(
                f"External test is missing observed metrics: {', '.join(missing_metrics)}."
            )

        return RealWorldFinding(
            proposal_id=proposal.proposal_id,
            scenario_id=proposal.scenario_id,
            external_test=external_test,
            status=FindingStatus.VERIFIED_REAL_WORLD_FINDING,
            is_real_world_finding=True,
        )

    @staticmethod
    def _index_uncertainty(
        sensitivity_report: SensitivityAnalysisReport | None,
    ) -> dict[str, UncertaintyRange]:
        if sensitivity_report is None:
            return {}
        return dict(sensitivity_report.uncertainty_ranges)
