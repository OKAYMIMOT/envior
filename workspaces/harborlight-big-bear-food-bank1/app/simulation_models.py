"""Pydantic models for PR QA-43 — Complete Big Bear Pantry-Day Simulation."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class SimulationStepStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


class SimulationAssertion(BaseModel):
    """Single verifiable assertion checked during or after the simulation."""

    assertion_id: str
    category: str  # "database" | "inventory" | "audit" | "resilience" | "workflow"
    description: str
    passed: bool
    expected: str
    actual: str


class SimulationStepResult(BaseModel):
    """Execution record for one of the 28 Pantry-Day simulation steps."""

    step_number: int
    name: str
    domain: str
    status: SimulationStepStatus
    summary: str
    evidence: Dict[str, Any] = Field(default_factory=dict)
    duration_ms: float = 0.0
    executed_at: datetime


class SimulationRunRequest(BaseModel):
    """Optional configuration parameters for a synthetic pantry-day simulation."""

    pantry_name: str = "Big Bear Community Food Bank (Synthetic)"
    admin_actor: str = "admin-bigbear-01"
    staff_actor: str = "staff-intake-01"
    volunteer_actor: str = "vol-dist-01"
    simulate_comm_failure: bool = True
    simulate_ai_outage: bool = True
    include_backup_recovery: bool = True


class SimulationRunReport(BaseModel):
    """Complete result of a 28-step Big Bear Pantry-Day Simulation run."""

    run_id: str
    pantry_name: str
    started_at: datetime
    completed_at: datetime
    overall_status: SimulationStepStatus
    total_steps: int
    passed_steps: int
    failed_steps: int
    steps: List[SimulationStepResult] = Field(default_factory=list)
    assertions: List[SimulationAssertion] = Field(default_factory=list)
    all_assertions_passed: bool = False
    metrics: Dict[str, Any] = Field(default_factory=dict)
    audit_trail_count: int = 0
    backup_verified: bool = False
    recovery_verified: bool = False


class SimulationRunSummary(BaseModel):
    """Lightweight summary of a simulation run for list endpoints."""

    run_id: str
    pantry_name: str
    started_at: datetime
    completed_at: datetime
    overall_status: SimulationStepStatus
    passed_steps: int
    total_steps: int
    all_assertions_passed: bool
    backup_verified: bool
    recovery_verified: bool
