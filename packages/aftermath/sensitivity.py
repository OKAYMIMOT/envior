"""AFTERMATH sensitivity and uncertainty analysis (PR 6.5)."""

from __future__ import annotations

import math
import random
from collections.abc import Callable

from pydantic import BaseModel, Field, model_validator


class ParameterUncertaintySpec(BaseModel):
    """Uncertainty bounds for a single model parameter."""

    parameter: str
    nominal_value: float
    low_value: float
    high_value: float
    distribution: str = "uniform"

    @model_validator(mode="after")
    def _validate_bounds(self) -> ParameterUncertaintySpec:
        if self.low_value > self.high_value:
            raise ValueError(
                f"low_value ({self.low_value}) must be <= high_value ({self.high_value})"
            )
        return self


class StructuralAssumptionSpec(BaseModel):
    """Structural assumption with baseline and alternative choices."""

    assumption_id: str
    description: str
    baseline_choice: str
    alternative_choices: list[str] = Field(default_factory=list)


class AlternativeModelSpec(BaseModel):
    """Metadata for an alternative model tested against the baseline model."""

    model_id: str
    model_version: str = "1.0.0"
    description: str = ""


class UncertaintyRange(BaseModel):
    """Summary uncertainty range for an output metric."""

    metric: str
    baseline_value: float
    min_value: float
    max_value: float
    mean_value: float
    p10: float
    p50: float
    p90: float
    spread: float


class ParameterSensitivity(BaseModel):
    """One-at-a-time sensitivity result for a parameter and metric."""

    parameter: str
    metric: str
    low_output: float
    high_output: float
    swing: float
    relative_swing: float
    is_dominant: bool = False


class StructuralSensitivity(BaseModel):
    """Sensitivity result for a structural assumption and metric."""

    assumption_id: str
    metric: str
    baseline_output: float
    alternative_outputs: dict[str, float] = Field(default_factory=dict)
    max_deviation: float
    dominant_choice: str
    is_dominant: bool = False


class AlternativeModelComparison(BaseModel):
    """Comparison of an alternative model's outputs against baseline."""

    model_id: str
    model_version: str
    outputs: dict[str, float] = Field(default_factory=dict)
    deltas_from_baseline: dict[str, float] = Field(default_factory=dict)


class SensitivityAnalysisReport(BaseModel):
    """Full sensitivity and uncertainty analysis report."""

    analysis_id: str
    baseline_model_id: str
    uncertainty_ranges: dict[str, UncertaintyRange] = Field(default_factory=dict)
    parameter_sensitivities: list[ParameterSensitivity] = Field(default_factory=list)
    structural_sensitivities: list[StructuralSensitivity] = Field(default_factory=list)
    alternative_model_comparisons: list[AlternativeModelComparison] = Field(default_factory=list)
    dominant_assumptions: list[str] = Field(default_factory=list)


EvaluatorFn = Callable[[dict[str, float], dict[str, str]], dict[str, float]]


def _percentile(sorted_vals: list[float], q: float) -> float:
    """Compute linear-interpolated percentile q in [0, 1] on a sorted non-empty list."""
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    idx = q * (len(sorted_vals) - 1)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return sorted_vals[lo]
    frac = idx - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _sample_parameter(rng: random.Random, spec: ParameterUncertaintySpec) -> float:
    if spec.low_value == spec.high_value:
        return spec.low_value
    if spec.distribution == "triangular":
        mode = min(max(spec.nominal_value, spec.low_value), spec.high_value)
        return rng.triangular(spec.low_value, spec.high_value, mode)
    return rng.uniform(spec.low_value, spec.high_value)


