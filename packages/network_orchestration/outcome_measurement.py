"""Outcome measurement for comparing pilot outcomes to baseline with confounders and limitations."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class CausalConfidence(str, Enum):
    """Strength of causal attribution for an observed outcome change."""

    OBSERVED_ONLY = "observed_only"
    CORRELATED = "correlated"
    QUASI_EXPERIMENTAL = "quasi_experimental"
    EXPERIMENTAL = "experimental"


class BaselineMetric(BaseModel):
    """Baseline measurement recorded before a pilot intervention."""

    name: str = Field(..., min_length=1)
    value: float
    unit: str = ""
    sample_size: int = Field(default=0, ge=0)


class OutcomeMetric(BaseModel):
    """Outcome measurement recorded after a pilot intervention."""

    name: str = Field(..., min_length=1)
    value: float
    unit: str = ""
    sample_size: int = Field(default=0, ge=0)


class Confounder(BaseModel):
    """External factor that may influence observed outcomes."""

    name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    severity: str = Field(default="medium", pattern="^(low|medium|high)$")


class MetricDelta(BaseModel):
    """Comparison between a baseline metric and an outcome metric."""

    metric_name: str
    baseline_value: float
    outcome_value: float
    absolute_change: float
    percent_change: float | None = None
    unit: str = ""


class OutcomeReport(BaseModel):
    """Report comparing outcomes to baseline while separating observation from causation."""

    pilot_id: str = Field(..., min_length=1)
    deltas: list[MetricDelta]
    observed_change_summary: str
    causal_attribution_note: str
    causal_confidence: CausalConfidence
    confounders: list[Confounder] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class OutcomeMeasurer:
    """Compares pilot outcomes against baselines and documents confounders and limitations."""

    def compare(
        self,
        pilot_id: str,
        baselines: list[BaselineMetric],
        outcomes: list[OutcomeMetric],
        confounders: list[Confounder] | None = None,
        limitations: list[str] | None = None,
        causal_confidence: CausalConfidence = CausalConfidence.OBSERVED_ONLY,
    ) -> OutcomeReport:
        """Compare outcome metrics to baseline metrics and return an OutcomeReport."""
        if not baselines or not outcomes:
            raise ValueError("Both baselines and outcomes must be non-empty.")

        baseline_map = {b.name: b for b in baselines}
        deltas: list[MetricDelta] = []

        for outcome in outcomes:
            if outcome.name not in baseline_map:
                raise ValueError(f"Missing baseline for outcome metric: {outcome.name}")
            baseline = baseline_map[outcome.name]
            abs_change = outcome.value - baseline.value
            pct_change = (abs_change / baseline.value * 100.0) if baseline.value != 0 else None
            deltas.append(
                MetricDelta(
                    metric_name=outcome.name,
                    baseline_value=baseline.value,
                    outcome_value=outcome.value,
                    absolute_change=abs_change,
                    percent_change=pct_change,
                    unit=outcome.unit or baseline.unit,
                )
            )

        conf_list = confounders or []
        lim_list = limitations or []

        observed_parts = [
            f"{d.metric_name}: {d.baseline_value} -> {d.outcome_value} ({d.absolute_change:+.2f})"
            for d in deltas
        ]
        observed_summary = "Observed changes: " + "; ".join(observed_parts) + "."

        if causal_confidence == CausalConfidence.EXPERIMENTAL:
            causal_note = (
                f"Causal attribution (experimental): {len(deltas)} metric(s) evaluated under "
                f"controlled conditions with {len(conf_list)} documented confounder(s) and "
                f"{len(lim_list)} limitation(s)."
            )
        else:
            causal_note = (
                f"Observed change does not establish causal attribution "
                f"(confidence={causal_confidence.value}); {len(conf_list)} confounder(s) "
                f"and {len(lim_list)} limitation(s) documented."
            )

        return OutcomeReport(
            pilot_id=pilot_id,
            deltas=deltas,
            observed_change_summary=observed_summary,
            causal_attribution_note=causal_note,
            causal_confidence=causal_confidence,
            confounders=conf_list,
            limitations=lim_list,
        )
