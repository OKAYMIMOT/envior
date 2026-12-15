"""Canonical data models for the Catalog-to-Memory Learning Bridge (P2-08).

Connects catalog capability records to actual per-project use outcomes,
adapter effort, integration defects, verifier outcomes, runtime metrics,
context-normalized confidence updates, and project-specific incompatibilities.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CapabilityOutcomeStatus(StrEnum):
    """Lifecycle status of a capability within a project."""

    SELECTED = "selected"
    REJECTED = "rejected"
    ADAPTED = "adapted"
    FAILED = "failed"


class ComplexityTier(StrEnum):
    """Project complexity tier used to normalize outcome impact."""

    SIMPLE = "simple"
    STANDARD = "standard"
    COMPLEX = "complex"
    HIGH_RISK = "high_risk"


class DefectSeverity(StrEnum):
    """Severity of an integration defect encountered when using a capability."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RecommendationTier(StrEnum):
    """Actionable recommendation tier derived from measured outcomes."""

    RECOMMENDED = "recommended"
    NEEDS_ADAPTER = "needs_adapter"
    CAUTIOUS = "cautious"
    DISCOURAGED = "discouraged"


class VerifierOutcome(BaseModel):
    """Independent verifier result linked to a capability use outcome."""

    model_config = ConfigDict(extra="forbid")

    verifier_id: str = Field(min_length=1, max_length=128)
    passed: bool
    tests_passed: int = Field(default=0, ge=0)
    tests_failed: int = Field(default=0, ge=0)
    security_passed: bool = True
    evidence_refs: list[str] = Field(default_factory=list)
    summary: str = Field(default="", max_length=1000)

    @property
    def is_verified_pass(self) -> bool:
        """True only when both functional tests and security verification passed."""
        return self.passed and self.security_passed and self.tests_failed == 0


class RuntimeMetrics(BaseModel):
    """Observed runtime telemetry for a capability deployed in a project."""

    model_config = ConfigDict(extra="forbid")

    latency_p95_ms: float | None = Field(default=None, ge=0.0)
    error_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    availability: float | None = Field(default=None, ge=0.0, le=1.0)
    cpu_millicores: float | None = Field(default=None, ge=0.0)
    memory_mb: float | None = Field(default=None, ge=0.0)


class ProjectContext(BaseModel):
    """Normalized project context so outcomes are evaluated relative to environment."""

    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=128)
    domain: str = Field(default="general", max_length=128)
    runtime: str = Field(default="", max_length=128)
    framework: str = Field(default="", max_length=128)
    architecture_style: str = Field(default="modular_monolith", max_length=128)
    complexity_tier: ComplexityTier = ComplexityTier.STANDARD
    environment_tags: list[str] = Field(default_factory=list)

    def failure_normalization_weight(self) -> float:
        """Return multiplier for failure penalties based on project complexity.

        Failures in simple projects carry stronger negative signal than failures
        in high-risk/complex projects where integration friction is expected.
        """
        weights = {
            ComplexityTier.SIMPLE: 1.15,
            ComplexityTier.STANDARD: 1.0,
            ComplexityTier.COMPLEX: 0.75,
            ComplexityTier.HIGH_RISK: 0.55,
        }
        return weights[self.complexity_tier]

    def success_normalization_weight(self) -> float:
        """Return multiplier for verified success boosts based on project complexity.

        Verified success in complex/high-risk projects provides stronger confidence
        evidence than success in trivial projects.
        """
        weights = {
            ComplexityTier.SIMPLE: 0.85,
            ComplexityTier.STANDARD: 1.0,
            ComplexityTier.COMPLEX: 1.15,
            ComplexityTier.HIGH_RISK: 1.25,
        }
        return weights[self.complexity_tier]

    def context_attributes(self) -> list[tuple[str, str]]:
        """Return normalized (attribute, value) pairs for incompatibility detection."""
        attrs: list[tuple[str, str]] = []
        if self.runtime.strip():
            attrs.append(("runtime", self.runtime.strip().lower()))
        if self.framework.strip():
            attrs.append(("framework", self.framework.strip().lower()))
        if self.architecture_style.strip():
            attrs.append(("architecture_style", self.architecture_style.strip().lower()))
        if self.domain.strip() and self.domain.strip().lower() != "general":
            attrs.append(("domain", self.domain.strip().lower()))
        for tag in sorted({t.strip().lower() for t in self.environment_tags if t.strip()}):
            attrs.append(("environment_tag", tag))
        return attrs


