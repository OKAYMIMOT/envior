"""Unit tests for PR 15.6 — Outcome measurement."""

import pytest

from packages.network_orchestration.outcome_measurement import (
    BaselineMetric,
    CausalConfidence,
    Confounder,
    OutcomeMeasurer,
    OutcomeMetric,
)


def test_compare_outcomes_to_baseline_with_confounders_and_limitations() -> None:
    measurer = OutcomeMeasurer()
    baselines = [
        BaselineMetric(name="latency_ms", value=200.0, unit="ms", sample_size=100),
        BaselineMetric(name="error_rate", value=0.05, unit="ratio", sample_size=100),
    ]
    outcomes = [
        OutcomeMetric(name="latency_ms", value=150.0, unit="ms", sample_size=120),
        OutcomeMetric(name="error_rate", value=0.02, unit="ratio", sample_size=120),
    ]
    confounders = [
        Confounder(
            name="traffic_mix_shift",
            description="Higher proportion of cached read requests during pilot window.",
            severity="medium",
        )
    ]
    limitations = ["No randomized control group; pre/post comparison only."]

    report = measurer.compare(
        pilot_id="pilot-15-6",
        baselines=baselines,
        outcomes=outcomes,
        confounders=confounders,
        limitations=limitations,
        causal_confidence=CausalConfidence.OBSERVED_ONLY,
    )

    assert report.pilot_id == "pilot-15-6"
    assert len(report.deltas) == 2
    assert report.deltas[0].absolute_change == pytest.approx(-50.0)
    assert report.deltas[0].percent_change == pytest.approx(-25.0)
    assert "Observed changes:" in report.observed_change_summary
    assert "does not establish causal attribution" in report.causal_attribution_note
    assert len(report.confounders) == 1
    assert len(report.limitations) == 1


def test_compare_zero_baseline_handles_percent_change() -> None:
    measurer = OutcomeMeasurer()
    report = measurer.compare(
        pilot_id="pilot-zero",
        baselines=[BaselineMetric(name="incidents", value=0.0)],
        outcomes=[OutcomeMetric(name="incidents", value=2.0)],
    )
    assert report.deltas[0].absolute_change == pytest.approx(2.0)
    assert report.deltas[0].percent_change is None


def test_compare_missing_baseline_raises() -> None:
    measurer = OutcomeMeasurer()
    with pytest.raises(ValueError, match="Missing baseline"):
        measurer.compare(
            pilot_id="pilot-err",
            baselines=[BaselineMetric(name="a", value=1.0)],
            outcomes=[OutcomeMetric(name="b", value=2.0)],
        )


def test_compare_empty_inputs_raise() -> None:
    measurer = OutcomeMeasurer()
    with pytest.raises(ValueError, match="non-empty"):
        measurer.compare(pilot_id="pilot-empty", baselines=[], outcomes=[])
