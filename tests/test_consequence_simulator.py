"""Unit tests for PR 19.8 — Consequence Simulator."""

import pytest

from packages.foundry_ui.consequence_simulator import (
    AssumptionItem,
    CalibrationStatus,
    ConsequenceScenario,
    ConsequenceSimulatorService,
    ScenarioControl,
    SensitivityEntry,
    UncertaintyBand,
)


def _sample_scenario(
    scenario_id: str = "scen-1",
    calibration: CalibrationStatus = CalibrationStatus.UNCALIBRATED,
    evidence_count: int = 0,
    is_predictive: bool = True,
) -> ConsequenceScenario:
    return ConsequenceScenario(
        scenario_id=scenario_id,
        title="Grid Load Shift",
        description="Simulate peak demand reduction.",
        controls=[
            ScenarioControl(
                parameter_name="adoption_rate",
                current_value=0.3,
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                unit="ratio",
            )
        ],
        assumptions=[
            AssumptionItem(
                assumption_id="a1",
                statement="Households respond to time-of-use pricing.",
                confidence=0.7,
                evidence_refs=["ev-101"] if evidence_count > 0 else [],
                is_validated=evidence_count > 0,
            )
        ],
        sensitivity=[
            SensitivityEntry(
                parameter_name="adoption_rate",
                impact_score=0.85,
                direction="negative",
                elasticity=-0.6,
            )
        ],
        uncertainty_bands=[
            UncertaintyBand(
                metric_name="peak_mw",
                lower_bound=110.0,
                median=125.0,
                upper_bound=145.0,
                confidence_level=0.90,
                is_predictive=is_predictive,
            )
        ],
        calibration_status=calibration,
        evidence_count=evidence_count,
    )


def test_uncalibrated_scenario_disables_predictive_flag() -> None:
    svc = ConsequenceSimulatorService()
    scen = svc.create_scenario(
        _sample_scenario(
            calibration=CalibrationStatus.UNCALIBRATED,
            evidence_count=0,
            is_predictive=True,
        )
    )
    assert scen.uncertainty_bands[0].is_predictive is False
    assert "not predictive" in scen.caveat.lower()


def test_calibrated_scenario_with_evidence_preserves_predictive_flag() -> None:
    svc = ConsequenceSimulatorService()
    scen = svc.create_scenario(
        _sample_scenario(
            calibration=CalibrationStatus.CALIBRATED,
            evidence_count=3,
            is_predictive=True,
        )
    )
    assert scen.uncertainty_bands[0].is_predictive is True


def test_update_control_clamps_to_bounds() -> None:
    svc = ConsequenceSimulatorService()
    svc.create_scenario(_sample_scenario())

    updated_high = svc.update_control("scen-1", "adoption_rate", 1.8)
    assert updated_high.controls[0].current_value == 1.0

    updated_low = svc.update_control("scen-1", "adoption_rate", -0.5)
    assert updated_low.controls[0].current_value == 0.0


def test_update_missing_scenario_or_control_raises() -> None:
    svc = ConsequenceSimulatorService()
    svc.create_scenario(_sample_scenario())

    with pytest.raises(KeyError):
        svc.update_control("missing", "adoption_rate", 0.5)

    with pytest.raises(KeyError):
        svc.update_control("scen-1", "missing_param", 0.5)


def test_compare_scenarios_returns_median_deltas() -> None:
    svc = ConsequenceSimulatorService()
    base = _sample_scenario("base")
    alt = _sample_scenario("alt", calibration=CalibrationStatus.CALIBRATED, evidence_count=2)
    alt = alt.model_copy(
        update={
            "uncertainty_bands": [
                UncertaintyBand(
                    metric_name="peak_mw",
                    lower_bound=95.0,
                    median=105.0,
                    upper_bound=120.0,
                    is_predictive=True,
                )
            ]
        }
    )
    svc.create_scenario(base)
    svc.create_scenario(alt)

    comp = svc.compare_scenarios("base", "alt")
    assert comp.delta_summary["peak_mw"] == -20.0
    assert "uncalibrated" in comp.caveat
    assert "calibrated" in comp.caveat
