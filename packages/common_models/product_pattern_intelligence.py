"""Canonical Pydantic models for P10-04 — Product-Pattern Intelligence.

Reuses core pattern domain models from ``packages.common_models.pattern_library``
and extends them with hidden-assumption leakage scanning, project-to-pattern
extraction/sanitization, intelligent recommendation, cross-project adaptation
isolation, mandatory target-project verification, and catalog intelligence metrics.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.common_models.pattern_library import (
    AdaptationPointSpec,
    ContractSpec,
    DomainEntitySpec,
    IntegrationPointSpec,
    PatternCategory,
    PermissionModelSpec,
    ProductPattern,
    ProjectAssumption,
    TestEvidenceSpec,
    UIPatternSpec,
    UserJourneySpec,
    VerificationStatus,
    WorkflowStateMachineSpec,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "layer": "container-blueprint",
        "role": "Structured LLM extraction and schema-validated pattern runtime container",
        "maturity": "L3",
    },
    "instructor-data-models": {
        "layer": "data-models",
        "role": "Validated Pydantic schema contracts for domain entities and AI review outputs",
        "maturity": "L3",
    },
    "instructor-api-subsystem": {
        "layer": "api-subsystem",
        "role": "Structured API subsystem for AI-assisted review and extraction workflows",
        "maturity": "L3",
    },
    "resend-python-container-blueprint": {
        "layer": "container-blueprint",
        "role": "Transactional email delivery for onboarding, approvals, billing, and dispatch",
        "maturity": "L3",
    },
    "openai-swarm-data-models": {
        "layer": "data-models",
        "role": "Multi-agent handoff and escalation state models for review and dispatch",
        "maturity": "L3",
    },
    "qdrant-client-data-models": {
        "layer": "data-models",
        "role": "Vector search, hybrid retrieval, and semantic pattern matching models",
        "maturity": "L3",
    },
    "unleash-client-python-container-blueprint": {
        "layer": "container-blueprint",
        "role": "Feature flag gating and progressive rollout for adapted product patterns",
        "maturity": "L3",
    },
    "stripe-python-api-subsystem": {
        "layer": "api-subsystem",
        "role": "Subscription billing, invoicing, webhooks, and entitlement lifecycle API",
        "maturity": "L3",
    },
}


class LeakageCategory(StrEnum):
    """Classification of hidden project-specific assumptions detected in a pattern."""

    PROJECT_IDENTIFIER = "project_identifier"
    HARDCODED_URL_OR_DOMAIN = "hardcoded_url_or_domain"
    HARDCODED_SECRET_OR_ENV = "hardcoded_secret_or_env"
    UNPARAMETERIZED_BUSINESS_RULE = "unparameterized_business_rule"
    UNDECLARED_DEPENDENCY = "undeclared_dependency"
    TENANT_ASSUMPTION = "tenant_assumption"


class LeakageSeverity(StrEnum):
    """Severity of a detected hidden assumption."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class HiddenAssumptionFinding(BaseModel):
    """Single hidden project-specific assumption detected during leakage scanning."""

    finding_id: str = Field(default_factory=lambda: f"leak-{uuid4().hex[:8]}")
    category: LeakageCategory
    severity: LeakageSeverity
    field_path: str = Field(..., min_length=1)
    matched_value: str = Field(..., min_length=1)
    explanation: str = Field(..., min_length=1)
    remediation: str = Field(..., min_length=1)
    blocking: bool = True


class HiddenAssumptionScanReport(BaseModel):
    """Result of scanning a pattern or adaptation for hidden project assumptions."""

    scan_id: str = Field(default_factory=lambda: f"scan-{uuid4().hex[:10]}")
    pattern_id: str = Field(..., min_length=1)
    pattern_version: str = Field(..., min_length=1)
    source_project_terms_checked: list[str] = Field(default_factory=list)
    clean: bool = True
    sanitized_ready: bool = True
    blocking_count: int = 0
    warning_count: int = 0
    findings: list[HiddenAssumptionFinding] = Field(default_factory=list)
    recommended_adaptation_points: list[str] = Field(default_factory=list)
    scanned_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class PatternCompletenessCheck(BaseModel):
    """Completeness verification that a pattern covers all required product dimensions."""

    has_workflows: bool = False
    has_schemas: bool = False
    has_ui: bool = False
    has_permissions: bool = False
    has_apis: bool = False
    has_tests: bool = False
    has_adaptation_points: bool = False
    uses_l3_capabilities: bool = False
    complete: bool = False
    missing_dimensions: list[str] = Field(default_factory=list)


class ExtractPatternRequest(BaseModel):
    """Request to extract and sanitize a reusable domain pattern from a source project."""

    pattern_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    version: str = Field(default="1.0.0", min_length=5)
    category: PatternCategory = PatternCategory.CUSTOM
    summary: str = Field(..., min_length=1)
    source_project_id: str = Field(..., min_length=1)
    source_project_name: str = Field(..., min_length=1)
    source_forbidden_terms: list[str] = Field(default_factory=list)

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
    tags: list[str] = Field(default_factory=list)
    auto_sanitize: bool = True


