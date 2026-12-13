"""Unit tests for AFTERMATH intervention and scenario engine (PR 6.4)."""

from packages.aftermath.scenarios import (
    CounterfactualAssumption,
    Intervention,
    ParameterBound,
    ScenarioEngine,
    ScenarioSpec,
)


def _linear_flow_simulator(
    params: dict[str, float],
    horizon_steps: int,
    seed: int,
) -> dict[str, float]:
    """Deterministic toy simulator for household goods recovery."""
    supply = params["supply_rate"]
    recovery = params["recovery_rate"]
    recovered = supply * recovery * horizon_steps
    landfill = supply * (1.0 - recovery) * horizon_steps
    return {
        "recovered_units": recovered,
        "landfill_units": landfill,
    }


def test_scenario_runs_reproducibly_from_pinned_inputs() -> None:
    engine = ScenarioEngine()
    spec = ScenarioSpec(
        scenario_id="scn-baseline",
        name="Baseline",
        model_id="goods-recovery-v1",
        model_version="1.0.0",
        baseline_inputs={"supply_rate": 100.0, "recovery_rate": 0.25},
        seed=42,
        horizon_steps=10,
    )

    run1 = engine.run_scenario(spec, _linear_flow_simulator)
    run2 = engine.run_scenario(spec, _linear_flow_simulator)

    assert run1.input_digest == run2.input_digest
    assert run1.outputs == run2.outputs
    assert run1.outputs["recovered_units"] == 250.0
    assert run1.outputs["landfill_units"] == 750.0


def test_intervention_and_counterfactual_assumptions_applied() -> None:
    engine = ScenarioEngine()
    assumption = CounterfactualAssumption(
        assumption_id="asm-1",
        description="Curbside pickup increases recovery rate",
        target_parameter="recovery_rate",
        baseline_value=0.25,
        assumed_value=0.45,
        rationale="Pilot data from comparable neighborhoods",
    )
    intervention = Intervention(
        intervention_id="int-curbside",
        name="Curbside Pickup",
        counterfactual_assumptions=[assumption],
        parameter_overrides={"supply_rate": 110.0},
    )
    spec = ScenarioSpec(
        scenario_id="scn-curbside",
        name="Curbside Intervention",
        model_id="goods-recovery-v1",
        model_version="1.0.0",
        baseline_inputs={"supply_rate": 100.0, "recovery_rate": 0.25},
        interventions=[intervention],
        seed=42,
        horizon_steps=10,
    )

    result = engine.run_scenario(spec, _linear_flow_simulator)

    assert result.effective_parameters["recovery_rate"] == 0.45
    assert result.effective_parameters["supply_rate"] == 110.0
    assert len(result.assumptions_applied) == 1
    assert result.outputs["recovered_units"] == 495.0


def test_compare_scenarios_returns_deltas_and_assumptions() -> None:
    engine = ScenarioEngine()
    baseline_spec = ScenarioSpec(
        scenario_id="scn-base",
        name="Baseline",
        model_id="goods-recovery-v1",
        model_version="1.0.0",
        baseline_inputs={"supply_rate": 100.0, "recovery_rate": 0.20},
        horizon_steps=10,
    )
    candidate_spec = ScenarioSpec(
        scenario_id="scn-dropoff",
        name="Dropoff Hubs",
        model_id="goods-recovery-v1",
        model_version="1.0.0",
        baseline_inputs={"supply_rate": 100.0, "recovery_rate": 0.20},
        interventions=[
            Intervention(
                intervention_id="int-dropoff",
                name="Dropoff Hubs",
                counterfactual_assumptions=[
                    CounterfactualAssumption(
                        assumption_id="asm-dropoff",
                        description="Dropoff hubs raise recovery to 0.30",
                        target_parameter="recovery_rate",
                        baseline_value=0.20,
                        assumed_value=0.30,
                    )
                ],
            )
        ],
        horizon_steps=10,
    )

    base_res = engine.run_scenario(baseline_spec, _linear_flow_simulator)
    cand_res = engine.run_scenario(candidate_spec, _linear_flow_simulator)
    comparison = engine.compare(base_res, cand_res)

    assert comparison.baseline_scenario_id == "scn-base"
    assert comparison.compared_scenario_id == "scn-dropoff"
    assert len(comparison.explicit_assumptions) == 1
    deltas_by_metric = {d.metric: d for d in comparison.deltas}
    assert deltas_by_metric["recovered_units"].absolute_delta == 100.0
    assert deltas_by_metric["recovered_units"].relative_delta == 0.5
    assert deltas_by_metric["landfill_units"].absolute_delta == -100.0


def test_outputs_are_labelled_scenarios_unless_forecast_validated() -> None:
    import pytest

    engine = ScenarioEngine()
    unvalidated_spec = ScenarioSpec(
        scenario_id="scn-unvalidated",
        name="Unvalidated What-If",
        model_id="goods-recovery-v1",
        model_version="1.0.0",
        model_type="system_dynamics",
        baseline_inputs={"supply_rate": 100.0, "recovery_rate": 0.3},
        parameter_bounds={"recovery_rate": ParameterBound(min_value=0.0, max_value=1.0)},
        horizon_steps=5,
        validated_forecasting_criteria_met=False,
    )
    res_unvalidated = engine.run_scenario(unvalidated_spec, _linear_flow_simulator)
    assert res_unvalidated.output_label == "scenario"
    assert res_unvalidated.is_forecast is False
    assert res_unvalidated.model_type == "system_dynamics"

    validated_spec = unvalidated_spec.model_copy(
        update={"scenario_id": "scn-validated", "validated_forecasting_criteria_met": True}
    )
    res_validated = engine.run_scenario(validated_spec, _linear_flow_simulator)
    assert res_validated.output_label == "forecast"
    assert res_validated.is_forecast is True

    out_of_bounds_spec = unvalidated_spec.model_copy(
        update={"baseline_inputs": {"supply_rate": 100.0, "recovery_rate": 1.5}}
    )
    with pytest.raises(ValueError, match="exceeds max_value"):
        engine.run_scenario(out_of_bounds_spec, _linear_flow_simulator)

    over_horizon_spec = unvalidated_spec.model_copy(
        update={"horizon_steps": 400, "max_horizon_steps": 365}
    )
    with pytest.raises(ValueError, match="exceeds max_horizon_steps"):
        engine.run_scenario(over_horizon_spec, _linear_flow_simulator)
