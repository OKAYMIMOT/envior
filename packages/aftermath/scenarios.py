"""AFTERMATH intervention and scenario engine."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, Field


class CounterfactualAssumption(BaseModel):
    """Explicit counterfactual assumption for a scenario or intervention."""

    assumption_id: str
    description: str
    target_parameter: str
    baseline_value: float
    assumed_value: float
    rationale: str = ""


class Intervention(BaseModel):
    """A bounded intervention modifying model parameters under explicit assumptions."""

    intervention_id: str
    name: str
    description: str = ""
    parameter_overrides: dict[str, float] = Field(default_factory=dict)
    counterfactual_assumptions: list[CounterfactualAssumption] = Field(default_factory=list)


class ParameterBound(BaseModel):
    """Inclusive numeric bounds for a scenario parameter."""

    min_value: float | None = None
    max_value: float | None = None


class ScenarioSpec(BaseModel):
    """Pinned scenario specification for reproducible execution."""

    scenario_id: str
    name: str
    model_id: str
    model_version: str
    model_type: str = "what_if"
    baseline_inputs: dict[str, float] = Field(default_factory=dict)
    interventions: list[Intervention] = Field(default_factory=list)
    parameter_bounds: dict[str, ParameterBound] = Field(default_factory=dict)
    seed: int = 0
    horizon_steps: int = Field(default=1, ge=1)
    max_horizon_steps: int = Field(default=365, ge=1)
    validated_forecasting_criteria_met: bool = False


class ScenarioResult(BaseModel):
    """Reproducible output of a single scenario run."""

    scenario_id: str
    model_id: str
    model_version: str
    model_type: str = "what_if"
    output_label: Literal["scenario", "forecast"] = "scenario"
    is_forecast: bool = False
    input_digest: str
    effective_parameters: dict[str, float]
    outputs: dict[str, float]
    assumptions_applied: list[CounterfactualAssumption] = Field(default_factory=list)


class ScenarioDelta(BaseModel):
    """Difference between a candidate scenario and a baseline scenario for one metric."""

    metric: str
    baseline_value: float
    scenario_value: float
    absolute_delta: float
    relative_delta: float | None = None


class ScenarioComparison(BaseModel):
    """Comparison of two scenario results with explicit assumptions."""

    baseline_scenario_id: str
    compared_scenario_id: str
    deltas: list[ScenarioDelta]
    explicit_assumptions: list[CounterfactualAssumption] = Field(default_factory=list)


SimulatorFn = Callable[[dict[str, float], int, int], dict[str, float]]


def _compute_input_digest(spec: ScenarioSpec) -> str:
    payload = spec.model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ScenarioEngine:
    """Executes pinned scenarios reproducibly and compares intervention outcomes."""

    def run_scenario(self, spec: ScenarioSpec, simulator: SimulatorFn) -> ScenarioResult:
        """Run a scenario from pinned inputs, interventions, and model version."""
        if spec.horizon_steps > spec.max_horizon_steps:
            raise ValueError(
                f"horizon_steps ({spec.horizon_steps}) exceeds "
                f"max_horizon_steps ({spec.max_horizon_steps})"
            )

        effective_parameters = dict(spec.baseline_inputs)
        assumptions_applied: list[CounterfactualAssumption] = []

        for intervention in spec.interventions:
            for assumption in intervention.counterfactual_assumptions:
                effective_parameters[assumption.target_parameter] = assumption.assumed_value
                assumptions_applied.append(assumption)
            for param, value in intervention.parameter_overrides.items():
                effective_parameters[param] = value

        for param, bound in spec.parameter_bounds.items():
            if param not in effective_parameters:
                continue
            val = effective_parameters[param]
            if bound.min_value is not None and val < bound.min_value:
                raise ValueError(
                    f"Parameter '{param}' ({val}) is below min_value ({bound.min_value})"
                )
            if bound.max_value is not None and val > bound.max_value:
                raise ValueError(
                    f"Parameter '{param}' ({val}) exceeds max_value ({bound.max_value})"
                )

        outputs = simulator(dict(effective_parameters), spec.horizon_steps, spec.seed)
        output_label: Literal["scenario", "forecast"] = (
            "forecast" if spec.validated_forecasting_criteria_met else "scenario"
        )
        return ScenarioResult(
            scenario_id=spec.scenario_id,
            model_id=spec.model_id,
            model_version=spec.model_version,
            model_type=spec.model_type,
            output_label=output_label,
            is_forecast=spec.validated_forecasting_criteria_met,
            input_digest=_compute_input_digest(spec),
            effective_parameters=effective_parameters,
            outputs=outputs,
            assumptions_applied=assumptions_applied,
        )

    def compare(
        self,
        baseline: ScenarioResult,
        candidate: ScenarioResult,
    ) -> ScenarioComparison:
        """Compare a candidate scenario against a baseline scenario."""
        metrics = sorted(set(baseline.outputs.keys()) & set(candidate.outputs.keys()))
        deltas: list[ScenarioDelta] = []
        for metric in metrics:
            base_val = baseline.outputs[metric]
            cand_val = candidate.outputs[metric]
            abs_delta = cand_val - base_val
            rel_delta = (abs_delta / base_val) if base_val != 0.0 else None
            deltas.append(
                ScenarioDelta(
                    metric=metric,
                    baseline_value=base_val,
                    scenario_value=cand_val,
                    absolute_delta=abs_delta,
                    relative_delta=rel_delta,
                )
            )
        return ScenarioComparison(
            baseline_scenario_id=baseline.scenario_id,
            compared_scenario_id=candidate.scenario_id,
            deltas=deltas,
            explicit_assumptions=list(candidate.assumptions_applied),
        )
