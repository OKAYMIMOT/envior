"""AFTERMATH PR 6.2: Baseline system representation."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class VariableProvenance(str, Enum):
    """Whether a variable is directly observed or assumed."""

    OBSERVED = "observed"
    ASSUMED = "assumed"


class SystemVariable(BaseModel):
    """A named state or boundary variable with explicit provenance."""

    name: str
    value: float
    unit: str = ""
    provenance: VariableProvenance
    description: str = ""


class SystemEntity(BaseModel):
    """An entity in the baseline system with initial state variables."""

    entity_id: str
    name: str
    kind: str
    initial_state: dict[str, SystemVariable] = Field(default_factory=dict)


class SystemFlow(BaseModel):
    """A directed flow between entities (or 'external') affecting a state variable."""

    flow_id: str
    source: str
    target: str
    variable_name: str
    rate: float
    provenance: VariableProvenance = VariableProvenance.ASSUMED


class SystemConstraint(BaseModel):
    """A bound constraint on an entity's state variable."""

    constraint_id: str
    entity_id: str
    variable_name: str
    min_value: float | None = None
    max_value: float | None = None


class FeedbackLoop(BaseModel):
    """A feedback link adjusting a flow rate based on an entity's state variable."""

    loop_id: str
    source_entity: str
    source_variable: str
    target_flow_id: str
    gain: float
    provenance: VariableProvenance = VariableProvenance.ASSUMED


class BoundaryCondition(BaseModel):
    """External boundary conditions and fixed inputs for the system."""

    condition_id: str
    description: str
    fixed_inputs: dict[str, SystemVariable] = Field(default_factory=dict)


class HistoricalSummary(BaseModel):
    """A known historical summary observation at a specific simulation step."""

    step: int = Field(ge=0)
    entity_id: str
    variable_name: str
    observed_value: float


class ToleranceCheckResult(BaseModel):
    """Result of verifying baseline simulation against historical summaries."""

    passed: bool
    tolerance: float
    max_abs_error: float
    comparisons: list[dict[str, Any]] = Field(default_factory=list)


class BaselineSystemModel(BaseModel):
    """Baseline system representation with deterministic simulation and verification."""

    model_id: str
    name: str
    entities: list[SystemEntity]
    flows: list[SystemFlow] = Field(default_factory=list)
    constraints: list[SystemConstraint] = Field(default_factory=list)
    feedback_loops: list[FeedbackLoop] = Field(default_factory=list)
    boundary_conditions: list[BoundaryCondition] = Field(default_factory=list)

    def variable_provenance_summary(self) -> dict[str, list[str]]:
        """Return observed vs assumed variable identifiers across the model."""
        observed: list[str] = []
        assumed: list[str] = []

        def _record(label: str, prov: VariableProvenance) -> None:
            if prov == VariableProvenance.OBSERVED:
                observed.append(label)
            else:
                assumed.append(label)

        for entity in self.entities:
            for var_name, var in entity.initial_state.items():
                _record(f"{entity.entity_id}.{var_name}", var.provenance)

        for flow in self.flows:
            _record(f"flow:{flow.flow_id}", flow.provenance)

        for loop in self.feedback_loops:
            _record(f"feedback:{loop.loop_id}", loop.provenance)

        for bc in self.boundary_conditions:
            for var_name, var in bc.fixed_inputs.items():
                _record(f"boundary:{bc.condition_id}.{var_name}", var.provenance)

        return {"observed": observed, "assumed": assumed}

    def simulate(self, steps: int) -> list[dict[str, dict[str, float]]]:
        """Run deterministic step-by-step simulation and return state history."""
        if steps < 0:
            raise ValueError("steps must be non-negative")

        state: dict[str, dict[str, float]] = {
            entity.entity_id: {k: v.value for k, v in entity.initial_state.items()}
            for entity in self.entities
        }
        history: list[dict[str, dict[str, float]]] = [
            {eid: dict(vars_) for eid, vars_ in state.items()}
        ]

        for _ in range(steps):
            next_state = {eid: dict(vars_) for eid, vars_ in state.items()}

            # Compute effective flow rates including feedback loops
            flow_rates: dict[str, float] = {f.flow_id: f.rate for f in self.flows}
            for loop in self.feedback_loops:
                if loop.target_flow_id in flow_rates and loop.source_entity in state:
                    src_val = state[loop.source_entity].get(loop.source_variable, 0.0)
                    flow_rates[loop.target_flow_id] += loop.gain * src_val

            # Apply flows
            for flow in self.flows:
                amount = flow_rates[flow.flow_id]
                if flow.source != "external" and flow.source in next_state:
                    next_state[flow.source][flow.variable_name] = (
                        next_state[flow.source].get(flow.variable_name, 0.0) - amount
                    )
                if flow.target != "external" and flow.target in next_state:
                    next_state[flow.target][flow.variable_name] = (
                        next_state[flow.target].get(flow.variable_name, 0.0) + amount
                    )

            # Enforce constraints
            for constraint in self.constraints:
                if constraint.entity_id in next_state:
                    val = next_state[constraint.entity_id].get(constraint.variable_name)
                    if val is not None:
                        if constraint.min_value is not None and val < constraint.min_value:
                            val = constraint.min_value
                        if constraint.max_value is not None and val > constraint.max_value:
                            val = constraint.max_value
                        next_state[constraint.entity_id][constraint.variable_name] = val

            state = next_state
            history.append({eid: dict(vars_) for eid, vars_ in state.items()})

        return history

    def verify_historical_summaries(
        self, summaries: list[HistoricalSummary], tolerance: float
    ) -> ToleranceCheckResult:
        """Verify that baseline simulation reproduces historical summaries within tolerance."""
        if tolerance < 0:
            raise ValueError("tolerance must be non-negative")
        if not summaries:
            return ToleranceCheckResult(
                passed=True, tolerance=tolerance, max_abs_error=0.0, comparisons=[]
            )

        max_step = max(s.step for s in summaries)
        history = self.simulate(max_step)

        comparisons: list[dict[str, Any]] = []
        max_abs_error = 0.0
        all_passed = True

        for summary in summaries:
            sim_val = history[summary.step].get(summary.entity_id, {}).get(
                summary.variable_name
            )
            if sim_val is None:
                raise KeyError(
                    f"Missing simulated variable {summary.entity_id}.{summary.variable_name}"
                )
            abs_error = abs(sim_val - summary.observed_value)
            within = abs_error <= tolerance
            max_abs_error = max(max_abs_error, abs_error)
            if not within:
                all_passed = False
            comparisons.append(
                {
                    "step": summary.step,
                    "entity_id": summary.entity_id,
                    "variable_name": summary.variable_name,
                    "observed": summary.observed_value,
                    "simulated": sim_val,
                    "abs_error": abs_error,
                    "within_tolerance": within,
                }
            )

        return ToleranceCheckResult(
            passed=all_passed,
            tolerance=tolerance,
            max_abs_error=max_abs_error,
            comparisons=comparisons,
        )
