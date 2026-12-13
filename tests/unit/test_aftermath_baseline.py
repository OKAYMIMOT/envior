"""Unit tests for AFTERMATH PR 6.2 baseline system representation."""

import pytest

from packages.aftermath import (
    BaselineSystemModel,
    BoundaryCondition,
    FeedbackLoop,
    HistoricalSummary,
    SystemConstraint,
    SystemEntity,
    SystemFlow,
    SystemVariable,
    VariableProvenance,
)


def _build_sample_model() -> BaselineSystemModel:
    return BaselineSystemModel(
        model_id="inventory-baseline-v1",
        name="Warehouse Inventory Baseline",
        entities=[
            SystemEntity(
                entity_id="warehouse",
                name="Central Warehouse",
                kind="stock",
                initial_state={
                    "units": SystemVariable(
                        name="units",
                        value=100.0,
                        unit="items",
                        provenance=VariableProvenance.OBSERVED,
                        description="Opening inventory count",
                    )
                },
            ),
            SystemEntity(
                entity_id="retail",
                name="Retail Store",
                kind="stock",
                initial_state={
                    "units": SystemVariable(
                        name="units",
                        value=20.0,
                        unit="items",
                        provenance=VariableProvenance.OBSERVED,
                    )
                },
            ),
        ],
        flows=[
            SystemFlow(
                flow_id="ship_to_retail",
                source="warehouse",
                target="retail",
                variable_name="units",
                rate=10.0,
                provenance=VariableProvenance.OBSERVED,
            ),
            SystemFlow(
                flow_id="retail_demand",
                source="retail",
                target="external",
                variable_name="units",
                rate=5.0,
                provenance=VariableProvenance.ASSUMED,
            ),
        ],
        constraints=[
            SystemConstraint(
                constraint_id="non_negative_warehouse",
                entity_id="warehouse",
                variable_name="units",
                min_value=0.0,
            ),
            SystemConstraint(
                constraint_id="retail_capacity",
                entity_id="retail",
                variable_name="units",
                min_value=0.0,
                max_value=50.0,
            ),
        ],
        feedback_loops=[
            FeedbackLoop(
                loop_id="reorder_dampening",
                source_entity="retail",
                source_variable="units",
                target_flow_id="ship_to_retail",
                gain=-0.1,
                provenance=VariableProvenance.ASSUMED,
            )
        ],
        boundary_conditions=[
            BoundaryCondition(
                condition_id="market_regime",
                description="Stable external demand",
                fixed_inputs={
                    "demand_cap": SystemVariable(
                        name="demand_cap",
                        value=5.0,
                        unit="items/step",
                        provenance=VariableProvenance.ASSUMED,
                    )
                },
            )
        ],
    )


def test_variable_provenance_summary_separates_observed_and_assumed() -> None:
    model = _build_sample_model()
    summary = model.variable_provenance_summary()
    assert "warehouse.units" in summary["observed"]
    assert "retail.units" in summary["observed"]
    assert "flow:ship_to_retail" in summary["observed"]
    assert "flow:retail_demand" in summary["assumed"]
    assert "feedback:reorder_dampening" in summary["assumed"]
    assert "boundary:market_regime.demand_cap" in summary["assumed"]


def test_simulate_applies_flows_feedback_and_constraints() -> None:
    model = _build_sample_model()
    history = model.simulate(steps=2)
    assert len(history) == 3
    # Step 0: warehouse=100, retail=20
    assert history[0]["warehouse"]["units"] == pytest.approx(100.0)
    assert history[0]["retail"]["units"] == pytest.approx(20.0)
    # Step 1: ship_to_retail = 10 + (-0.1 * 20) = 8; warehouse=92, retail=20+8-5=23
    assert history[1]["warehouse"]["units"] == pytest.approx(92.0)
    assert history[1]["retail"]["units"] == pytest.approx(23.0)
    # Step 2: ship_to_retail = 10 + (-0.1 * 23) = 7.7; warehouse=84.3, retail=23+7.7-5=25.7
    assert history[2]["warehouse"]["units"] == pytest.approx(84.3)
    assert history[2]["retail"]["units"] == pytest.approx(25.7)


def test_verify_historical_summaries_within_tolerance() -> None:
    model = _build_sample_model()
    summaries = [
        HistoricalSummary(
            step=1, entity_id="warehouse", variable_name="units", observed_value=92.5
        ),
        HistoricalSummary(
            step=2, entity_id="retail", variable_name="units", observed_value=25.5
        ),
    ]
    result = model.verify_historical_summaries(summaries, tolerance=1.0)
    assert result.passed is True
    assert result.max_abs_error == pytest.approx(0.5)
    assert len(result.comparisons) == 2

    strict_result = model.verify_historical_summaries(summaries, tolerance=0.1)
    assert strict_result.passed is False
    assert strict_result.max_abs_error == pytest.approx(0.5)


def test_invalid_inputs_raise_value_or_key_errors() -> None:
    model = _build_sample_model()
    with pytest.raises(ValueError, match="steps must be non-negative"):
        model.simulate(-1)
    with pytest.raises(ValueError, match="tolerance must be non-negative"):
        model.verify_historical_summaries([], tolerance=-0.1)
    with pytest.raises(KeyError, match="Missing simulated variable"):
        model.verify_historical_summaries(
            [
                HistoricalSummary(
                    step=0, entity_id="warehouse", variable_name="missing", observed_value=0.0
                )
            ],
            tolerance=0.1,
        )
