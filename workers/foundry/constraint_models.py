"""Pydantic models and enums for the Foundry deterministic constraint solver."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ViolationSeverity(StrEnum):
    BLOCKING = "blocking"
    ADAPTABLE = "adaptable"
    WARNING = "warning"


class SolverOutcome(StrEnum):
    FEASIBLE = "feasible"
    FEASIBLE_WITH_ADAPTERS = "feasible_with_adapters"
    INFEASIBLE = "infeasible"


class CandidateResolution(BaseModel):
    """Actionable resolution candidate for a constraint conflict."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=512)
    target_components: list[str] = Field(default_factory=list)
    estimated_cost: float = Field(default=1.0, ge=0.0)
    automatable: bool = False


class ConstraintViolation(BaseModel):
    """Structured explanation of a constraint conflict or adaptation need."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=96)
    dimension: str = Field(min_length=1, max_length=64)
    severity: ViolationSeverity
    components: list[str] = Field(default_factory=list)
    summary: str = Field(min_length=1, max_length=256)
    explanation: str = Field(min_length=1, max_length=1024)
    evidence: dict[str, Any] = Field(default_factory=dict)
    resolutions: list[CandidateResolution] = Field(default_factory=list)


class AdapterPlanItem(BaseModel):
    """Adapter feasibility and cost estimate for an adaptable mismatch."""

    model_config = ConfigDict(extra="forbid")

    adapter_id: str = Field(min_length=1, max_length=160)
    dimension: str = Field(min_length=1, max_length=64)
    source: str
    target: str
    components: list[str] = Field(default_factory=list)
    feasible: bool = True
    complexity: str = Field(default="medium")
    estimated_cost: float = Field(default=2.0, ge=0.0)
    rationale: str = Field(default="")


class TargetConstraints(BaseModel):
    """Target stack, policy, security, resource, and adapter constraints."""

    model_config = ConfigDict(extra="allow")

    language: str = "python"
    runtime: str = "python3.12"
    framework: str = ""
    database: str = ""
    api_style: str = ""
    event_bus: str = ""
    auth_model: str = ""
    dependencies: dict[str, str] = Field(default_factory=dict)
    existing_tables: list[str] = Field(default_factory=list)

    # License policy
    license_policy: str = "permissive_only"  # permissive_only | allow_weak_copyleft | open
    allowed_licenses: list[str] = Field(default_factory=list)
    blocked_licenses: list[str] = Field(default_factory=list)

    # Security & permissions
    allowed_permissions: list[str] = Field(default_factory=list)
    forbidden_permissions: list[str] = Field(
        default_factory=lambda: ["host:shell", "docker:socket", "cloud:admin"]
    )
    disallowed_services: list[str] = Field(default_factory=list)
    disallowed_data_access: list[str] = Field(default_factory=list)
    airgapped: bool = False
    max_critical_findings: int = Field(default=0, ge=0)
    max_high_findings: int | None = Field(default=None, ge=0)
    strict_auth: bool = False

    # Resource & deployment
    deployment_target: str = "container"  # container | serverless | edge | kubernetes | vm
    require_non_root: bool = True
    gpu_available: bool = False
    stateful_allowed: bool = True
    max_memory_mb: int | None = Field(default=None, ge=1)
    max_cpu_cores: float | None = Field(default=None, gt=0.0)
    max_latency_ms_p95: float | None = Field(default=None, gt=0.0)
    max_monthly_cost_usd: float | None = Field(default=None, ge=0.0)

    # Adapter feasibility & budget
    allow_adapters: bool = True
    max_adapters: int | None = Field(default=None, ge=0)
    max_adapter_cost: float | None = Field(default=None, ge=0.0)


class SolverResult(BaseModel):
    """Deterministic result of solving constraints for a component combination."""

    model_config = ConfigDict(extra="forbid")

    feasible: bool
    outcome: SolverOutcome
    selected_components: list[str] = Field(default_factory=list)
    violations: list[ConstraintViolation] = Field(default_factory=list)
    blocking_violations: list[ConstraintViolation] = Field(default_factory=list)
    adapters: list[AdapterPlanItem] = Field(default_factory=list)
    total_adapter_cost: float = Field(default=0.0, ge=0.0)
    resource_summary: dict[str, Any] = Field(default_factory=dict)
    resolutions: list[CandidateResolution] = Field(default_factory=list)
    dimension_status: dict[str, str] = Field(default_factory=dict)
    determinism_hash: str = ""
