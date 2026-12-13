"""PR 19.8 — Consequence Simulator UI models and service.

Supports scenario controls, assumptions, sensitivity, uncertainty bands,
and calibration status without implying predictive validity without evidence.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class CalibrationStatus(str, Enum):
    UNCALIBRATED = "uncalibrated"
    PARTIALLY_CALIBRATED = "partially_calibrated"
    CALIBRATED = "calibrated"
    STALE = "stale"


class ScenarioControl(BaseModel):
    parameter_name: str
    current_value: float
    min_value: float
    max_value: float
    step: float = 1.0
    unit: str = ""


class AssumptionItem(BaseModel):
    assumption_id: str
    statement: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_refs: List[str] = Field(default_factory=list)
    is_validated: bool = False


class SensitivityEntry(BaseModel):
    parameter_name: str
    impact_score: float = Field(ge=0.0, le=1.0)
    direction: str = "positive"
    elasticity: float = 0.0


class UncertaintyBand(BaseModel):
    metric_name: str
    lower_bound: float
    median: float
    upper_bound: float
    confidence_level: float = Field(default=0.90, ge=0.0, le=1.0)
    is_predictive: bool = False


class ConsequenceScenario(BaseModel):
    scenario_id: str
    title: str
    description: str = ""
    controls: List[ScenarioControl] = Field(default_factory=list)
    assumptions: List[AssumptionItem] = Field(default_factory=list)
    sensitivity: List[SensitivityEntry] = Field(default_factory=list)
    uncertainty_bands: List[UncertaintyBand] = Field(default_factory=list)
    calibration_status: CalibrationStatus = CalibrationStatus.UNCALIBRATED
    evidence_count: int = 0
    caveat: str = "Scenario is exploratory; not predictive without calibrated evidence."
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SimulationComparison(BaseModel):
    baseline_id: str
    alternative_id: str
    delta_summary: Dict[str, float] = Field(default_factory=dict)
    caveat: str


class ConsequenceSimulatorService:
    """In-memory service for managing Consequence Simulator scenarios."""

    def __init__(self) -> None:
        self._scenarios: Dict[str, ConsequenceScenario] = {}

    def create_scenario(self, scenario: ConsequenceScenario) -> ConsequenceScenario:
        """Register a scenario, enforcing non-predictive guardrails when uncalibrated."""
        has_evidence = scenario.evidence_count > 0 and scenario.calibration_status in {
            CalibrationStatus.CALIBRATED,
            CalibrationStatus.PARTIALLY_CALIBRATED,
        }
        updated_bands = [
            band.model_copy(update={"is_predictive": band.is_predictive and has_evidence})
            for band in scenario.uncertainty_bands
        ]
        caveat = scenario.caveat
        if not has_evidence:
            caveat = (
                "Scenario is uncalibrated or lacks supporting evidence; "
                "outputs are exploratory and not predictive."
            )
        stored = scenario.model_copy(
            update={"uncertainty_bands": updated_bands, "caveat": caveat}
        )
        self._scenarios[stored.scenario_id] = stored
        return stored

    def get_scenario(self, scenario_id: str) -> Optional[ConsequenceScenario]:
        return self._scenarios.get(scenario_id)

    def list_scenarios(self) -> List[ConsequenceScenario]:
        return list(self._scenarios.values())

    def update_control(
        self, scenario_id: str, parameter_name: str, new_value: float
    ) -> ConsequenceScenario:
        """Update a scenario control within bounds and return the updated scenario."""
        scenario = self._scenarios.get(scenario_id)
        if scenario is None:
            raise KeyError(f"Scenario not found: {scenario_id}")

        updated_controls: List[ScenarioControl] = []
        found = False
        for ctrl in scenario.controls:
            if ctrl.parameter_name == parameter_name:
                clamped = max(ctrl.min_value, min(ctrl.max_value, new_value))
                updated_controls.append(ctrl.model_copy(update={"current_value": clamped}))
                found = True
            else:
                updated_controls.append(ctrl)

        if not found:
            raise KeyError(f"Control not found: {parameter_name}")

        updated = scenario.model_copy(update={"controls": updated_controls})
        self._scenarios[scenario_id] = updated
        return updated

    def compare_scenarios(
        self, baseline_id: str, alternative_id: str
    ) -> SimulationComparison:
        """Compare median uncertainty bands between two scenarios."""
        baseline = self._scenarios.get(baseline_id)
        alternative = self._scenarios.get(alternative_id)
        if baseline is None or alternative is None:
            raise KeyError("Both baseline and alternative scenarios must exist.")

        base_map = {b.metric_name: b.median for b in baseline.uncertainty_bands}
        alt_map = {b.metric_name: b.median for b in alternative.uncertainty_bands}
        deltas = {
            metric: round(alt_map[metric] - base_map[metric], 4)
            for metric in base_map
            if metric in alt_map
        }
        caveat = (
            "Comparison reflects scenario assumptions; "
            f"baseline={baseline.calibration_status.value}, "
            f"alternative={alternative.calibration_status.value}."
        )
        return SimulationComparison(
            baseline_id=baseline_id,
            alternative_id=alternative_id,
            delta_summary=deltas,
            caveat=caveat,
        )
