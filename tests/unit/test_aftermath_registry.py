"""Unit tests for AFTERMATH simulation methodology and model registry (PR 6.1)."""

import pytest

from packages.aftermath import (
    ProblemStructure,
    SimulationModelEntry,
    SimulationModelRegistry,
    SimulationModelType,
)


def test_registry_loads_all_six_methodologies() -> None:
    registry = SimulationModelRegistry()
    registered_types = {entry.model_type for entry in registry.list_all()}
    assert registered_types == set(SimulationModelType)


def test_model_entry_requires_non_empty_limitations() -> None:
    with pytest.raises(ValueError):
        SimulationModelEntry(
            model_id="bad-model",
            name="Invalid Model",
            model_type=SimulationModelType.DISCRETE_EVENT,
            limitations=[],
        )


@pytest.mark.parametrize(
    ("structure", "expected_type"),
    [
        (ProblemStructure(has_discrete_queues_or_events=True), SimulationModelType.DISCRETE_EVENT),
        (ProblemStructure(has_heterogeneous_agents=True), SimulationModelType.AGENT_BASED),
        (ProblemStructure(has_continuous_feedback_loops=True), SimulationModelType.SYSTEM_DYNAMICS),
        (ProblemStructure(has_network_topology=True), SimulationModelType.GRAPH_NETWORK),
        (
            ProblemStructure(is_time_series_extrapolation=True),
            SimulationModelType.STATISTICAL_FORECASTING,
        ),
        (ProblemStructure(has_objective_and_constraints=True), SimulationModelType.OPTIMIZATION),
    ],
)
def test_select_for_problem_records_rationale_and_limitations(
    structure: ProblemStructure,
    expected_type: SimulationModelType,
) -> None:
    registry = SimulationModelRegistry()
    result = registry.select_for_problem(structure)
    assert result.selected_model.model_type == expected_type
    assert result.rationale.strip()
    assert len(result.recorded_limitations) >= 1
    assert result.recorded_limitations == result.selected_model.limitations


def test_select_for_problem_rejects_empty_structure() -> None:
    registry = SimulationModelRegistry()
    with pytest.raises(ValueError, match="at least one structural characteristic"):
        registry.select_for_problem(ProblemStructure())
