"""Simulation methodology definitions and model registry for AFTERMATH (PR 6.1)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class SimulationModelType(StrEnum):
    """Supported simulation and modeling methodologies."""

    DISCRETE_EVENT = "discrete_event"
    AGENT_BASED = "agent_based"
    SYSTEM_DYNAMICS = "system_dynamics"
    GRAPH_NETWORK = "graph_network"
    STATISTICAL_FORECASTING = "statistical_forecasting"
    OPTIMIZATION = "optimization"


class ProblemStructure(BaseModel):
    """Structural characteristics of a bounded system problem."""

    has_discrete_queues_or_events: bool = False
    has_heterogeneous_agents: bool = False
    has_continuous_feedback_loops: bool = False
    has_network_topology: bool = False
    is_time_series_extrapolation: bool = False
    has_objective_and_constraints: bool = False
    description: str = ""


class SimulationModelEntry(BaseModel):
    """Registry entry describing a simulation model and its known limitations."""

    model_id: str
    name: str
    model_type: SimulationModelType
    version: str = "1.0.0"
    strengths: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(min_length=1)
    applicable_structures: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("limitations")
    @classmethod
    def _validate_limitations(cls, value: list[str]) -> list[str]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("Each model entry must record at least one non-empty limitation.")
        return value


class ModelSelectionResult(BaseModel):
    """Result of selecting a simulation methodology for a problem structure."""

    selected_model: SimulationModelEntry
    rationale: str
    recorded_limitations: list[str]
    problem_structure: ProblemStructure

    @field_validator("rationale")
    @classmethod
    def _validate_rationale(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Model selection rationale must be non-empty.")
        return value


def _default_entries() -> list[SimulationModelEntry]:
    """Return canonical registry entries for all six simulation methodologies."""
    return [
        SimulationModelEntry(
            model_id="des-core-v1",
            name="Discrete-Event Simulation",
            model_type=SimulationModelType.DISCRETE_EVENT,
            strengths=[
                "Models queues, resource contention, and event-driven state transitions.",
            ],
            limitations=[
                "Assumes well-defined event boundaries and arrival/service distributions.",
                "Does not capture emergent micro-level agent adaptation.",
            ],
            applicable_structures=["discrete_queues_or_events"],
        ),
        SimulationModelEntry(
            model_id="abm-core-v1",
            name="Agent-Based Modeling",
            model_type=SimulationModelType.AGENT_BASED,
            strengths=[
                "Captures heterogeneous autonomous agents and emergent behavior.",
            ],
            limitations=[
                "Sensitive to behavioral rule assumptions and initial conditions.",
                "Higher computational cost and harder parameter calibration.",
            ],
            applicable_structures=["heterogeneous_agents"],
        ),
        SimulationModelEntry(
            model_id="sd-core-v1",
            name="System Dynamics",
            model_type=SimulationModelType.SYSTEM_DYNAMICS,
            strengths=[
                "Models aggregate stocks, flows, delays, and feedback loops.",
            ],
            limitations=[
                "Aggregates away individual heterogeneity and spatial detail.",
                "Sensitive to assumed functional forms of feedback relationships.",
            ],
            applicable_structures=["continuous_feedback_loops"],
        ),
        SimulationModelEntry(
            model_id="graph-core-v1",
            name="Graph / Network Simulation",
            model_type=SimulationModelType.GRAPH_NETWORK,
            strengths=[
                "Models cascading failures, routing, and structural connectivity.",
            ],
            limitations=[
                "Depends on accurate topology; static graphs miss dynamic rewiring.",
            ],
            applicable_structures=["network_topology"],
        ),
        SimulationModelEntry(
            model_id="forecast-core-v1",
            name="Statistical Forecasting",
            model_type=SimulationModelType.STATISTICAL_FORECASTING,
            strengths=[
                "Extrapolates historical time-series patterns with uncertainty intervals.",
            ],
            limitations=[
                "Assumes stationarity or stable structural regimes; fails under regime shifts.",
            ],
            applicable_structures=["time_series_extrapolation"],
        ),
        SimulationModelEntry(
            model_id="opt-core-v1",
            name="Mathematical Optimization",
            model_type=SimulationModelType.OPTIMIZATION,
            strengths=[
                "Finds optimal allocations under explicit objectives and constraints.",
            ],
            limitations=[
                "Sensitive to misspecified objective weights or omitted constraints.",
                "Produces brittle solutions if uncertainty is not modeled explicitly.",
            ],
            applicable_structures=["objective_and_constraints"],
        ),
    ]


_STRUCTURE_RULES: list[tuple[str, SimulationModelType, str]] = [
    (
        "has_objective_and_constraints",
        SimulationModelType.OPTIMIZATION,
        "Selected optimization because the problem defines an explicit objective and constraints.",
    ),
    (
        "has_discrete_queues_or_events",
        SimulationModelType.DISCRETE_EVENT,
        (
            "Selected discrete-event simulation because the system is driven by "
            "discrete events and queues."
        ),
    ),
    (
        "has_heterogeneous_agents",
        SimulationModelType.AGENT_BASED,
        (
            "Selected agent-based modeling because the system involves "
            "heterogeneous interacting agents."
        ),
    ),
    (
        "has_continuous_feedback_loops",
        SimulationModelType.SYSTEM_DYNAMICS,
        (
            "Selected system dynamics because the system is governed by continuous "
            "stocks, flows, and feedback loops."
        ),
    ),
    (
        "has_network_topology",
        SimulationModelType.GRAPH_NETWORK,
        (
            "Selected graph/network modeling because system behavior depends on "
            "network topology and connectivity."
        ),
    ),
    (
        "is_time_series_extrapolation",
        SimulationModelType.STATISTICAL_FORECASTING,
        (
            "Selected statistical forecasting because the task is time-series "
            "extrapolation from historical data."
        ),
    ),
]


class SimulationModelRegistry:
    """Registry of simulation methodologies and models with structure-based selection."""

    def __init__(self, *, load_defaults: bool = True) -> None:
        self._entries: dict[str, SimulationModelEntry] = {}
        if load_defaults:
            for entry in _default_entries():
                self.register(entry)

    def register(self, entry: SimulationModelEntry) -> None:
        """Register or update a simulation model entry."""
        self._entries[entry.model_id] = entry

    def get(self, model_id: str) -> SimulationModelEntry:
        """Retrieve a registered model by ID."""
        if model_id not in self._entries:
            raise KeyError(f"Unknown simulation model: {model_id}")
        return self._entries[model_id]

    def list_by_type(self, model_type: SimulationModelType) -> list[SimulationModelEntry]:
        """List all registered models of a given methodology type."""
        return [e for e in self._entries.values() if e.model_type == model_type]

    def list_all(self) -> list[SimulationModelEntry]:
        """List all registered models."""
        return list(self._entries.values())

    def select_for_problem(self, structure: ProblemStructure) -> ModelSelectionResult:
        """Select a simulation methodology and record rationale & limitations."""
        for attr, model_type, rationale in _STRUCTURE_RULES:
            if getattr(structure, attr):
                candidates = self.list_by_type(model_type)
                if not candidates:
                    raise ValueError(
                        f"No registered model available for methodology: {model_type.value}"
                    )
                selected = candidates[0]
                return ModelSelectionResult(
                    selected_model=selected,
                    rationale=rationale,
                    recorded_limitations=list(selected.limitations),
                    problem_structure=structure,
                )
        raise ValueError(
            "ProblemStructure must specify at least one structural characteristic "
            "for model selection."
        )
