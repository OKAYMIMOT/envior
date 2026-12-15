"""PR 1.6 (LM-02) — Model Registry and Specialist Profile Contracts.

Defines versioned, data-driven specialist profile contracts, model-specific
qualification records, and reversible assignment history entries.

Reuses ENVIOR L3-verified data-model patterns from `qwen_model_registry.py`:
- instructor-data-models / instructor-api-subsystem / instructor-container-blueprint
- openai-swarm-data-models / qdrant-client-data-models
- resend-python-container-blueprint / unleash-client-python-container-blueprint
- stripe-python-api-subsystem
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from packages.common_models.qwen_model_registry import L3_VERIFIED_CAPABILITIES

__all__ = [
    "L3_VERIFIED_CAPABILITIES",
    "ModelQualificationRecord",
    "ProfileAssignmentHistoryEntry",
    "QualificationStatus",
    "ResourceClass",
    "SpecialistProfileContract",
    "SpecialistProfileId",
]

_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


class QualificationStatus(StrEnum):
    """Lifecycle qualification status for a model or specialist profile."""

    DISCOVERED = "discovered"
    CONFIGURED = "configured"
    AVAILABLE = "available"
    BENCHMARKING = "benchmarking"
    QUALIFIED = "qualified"
    DEGRADED = "degraded"
    DISABLED = "disabled"
    RETIRED = "retired"


class ResourceClass(StrEnum):
    """Hardware resource tier required by a specialist profile."""

    LIGHTWEIGHT = "lightweight"
    STANDARD = "standard"
    HEAVY = "heavy"
    EMBEDDING = "embedding"


class SpecialistProfileId(StrEnum):
    """Canonical identifiers for the eight initial ENVIOR specialist profiles."""

    COORDINATOR_TASK_PLANNING = "coordinator_task_planning"
    RESEARCH_SYNTHESIS = "research_synthesis"
    CODING_IMPLEMENTATION = "coding_implementation"
    REPO_ARCHITECTURE_ANALYSIS = "repo_architecture_analysis"
    DEBUGGING_REPAIR = "debugging_repair"
    STRUCTURED_EXTRACTION = "structured_extraction"
    REVIEW_CRITIQUE = "review_critique"
    EMBEDDING_RETRIEVAL = "embedding_retrieval"


class ModelQualificationRecord(BaseModel):
    """Model-specific qualification record for a single specialist profile.

    A model may be qualified for one profile and unqualified for another.
    """

    model_id: str = Field(min_length=1)
    model_version_tag: str = Field(min_length=1)
    profile_id: str = Field(min_length=1)
    qualification_status: QualificationStatus = QualificationStatus.CONFIGURED
    qualification_version: str = Field(default="1.0.0")
    benchmark_run_id: str | None = None
    quality_score: float | None = Field(default=None, ge=0.0, le=1.0)
    unsupported_claim_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    latency_ms: float | None = Field(default=None, gt=0.0)
    evaluated_at: datetime | None = None
    known_limitations: list[str] = Field(default_factory=list)
    notes: str | None = None

    @field_validator("model_id", "model_version_tag", "profile_id")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must be a non-empty string.")
        return cleaned

    @field_validator("qualification_version")
    @classmethod
    def _validate_semver(cls, value: str) -> str:
        cleaned = value.strip()
        if not _SEMVER_RE.match(cleaned):
            raise ValueError(f"qualification_version must be semver (X.Y.Z), got '{value}'.")
        return cleaned

    @model_validator(mode="after")
    def _enforce_qualification_evidence(self) -> ModelQualificationRecord:
        if self.qualification_status == QualificationStatus.QUALIFIED:
            if not self.benchmark_run_id:
                raise ValueError(
                    "A model cannot be marked 'qualified' without a benchmark_run_id."
                )
            if self.quality_score is None:
                raise ValueError(
                    "A model cannot be marked 'qualified' without a measured quality_score."
                )
            if self.evaluated_at is None:
                raise ValueError(
                    "A model cannot be marked 'qualified' without an evaluated_at timestamp."
                )
        return self


class SpecialistProfileContract(BaseModel):
    """Versioned, data-driven contract for a specialist model profile."""

    profile_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    task_categories: list[str] = Field(min_length=1)
    required_capabilities: list[str] = Field(default_factory=list)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    evaluation_suite_id: str = Field(min_length=1)
    minimum_quality_threshold: float = Field(ge=0.0, le=1.0)
    maximum_unsupported_claim_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    maximum_latency_target_ms: int | None = Field(default=None, gt=0)
    maximum_context_requirement: int = Field(gt=0)
    resource_class: ResourceClass = ResourceClass.STANDARD
    primary_model_id: str | None = None
    fallback_model_ids: list[str] = Field(default_factory=list)
    qualification_status: QualificationStatus = QualificationStatus.CONFIGURED
    qualification_version: str = Field(default="1.0.0")
    last_evaluated_at: datetime | None = None
    known_limitations: list[str] = Field(default_factory=list)
    enabled: bool = True
    is_embedding_profile: bool = False

    @field_validator("profile_id", "display_name", "description", "evaluation_suite_id")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must be a non-empty string.")
        return cleaned

    @field_validator("qualification_version")
    @classmethod
    def _validate_semver(cls, value: str) -> str:
        cleaned = value.strip()
        if not _SEMVER_RE.match(cleaned):
            raise ValueError(f"qualification_version must be semver (X.Y.Z), got '{value}'.")
        return cleaned

    @field_validator("task_categories", "required_capabilities")
    @classmethod
    def _normalize_str_list(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for item in values:
            cleaned = item.strip().lower()
            if cleaned and cleaned not in normalized:
                normalized.append(cleaned)
        return normalized

    @field_validator("fallback_model_ids")
    @classmethod
    def _normalize_fallbacks(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for item in values:
            cleaned = item.strip()
            if cleaned and cleaned not in normalized:
                normalized.append(cleaned)
        return normalized

    @model_validator(mode="after")
    def _validate_model_assignments(self) -> SpecialistProfileContract:
        if not self.task_categories:
            raise ValueError("task_categories must contain at least one category.")
        if self.primary_model_id is not None:
            self.primary_model_id = self.primary_model_id.strip() or None
        if self.primary_model_id and self.primary_model_id in self.fallback_model_ids:
            raise ValueError(
                f"primary_model_id '{self.primary_model_id}' must not also appear in fallback_model_ids."
            )
        return self


class ProfileAssignmentHistoryEntry(BaseModel):
    """Immutable audit record for a versioned specialist profile assignment."""

    version: str = Field(min_length=1)
    profile_id: str = Field(min_length=1)
    primary_model_id: str | None = None
    fallback_model_ids: list[str] = Field(default_factory=list)
    qualification_status: QualificationStatus
    benchmark_run_id: str | None = None
    reason: str = Field(min_length=1)
    changed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