class ExtractPatternResult(BaseModel):
    """Outcome of extracting and validating a reusable domain pattern."""

    pattern: ProductPattern
    completeness: PatternCompletenessCheck
    leakage_scan: HiddenAssumptionScanReport
    sanitized_replacements: int = 0
    registered: bool = False


class ScanAssumptionsRequest(BaseModel):
    """Request to scan an existing registered pattern for hidden project assumptions."""

    version: str | None = None
    source_project_terms: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)


class PatternRecommendationRequest(BaseModel):
    """Target project profile used to recommend verified domain patterns."""

    target_project_id: str = Field(..., min_length=1)
    domain_keywords: list[str] = Field(default_factory=list)
    required_workflows: list[str] = Field(default_factory=list)
    required_entities: list[str] = Field(default_factory=list)
    compliance_tags: list[str] = Field(default_factory=list)
    preferred_capabilities: list[str] = Field(default_factory=list)
    top_k: int = Field(default=5, ge=1, le=20)


class PatternRecommendation(BaseModel):
    """Scored product-pattern recommendation for a target project."""

    pattern_id: str
    pattern_name: str
    version: str
    category: PatternCategory
    relevance_score: float = Field(..., ge=0.0, le=1.0)
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    matched_signals: list[str] = Field(default_factory=list)
    reused_l3_capabilities: list[str] = Field(default_factory=list)
    required_adaptation_keys: list[str] = Field(default_factory=list)
    compatibility_gaps: list[str] = Field(default_factory=list)


class AdaptPatternRequest(BaseModel):
    """Request to adapt a verified domain pattern into a distinct target project."""

    target_project_id: str = Field(..., min_length=1)
    target_project_name: str = Field(..., min_length=1)
    version: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    target_context: dict[str, Any] = Field(default_factory=dict)
    source_project_terms_to_block: list[str] = Field(default_factory=list)
    strict_isolation: bool = True
    synthesize_blueprint: bool = False


class AdaptedVerificationChecklistItem(BaseModel):
    """Mandatory project-specific verification requirement for an adapted pattern."""

    check_id: str
    kind: Literal["unit", "integration", "e2e", "security", "contract"]
    description: str
    mandatory: bool = True
    satisfied: bool = False


class PatternAdaptationPlan(BaseModel):
    """Isolated cross-project adaptation record with mandatory verification gate."""

    adaptation_id: str = Field(default_factory=lambda: f"adapt-{uuid4().hex[:12]}")
    instantiation_id: str
    pattern_id: str
    pattern_version: str
    target_project_id: str
    target_project_name: str
    resolved_parameters: dict[str, Any] = Field(default_factory=dict)
    reused_l3_capabilities: list[str] = Field(default_factory=list)

    # Adapted domain blueprint surfaces
    adapted_entities: list[str] = Field(default_factory=list)
    adapted_workflows: list[str] = Field(default_factory=list)
    adapted_ui_views: list[str] = Field(default_factory=list)
    adapted_api_paths: list[str] = Field(default_factory=list)
    adapted_roles: list[str] = Field(default_factory=list)

    # Isolation & verification guarantees
    leakage_scan: HiddenAssumptionScanReport
    assumptions_to_verify: list[ProjectAssumption] = Field(default_factory=list)
    verification_checklist: list[AdaptedVerificationChecklistItem] = Field(default_factory=list)
    mandatory_verification_required: Literal[True] = True
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    production_ready: bool = False
    readiness_blockers: list[str] = Field(default_factory=list)
    blueprint_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    verified_at: datetime | None = None


class VerifyAdaptationRequest(BaseModel):
    """Target-project verification evidence and assumption sign-off payload."""

    target_project_id: str = Field(..., min_length=1)
    evidence: list[TestEvidenceSpec] = Field(default_factory=list)
    verified_assumptions: list[str] = Field(default_factory=list)
    evidence_project_id: str | None = Field(
        default=None,
        description="Optional provenance project ID of the test run; must match target_project_id.",
    )


class PatternIntelligenceEntry(BaseModel):
    """Intelligence summary for a single verified domain pattern."""

    pattern_id: str
    name: str
    latest_version: str
    category: PatternCategory
    completeness_ok: bool
    leakage_clean: bool
    l3_capabilities: list[str] = Field(default_factory=list)
    total_adaptations: int = 0
    distinct_target_projects: int = 0
    verified_adaptations: int = 0
    failed_adaptations: int = 0
    confidence_score: float = Field(default=0.75, ge=0.0, le=1.0)


class ProductPatternIntelligenceReport(BaseModel):
    """Aggregate intelligence report across the verified product-pattern catalog."""

    total_patterns: int = 0
    complete_patterns: int = 0
    leakage_clean_patterns: int = 0
    total_adaptations: int = 0
    verified_adaptations: int = 0
    distinct_target_projects: int = 0
    l3_capabilities_reused: list[str] = Field(default_factory=list)
    entries: list[PatternIntelligenceEntry] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