class SensitivityAnalyzer:
    """Tests parameter uncertainty, structural assumptions, and alternative models."""

    def analyze(
        self,
        analysis_id: str,
        baseline_model_id: str,
        baseline_inputs: dict[str, float],
        evaluator: EvaluatorFn,
        parameter_uncertainties: list[ParameterUncertaintySpec] | None = None,
        structural_assumptions: list[StructuralAssumptionSpec] | None = None,
        alternative_models: list[tuple[AlternativeModelSpec, EvaluatorFn]] | None = None,
        num_samples: int = 50,
        seed: int = 0,
        dominance_threshold: float = 0.25,
    ) -> SensitivityAnalysisReport:
        params = parameter_uncertainties or []
        assumptions = structural_assumptions or []
        alt_models = alternative_models or []

        baseline_choices = {a.assumption_id: a.baseline_choice for a in assumptions}
        baseline_outputs = evaluator(dict(baseline_inputs), dict(baseline_choices))

        # 1. One-at-a-time parameter sensitivity
        param_sensitivities: list[ParameterSensitivity] = []
        for spec in params:
            low_inputs = dict(baseline_inputs)
            low_inputs[spec.parameter] = spec.low_value
            low_out = evaluator(low_inputs, dict(baseline_choices))

            high_inputs = dict(baseline_inputs)
            high_inputs[spec.parameter] = spec.high_value
            high_out = evaluator(high_inputs, dict(baseline_choices))

            for metric, base_val in baseline_outputs.items():
                lo_v = low_out.get(metric, base_val)
                hi_v = high_out.get(metric, base_val)
                swing = abs(hi_v - lo_v)
                denom = abs(base_val) if abs(base_val) > 1e-12 else 1.0
                rel = swing / denom
                param_sensitivities.append(
                    ParameterSensitivity(
                        parameter=spec.parameter,
                        metric=metric,
                        low_output=lo_v,
                        high_output=hi_v,
                        swing=swing,
                        relative_swing=rel,
                    )
                )

        # 2. Structural assumption sensitivity
        struct_sensitivities: list[StructuralSensitivity] = []
        for assumption in assumptions:
            alt_outs_by_choice: dict[str, dict[str, float]] = {}
            for choice in assumption.alternative_choices:
                choices = dict(baseline_choices)
                choices[assumption.assumption_id] = choice
                alt_outs_by_choice[choice] = evaluator(dict(baseline_inputs), choices)

            for metric, base_val in baseline_outputs.items():
                metric_alts: dict[str, float] = {}
                max_dev = 0.0
                dom_choice = assumption.baseline_choice
                for choice, out_dict in alt_outs_by_choice.items():
                    val = out_dict.get(metric, base_val)
                    metric_alts[choice] = val
                    dev = abs(val - base_val)
                    if dev > max_dev:
                        max_dev = dev
                        dom_choice = choice
                struct_sensitivities.append(
                    StructuralSensitivity(
                        assumption_id=assumption.assumption_id,
                        metric=metric,
                        baseline_output=base_val,
                        alternative_outputs=metric_alts,
                        max_deviation=max_dev,
                        dominant_choice=dom_choice,
                    )
                )

        # 3. Alternative model comparison
        alt_comparisons: list[AlternativeModelComparison] = []
        for alt_spec, alt_fn in alt_models:
            alt_out = alt_fn(dict(baseline_inputs), dict(baseline_choices))
            deltas = {
                metric: alt_out.get(metric, 0.0) - base_val
                for metric, base_val in baseline_outputs.items()
            }
            alt_comparisons.append(
                AlternativeModelComparison(
                    model_id=alt_spec.model_id,
                    model_version=alt_spec.model_version,
                    outputs=alt_out,
                    deltas_from_baseline=deltas,
                )
            )

        # 4. Monte Carlo parameter uncertainty ranges
        rng = random.Random(seed)
        samples_by_metric: dict[str, list[float]] = {m: [] for m in baseline_outputs}
        for _ in range(max(1, num_samples)):
            sampled_inputs = dict(baseline_inputs)
            for spec in params:
                sampled_inputs[spec.parameter] = _sample_parameter(rng, spec)
            out = evaluator(sampled_inputs, dict(baseline_choices))
            for m, base_val in baseline_outputs.items():
                samples_by_metric[m].append(out.get(m, base_val))

        uncertainty_ranges: dict[str, UncertaintyRange] = {}
        for metric, vals in samples_by_metric.items():
            sorted_vals = sorted(vals)
            min_v = sorted_vals[0]
            max_v = sorted_vals[-1]
            mean_v = sum(sorted_vals) / len(sorted_vals)
            uncertainty_ranges[metric] = UncertaintyRange(
                metric=metric,
                baseline_value=baseline_outputs[metric],
                min_value=min_v,
                max_value=max_v,
                mean_value=mean_v,
                p10=_percentile(sorted_vals, 0.10),
                p50=_percentile(sorted_vals, 0.50),
                p90=_percentile(sorted_vals, 0.90),
                spread=max_v - min_v,
            )

        # 5. Identify dominant assumptions
        impact_scores: dict[str, float] = {}
        for ps in param_sensitivities:
            if ps.relative_swing >= dominance_threshold:
                ps.is_dominant = True
            key = f"param:{ps.parameter}"
            impact_scores[key] = max(impact_scores.get(key, 0.0), ps.relative_swing)

        for ss in struct_sensitivities:
            denom = abs(ss.baseline_output) if abs(ss.baseline_output) > 1e-12 else 1.0
            rel_dev = ss.max_deviation / denom
            if rel_dev >= dominance_threshold:
                ss.is_dominant = True
            key = f"assumption:{ss.assumption_id}"
            impact_scores[key] = max(impact_scores.get(key, 0.0), rel_dev)

        dominant_assumptions = [
            k
            for k, score in sorted(impact_scores.items(), key=lambda item: item[1], reverse=True)
            if score >= dominance_threshold
        ]
        if not dominant_assumptions and impact_scores:
            top_key, top_score = max(impact_scores.items(), key=lambda item: item[1])
            if top_score > 0.0:
                dominant_assumptions = [top_key]

        return SensitivityAnalysisReport(
            analysis_id=analysis_id,
            baseline_model_id=baseline_model_id,
            uncertainty_ranges=uncertainty_ranges,
            parameter_sensitivities=param_sensitivities,
            structural_sensitivities=struct_sensitivities,
            alternative_model_comparisons=alt_comparisons,
            dominant_assumptions=dominant_assumptions,
        )
