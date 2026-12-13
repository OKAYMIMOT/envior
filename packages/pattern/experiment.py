"""Mechanism experiment generator for falsifying transfer assumptions (PR 5.5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from packages.pattern.transfer import TransferHypothesis, TransferabilityEvaluation


class ExperimentVariable(BaseModel):
    """A variable tracked or manipulated in a falsification experiment."""

    name: str
    role: Literal["independent", "dependent", "control", "confounding"]
    description: str
    measurement_unit: str | None = None


class OutcomeMeasure(BaseModel):
    """Outcome metric and explicit falsification criterion."""

    name: str
    metric: str
    falsification_criterion: str
    target_direction: str | None = None


class SampleDataRequirement(BaseModel):
    """Sample size and data collection requirements for the experiment."""

    data_source: str
    minimum_sample_size: int = Field(ge=1)
    collection_window: str
    notes: str | None = None


class StopCondition(BaseModel):
    """Explicit condition under which the experiment halts."""

    condition: str
    threshold: str
    action: str = "halt_and_falsify"


class MechanismExperiment(BaseModel):
    """Structured experiment designed to falsify a transfer assumption."""

    experiment_id: str
    title: str
    target_assumption: str
    falsification_hypothesis: str
    variables: list[ExperimentVariable] = Field(min_length=1)
    baseline: str
    outcome_measures: list[OutcomeMeasure] = Field(min_length=1)
    sample_data_needs: list[SampleDataRequirement] = Field(min_length=1)
    stop_conditions: list[StopCondition] = Field(min_length=1)
    source_domain: str | None = None
    target_domain: str | None = None
    mechanism_name: str | None = None


class ExperimentSuite(BaseModel):
    """Collection of falsification experiments for a mechanism transfer."""

    mechanism_name: str
    source_domain: str
    target_domain: str
    experiments: list[MechanismExperiment]
    total_assumptions_tested: int


class MechanismExperimentGenerator:
    """Generates falsification experiments from transferability evaluations."""

    def generate_for_assumption(
        self,
        assumption: str,
        mechanism_name: str,
        source_domain: str,
        target_domain: str,
        index: int = 1,
    ) -> MechanismExperiment:
        """Build a falsification experiment for a single transfer assumption."""
        exp_id = f"exp-{index:03d}"
        return MechanismExperiment(
            experiment_id=exp_id,
            title=f"Falsify assumption {index}: {assumption[:60]}",
            target_assumption=assumption,
            falsification_hypothesis=(
                f"If '{assumption}' does not hold in {target_domain}, "
                f"the {mechanism_name} mechanism will fail to reproduce its {source_domain} outcome."
            ),
            variables=[
                ExperimentVariable(
                    name="enabling_condition_presence",
                    role="independent",
                    description=f"Whether '{assumption}' is satisfied in {target_domain}.",
                    measurement_unit="boolean",
                ),
                ExperimentVariable(
                    name="mechanism_outcome_delta",
                    role="dependent",
                    description=f"Observed change in {target_domain} target metric vs baseline.",
                    measurement_unit="percent_change",
                ),
                ExperimentVariable(
                    name="domain_confounders",
                    role="control",
                    description=f"Baseline operational load and external factors in {target_domain}.",
                ),
            ],
            baseline=(
                f"Current {target_domain} performance without {mechanism_name} intervention "
                f"(historical 30-day rolling average)."
            ),
            outcome_measures=[
                OutcomeMeasure(
                    name="primary_transfer_effect",
                    metric="relative_outcome_change",
                    falsification_criterion=(
                        "Outcome delta is <= 0 or statistically indistinguishable from baseline (p >= 0.05)."
                    ),
                    target_direction="positive",
                ),
            ],
            sample_data_needs=[
                SampleDataRequirement(
                    data_source=f"{target_domain}_operational_telemetry",
                    minimum_sample_size=30,
                    collection_window="14 days",
                    notes=f"Paired baseline and intervention observations in {target_domain}.",
                ),
            ],
            stop_conditions=[
                StopCondition(
                    condition="guardrail_degradation",
                    threshold="> 10% regression in core target domain SLA",
                    action="halt_and_falsify",
                ),
                StopCondition(
                    condition="futility_bound",
                    threshold="No positive signal after 100% of minimum_sample_size",
                    action="halt_and_falsify",
                ),
            ],
            source_domain=source_domain,
            target_domain=target_domain,
            mechanism_name=mechanism_name,
        )

    def generate_from_evaluation(
        self,
        evaluation: TransferabilityEvaluation,
        hypothesis: TransferHypothesis | None = None,
    ) -> ExperimentSuite:
        """Generate a suite of falsification experiments from a TransferabilityEvaluation."""
        assumptions = list(evaluation.assumptions)
        effective_hypothesis = hypothesis or evaluation.hypothesis
        if effective_hypothesis is not None:
            for test in effective_hypothesis.disconfirming_tests:
                if test.falsification_criterion and test.falsification_criterion not in assumptions:
                    assumptions.append(test.falsification_criterion)

        experiments = [
            self.generate_for_assumption(
                assumption=assumption,
                mechanism_name=evaluation.source_mechanism_id,
                source_domain=evaluation.source_domain,
                target_domain=evaluation.target_domain,
                index=idx,
            )
            for idx, assumption in enumerate(assumptions, start=1)
        ]

        return ExperimentSuite(
            mechanism_name=evaluation.source_mechanism_id,
            source_domain=evaluation.source_domain,
            target_domain=evaluation.target_domain,
            experiments=experiments,
            total_assumptions_tested=len(experiments),
        )
