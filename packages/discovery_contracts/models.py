"""Canonical versioned research object contracts for Discovery Network (PR 0.3)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
import uuid

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0.0"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


class ClaimStatus(StrEnum):
    PROPOSED = "proposed"
    SUPPORTED = "supported"
    CONTESTED = "contested"
    REFUTED = "refuted"
    SUPERSEDED = "superseded"


class ProblemStatus(StrEnum):
    CANDIDATE = "candidate"
    VALIDATED = "validated"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class HypothesisStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    SUPPORTED = "supported"
    FALSIFIED = "falsified"
    SUPERSEDED = "superseded"


class SourceRecord(BaseModel):
    schema_version: str = SCHEMA_VERSION
    id: str = Field(default_factory=_new_id)
    source_uri: str = Field(min_length=3)
    source_type: str = Field(min_length=2)
    publisher: str = Field(default="unknown")
    retrieved_at: datetime = Field(default_factory=_utcnow)
    content_hash: str = Field(min_length=8)
    license_terms: str = Field(default="unknown")
    connector_version: str = Field(default="1.0.0")
    supersedes_id: str | None = None


class EvidenceItem(BaseModel):
    schema_version: str = SCHEMA_VERSION
    id: str = Field(default_factory=_new_id)
    source_id: str = Field(min_length=1)
    excerpt: str = Field(min_length=1)
    citation_locator: str = Field(min_length=1)
    extraction_method: str = Field(default="deterministic")
    quality_score: float = Field(ge=0.0, le=1.0)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)


class Claim(BaseModel):
    schema_version: str = SCHEMA_VERSION
    id: str = Field(default_factory=_new_id)
    statement: str = Field(min_length=5)
    evidence_ids: list[str] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty_note: str = Field(min_length=3)
    status: ClaimStatus = ClaimStatus.PROPOSED
    owner_service: str = Field(default="evidence")
    supersedes_id: str | None = None


class ProblemCandidate(BaseModel):
    schema_version: str = SCHEMA_VERSION
    id: str = Field(default_factory=_new_id)
    title: str = Field(min_length=3)
    domain: str = Field(default="resource-recovery")
    description: str = Field(min_length=10)
    affected_groups: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(min_length=1)
    status: ProblemStatus = ProblemStatus.CANDIDATE


class Hypothesis(BaseModel):
    schema_version: str = SCHEMA_VERSION
    id: str = Field(default_factory=_new_id)
    problem_id: str = Field(min_length=1)
    statement: str = Field(min_length=5)
    assumptions: list[str] = Field(min_length=1)
    predictions: list[str] = Field(min_length=1)
    competing_explanations: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    status: HypothesisStatus = HypothesisStatus.DRAFT


class ExperimentProtocol(BaseModel):
    schema_version: str = SCHEMA_VERSION
    id: str = Field(default_factory=_new_id)
    hypothesis_id: str = Field(min_length=1)
    baseline_metric: str = Field(min_length=3)
    success_criteria: list[str] = Field(min_length=1)
    variables: dict[str, Any] = Field(default_factory=dict)
    requires_human_approval: bool = False