class IntegrationDefect(BaseModel):
    """Defect discovered while integrating or operating a capability in a project."""

    model_config = ConfigDict(extra="forbid")

    defect_id: str = Field(default_factory=lambda: f"def_{uuid.uuid4().hex[:12]}")
    severity: DefectSeverity = DefectSeverity.MEDIUM
    category: str = Field(default="integration", min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=1000)
    resolved: bool = False


class CapabilityUseOutcome(BaseModel):
    """Recorded use outcome linking a catalog capability to a concrete project."""

    model_config = ConfigDict(extra="forbid")

    outcome_id: str = Field(default_factory=lambda: f"out_{uuid.uuid4().hex[:16]}")
    capability_id: str = Field(min_length=1, max_length=128)
    project_context: ProjectContext
    status: CapabilityOutcomeStatus
    adapter_effort_hours: float = Field(default=0.0, ge=0.0)
    integration_defects: list[IntegrationDefect] = Field(default_factory=list)
    verifier_outcome: VerifierOutcome | None = None
    runtime_metrics: RuntimeMetrics | None = None
    rejection_reason: str = Field(default="", max_length=1000)
    adaptation_notes: str = Field(default="", max_length=1000)
    evidence_refs: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def all_evidence_refs(self) -> list[str]:
        """Collect deduplicated evidence refs from outcome and linked verifier."""
        refs = list(self.evidence_refs)
        if self.verifier_outcome:
            refs.extend(self.verifier_outcome.evidence_refs)
        seen: set[str] = set()
        deduped: list[str] = []
        for ref in refs:
            cleaned = ref.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                deduped.append(cleaned)
        return deduped


class ScoreChangeReason(BaseModel):
    """Explainable factor contributing to a capability confidence change."""

    model_config = ConfigDict(extra="forbid")

    factor: str = Field(min_length=1, max_length=128)
    delta: float
    explanation: str = Field(min_length=1, max_length=1000)
    supporting_outcome_ids: list[str] = Field(default_factory=list)


class ProjectIncompatibility(BaseModel):
    """Detected project-context-specific incompatibility for a capability."""

    model_config = ConfigDict(extra="forbid")

    capability_id: str = Field(min_length=1, max_length=128)
    context_attribute: str = Field(min_length=1, max_length=64)
    context_value: str = Field(min_length=1, max_length=128)
    failure_count: int = Field(ge=1)
    total_count: int = Field(ge=1)
    failure_rate: float = Field(ge=0.0, le=1.0)
    sample_project_ids: list[str] = Field(default_factory=list)
    explanation: str = Field(min_length=1, max_length=1000)


class CapabilityConfidenceSnapshot(BaseModel):
    """Auditable, explainable confidence state for a catalog capability."""

    model_config = ConfigDict(extra="forbid")

    capability_id: str = Field(min_length=1, max_length=128)
    base_confidence: float = Field(ge=0.0, le=1.0)
    updated_confidence: float = Field(ge=0.0, le=1.0)
    confidence_delta: float
    recommendation_tier: RecommendationTier
    total_outcomes: int = Field(ge=0)
    distinct_projects: int = Field(ge=0)
    repeatable_verified_projects: int = Field(ge=0)
    failed_projects: int = Field(ge=0)
    single_project_guardrail_applied: bool = False
    avg_adapter_effort_hours: float = Field(default=0.0, ge=0.0)
    total_integration_defects: int = Field(default=0, ge=0)
    score_changes: list[ScoreChangeReason] = Field(default_factory=list)
    incompatibilities: list[ProjectIncompatibility] = Field(default_factory=list)
    reuse_summary: dict[str, Any] = Field(default_factory=dict)
    explanation_summary: str = ""
    computed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ContextualRecommendation(BaseModel):
    """Context-adjusted capability recommendation with explainable score and warnings."""

    model_config = ConfigDict(extra="forbid")

    capability_id: str = Field(min_length=1, max_length=128)
    global_confidence: float = Field(ge=0.0, le=1.0)
    effective_score: float = Field(ge=0.0, le=1.0)
    recommendation_tier: RecommendationTier
    matched_incompatibilities: list[ProjectIncompatibility] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    score_changes: list[ScoreChangeReason] = Field(default_factory=list)
    explanation: str = ""
