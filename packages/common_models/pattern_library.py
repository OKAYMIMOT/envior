"""Canonical models for the Blueprint and Product-Pattern Library (P3-08)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class PatternCategory(StrEnum):
    """High-level product pattern categories."""

    MULTI_TENANT_ONBOARDING = "multi_tenant_onboarding"
    APPROVAL_WORKFLOW = "approval_workflow"
    INVENTORY_ALLOCATION = "inventory_allocation"
    CASE_MANAGEMENT = "case_management"
    BILLING_SUBSCRIPTION = "billing_subscription"
    AI_AGENT_ORCHESTRATION = "ai_agent_orchestration"
    CUSTOM = "custom"


class VerificationStatus(StrEnum):
    """Project-specific verification state for a pattern instantiation."""

    UNVERIFIED = "unverified"
    PROJECT_VERIFIED = "project_verified"
    FAILED = "failed"


class PatternFieldSpec(BaseModel):
    """Attribute definition for a domain entity inside a product pattern."""

    name: str = Field(..., min_length=1)
    field_type: str = Field(default="str", min_length=1)
    required: bool = True
    description: str = ""


class DomainEntitySpec(BaseModel):
    """Domain entity specification within a product pattern."""

    name: str = Field(..., min_length=1)
    fields: list[PatternFieldSpec] = Field(default_factory=list)
    relationships: list[str] = Field(default_factory=list)
    invariants: list[str] = Field(default_factory=list)
    persistence: str = "postgresql"


class UserJourneyStep(BaseModel):
    """Single step in a user journey."""

    step_number: int = Field(..., ge=1)
    actor: str = Field(..., min_length=1)
    action: str = Field(..., min_length=1)
    expected_outcome: str = Field(..., min_length=1)
    ui_view: str = ""


class UserJourneySpec(BaseModel):
    """End-to-end user journey captured by a product pattern."""

    name: str = Field(..., min_length=1)
    actor: str = Field(..., min_length=1)
    goal: str = Field(..., min_length=1)
    preconditions: list[str] = Field(default_factory=list)
    steps: list[UserJourneyStep] = Field(default_factory=list, min_length=1)
    success_criteria: list[str] = Field(default_factory=list)


class ContractSpec(BaseModel):
    """API or event contract exposed or consumed by a product pattern."""

    name: str = Field(..., min_length=1)
    kind: Literal["http_api", "event", "webhook", "rpc"] = "http_api"
    method_or_topic: str = Field(..., min_length=1)
    path_or_channel: str = Field(..., min_length=1)
    request_schema: dict[str, Any] = Field(default_factory=dict)
    response_schema: dict[str, Any] = Field(default_factory=dict)
    auth_required: bool = True


class UIPatternSpec(BaseModel):
    """UI pattern and view conventions for a product pattern."""

    name: str = Field(..., min_length=1)
    view_type: Literal["dashboard", "wizard", "table", "detail", "kanban", "form"] = "dashboard"
    components: list[str] = Field(default_factory=list, min_length=1)
    accessibility_notes: str = ""
    design_tokens_ref: str = "DESIGN.md"


class PermissionRuleSpec(BaseModel):
    """Authorization rule binding a role to resource actions."""

    role: str = Field(..., min_length=1)
    resource: str = Field(..., min_length=1)
    actions: list[str] = Field(default_factory=list, min_length=1)
    scope: Literal["tenant", "global", "owner"] = "tenant"
    conditions: list[str] = Field(default_factory=list)


class PermissionModelSpec(BaseModel):
    """Security and permission model for a product pattern."""

    auth_strategy: str = Field(default="oidc_jwt", min_length=1)
    tenant_isolation: bool = True
    roles: list[str] = Field(default_factory=list, min_length=1)
    rules: list[PermissionRuleSpec] = Field(default_factory=list, min_length=1)


class WorkflowTransitionSpec(BaseModel):
    """State transition in a workflow state machine."""

    from_state: str = Field(..., min_length=1)
    to_state: str = Field(..., min_length=1)
    trigger: str = Field(..., min_length=1)
    guard_condition: str = ""
    allowed_roles: list[str] = Field(default_factory=list)
    side_effects: list[str] = Field(default_factory=list)


class WorkflowStateMachineSpec(BaseModel):
    """Workflow state machine definition for a product pattern."""

    name: str = Field(..., min_length=1)
    initial_state: str = Field(..., min_length=1)
    terminal_states: list[str] = Field(default_factory=list, min_length=1)
    states: list[str] = Field(default_factory=list, min_length=2)
    transitions: list[WorkflowTransitionSpec] = Field(default_factory=list, min_length=1)


class IntegrationPointSpec(BaseModel):
    """External service or L3-verified ENVIOR capability integration point."""

    name: str = Field(..., min_length=1)
    capability_id: str = Field(..., min_length=1)
    direction: Literal["inbound", "outbound", "bidirectional"] = "outbound"
    protocol: str = "http"
    required: bool = True
    secrets_required: list[str] = Field(default_factory=list)
    fallback_strategy: str = ""


class TestEvidenceSpec(BaseModel):
    """Executable test reference and verification evidence."""

    __test__ = False

    test_id: str = Field(..., min_length=1)
    kind: Literal["unit", "integration", "e2e", "security", "contract"] = "unit"
    description: str = Field(..., min_length=1)
    command_or_ref: str = Field(..., min_length=1)
    passed: bool = False
    evidence_hash: str = ""


class AdaptationPointSpec(BaseModel):
    """Typed configuration and adaptation parameter for a pattern."""

    key: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    param_type: Literal["str", "int", "bool", "list", "enum"] = "str"
    default_value: Any = None
    required: bool = False
    allowed_values: list[Any] = Field(default_factory=list)
    impact_scope: str = "configuration"


class ProjectAssumption(BaseModel):
    """Explicit assumption that must be reviewed before production use in a project."""

    assumption_id: str = Field(default_factory=lambda: f"asm-{uuid4().hex[:8]}")
    category: Literal["domain", "security", "scale", "compliance", "integration", "ui"] = "domain"
    statement: str = Field(..., min_length=1)
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    must_verify_in_project: bool = True
    detected_from: str = "pattern_definition"


class ProductPattern(BaseModel):
    """Complete, versioned, parameterized blueprint and product pattern."""

    pattern_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    version: str = Field(..., min_length=1)
    category: PatternCategory = PatternCategory.CUSTOM
    summary: str = Field(..., min_length=1)

    domain_model: list[DomainEntitySpec] = Field(..., min_length=1)
    user_journeys: list[UserJourneySpec] = Field(..., min_length=1)
    contracts: list[ContractSpec] = Field(..., min_length=1)
    ui_patterns: list[UIPatternSpec] = Field(..., min_length=1)
    permission_model: PermissionModelSpec
    workflow: WorkflowStateMachineSpec
    integration_points: list[IntegrationPointSpec] = Field(..., min_length=1)
    tests_and_evidence: list[TestEvidenceSpec] = Field(..., min_length=1)
    adaptation_points: list[AdaptationPointSpec] = Field(..., min_length=1)

    reused_capabilities: list[str] = Field(default_factory=list)
    assumptions: list[ProjectAssumption] = Field(default_factory=list)
    production_ready_without_project_verification: Literal[False] = False
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("version")
    @classmethod
    def validate_semver(cls, value: str) -> str:
        parts = value.strip().split(".")
        if len(parts) != 3 or not all(p.isdigit() for p in parts):
            raise ValueError(f"Pattern version must be semantic MAJOR.MINOR.PATCH, got {value!r}")
        return value.strip()


class PatternInstantiation(BaseModel):
    """Project-specific parameterized instantiation of a versioned product pattern."""

    instantiation_id: str = Field(default_factory=lambda: f"inst-{uuid4().hex[:12]}")
    pattern_id: str = Field(..., min_length=1)
    pattern_version: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    project_name: str = Field(..., min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)
    resolved_assumptions: list[ProjectAssumption] = Field(default_factory=list)
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    production_ready: bool = False
    project_verification_evidence: list[TestEvidenceSpec] = Field(default_factory=list)
    verified_assumptions: list[str] = Field(default_factory=list)
    readiness_blockers: list[str] = Field(default_factory=list)
    blueprint_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    verified_at: datetime | None = None


class PatternReuseMetrics(BaseModel):
    """Cross-project reuse and verification metrics for a single pattern."""

    pattern_id: str
    pattern_name: str
    latest_version: str
    versions_used: list[str] = Field(default_factory=list)
    total_instantiations: int = 0
    distinct_projects: int = 0
    project_ids: list[str] = Field(default_factory=list)
    verified_instantiations: int = 0
    unverified_instantiations: int = 0
    failed_instantiations: int = 0
    verification_rate: float = 0.0
    common_parameter_overrides: dict[str, int] = Field(default_factory=dict)


class LibraryReuseSummary(BaseModel):
    """Aggregate reuse metrics across the entire blueprint and product-pattern library."""

    total_patterns: int = 0
    total_versions: int = 0
    total_instantiations: int = 0
    distinct_projects: int = 0
    verified_instantiations: int = 0
    patterns: list[PatternReuseMetrics] = Field(default_factory=list)
