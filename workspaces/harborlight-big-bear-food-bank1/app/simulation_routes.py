"""FastAPI API routes for PR QA-43 — Complete Big Bear Pantry-Day Simulation."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException

from app.simulation_models import (
    SimulationRunReport,
    SimulationRunRequest,
    SimulationRunSummary,
)
from app.simulation_service import pantry_simulation_service

router = APIRouter(prefix="/api/v1/simulation", tags=["pantry-simulation"])


@router.post("/pantry-day/run", response_model=SimulationRunReport)
def run_pantry_day_simulation(
    payload: Optional[SimulationRunRequest] = None,
) -> SimulationRunReport:
    """Execute the complete 28-step Big Bear Pantry-Day Simulation."""
    return pantry_simulation_service.run_pantry_day_simulation(payload)


@router.get("/pantry-day/runs", response_model=List[SimulationRunSummary])
def list_pantry_day_runs() -> List[SimulationRunSummary]:
    """List all completed Pantry-Day simulation runs."""
    return pantry_simulation_service.list_runs()


@router.get("/pantry-day/latest", response_model=SimulationRunReport)
def get_latest_pantry_day_run() -> SimulationRunReport:
    """Return the most recent Pantry-Day simulation run report."""
    latest = pantry_simulation_service.get_latest_run()
    if latest is None:
        raise HTTPException(status_code=404, detail="No simulation runs recorded yet.")
    return latest


@router.get("/pantry-day/runs/{run_id}", response_model=SimulationRunReport)
def get_pantry_day_run(run_id: str) -> SimulationRunReport:
    """Return a specific Pantry-Day simulation run report by run_id."""
    run = pantry_simulation_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Simulation run '{run_id}' not found.")
    return run
