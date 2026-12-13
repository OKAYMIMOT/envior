"""Structured mechanism representation for cross-domain discovery (PR 5.1)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ConstraintType(str, Enum):
    """Classification of a system constraint."""

    HARD = "hard"
    SOFT = "soft"
    PHYSICAL = "physical"
    REGULATORY = "regulatory"
    RESOURCE = "resource"
    INFORMATIONAL = "informational"


class FeedbackPolarity(str, Enum):
    """Polarity of a feedback loop in system dynamics."""

    REINFORCING = "reinforcing"
    BALANCING = "balancing"


class IncentiveType(str, Enum):
    """Classification of actor incentives."""

    MONETARY = "monetary"
    REPUTATIONAL = "reputational"
    OPERATIONAL = "operational"
    PENALTY = "penalty"
    INTRINSIC = "intrinsic"


class ProcessStep(BaseModel):
    """A discrete or continuous process step within a mechanism."""

    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    actors: list[str] = Field(default_factory=list)
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    postconditions: list[str] = Field(default_factory=list)


class Constraint(BaseModel):
    """A boundary or operational constraint governing the mechanism."""

    model_config = ConfigDict(extra="forbid")

    constraint_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    constraint_type: ConstraintType
    rule: str = Field(..., min_length=1)
    scope: str = Field(default="system")


class FeedbackLoop(BaseModel):
    """A reinforcing or balancing feedback loop."""

    model_config = ConfigDict(extra="forbid")

    loop_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    polarity: FeedbackPolarity
    variables: list[str] = Field(..., min_length=2)
    delay_description: str | None = None
    description: str = Field(..., min_length=1)


class Incentive(BaseModel):
    """An incentive shaping actor behavior within the mechanism."""

    model_config = ConfigDict(extra="forbid")

    incentive_id: str = Field(..., min_length=1)
    actor: str = Field(..., min_length=1)
    incentive_type: IncentiveType
    target_behavior: str = Field(..., min_length=1)
    strength: str = Field(default="medium")
    misalignment_risk: str | None = None


class ResourceFlow(BaseModel):
    """A flow of material, energy, capital, or information."""

    model_config = ConfigDict(extra="forbid")

    flow_id: str = Field(..., min_length=1)
    resource_name: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    sink: str = Field(..., min_length=1)
    rate_or_unit: str = Field(..., min_length=1)
    is_conserved: bool = True
    bottleneck_risk: str | None = None


class SystemDynamic(BaseModel):
    """Stock-and-flow or state evolution dynamics."""

    model_config = ConfigDict(extra="forbid")

    dynamic_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    stock_or_state: str = Field(..., min_length=1)
    inflows: list[str] = Field(default_factory=list)
    outflows: list[str] = Field(default_factory=list)
    equilibrium_behavior: str = Field(..., min_length=1)
    non_linearities: list[str] = Field(default_factory=list)


class MechanismRepresentation(BaseModel):
    """Canonical structured representation of a cross-domain mechanism."""

    model_config = ConfigDict(extra="forbid")

    mechanism_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    processes: list[ProcessStep] = Field(..., min_length=1)
    constraints: list[Constraint] = Field(default_factory=list)
    feedback_loops: list[FeedbackLoop] = Field(default_factory=list)
    incentives: list[Incentive] = Field(default_factory=list)
    resource_flows: list[ResourceFlow] = Field(default_factory=list)
    system_dynamics: list[SystemDynamic] = Field(default_factory=list)
    boundary_conditions: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("domain")
    @classmethod
    def _normalize_domain(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("domain must not be empty")
        return normalized

    def structural_signature(self) -> dict[str, Any]:
        """Return a domain-agnostic structural summary for cross-domain comparison."""
        return {
            "mechanism_id": self.mechanism_id,
            "domain": self.domain,
            "process_count": len(self.processes),
            "constraint_types": sorted({c.constraint_type.value for c in self.constraints}),
            "feedback_polarities": sorted({f.polarity.value for f in self.feedback_loops}),
            "incentive_types": sorted({i.incentive_type.value for i in self.incentives}),
            "resource_flow_count": len(self.resource_flows),
            "system_dynamic_count": len(self.system_dynamics),
        }
