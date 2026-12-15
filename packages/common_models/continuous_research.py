"""Canonical Pydantic schemas for P10-06 Continuous Engineering Research.

Tracks relevant technical changes across dependencies, frameworks, standards,
and security guidance, and produces evidence-backed catalog update proposals
with relevance explanations and human-controlled adoption decisions.

Reuses existing ENVIOR contracts:
- `SourceClass` from `packages.common_models.live_source_adapters`
- `AuthorityTier`, `FreshnessLabel` from `packages.common_models.research_quality`
- `SeverityLevel` from `packages.common_models.security_verification`
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.common_models.live_source_adapters import SourceClass
from packages.common_models.research_quality import AuthorityTier, FreshnessLabel
from packages.common_models.security_verification import SeverityLevel

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized continuous research worker and extractor blueprint",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 technical-change, evidence, and proposal schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane router patterns for continuous research endpoints",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Human reviewer notification blueprint for pending catalog update proposals",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Structured research triage and human-adoption handoff state models",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Catalog metadata indexing and relevance-scoring records",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Gated rollout and feature-flag blueprint for controlled catalog adoption",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent REST API and webhook-style technical-change ingestion patterns",
    },
}

_DISALLOWED_HUMAN_ACTORS: frozenset[str] = frozenset(
    {
        "auto",
        "automated",
        "system",
        "bot",
        "agent",
        "llm",
        "ai",
        "worker",
        "cron",
        "scheduler",
    }
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class ResearchDomain(StrEnum):
    """Technical change domains tracked by continuous engineering research."""

    DEPENDENCY = "dependency"
    FRAMEWORK = "framework"
    STANDARD = "standard"
    SECURITY_GUIDANCE = "security_guidance"


class CatalogUpdateAction(StrEnum):
    """Proposed catalog maintenance action for an affected capability."""

    UPGRADE_DEPENDENCY = "upgrade_dependency"
    UPGRADE_FRAMEWORK = "upgrade_framework"
    ADOPT_STANDARD = "adopt_standard"
    UPDATE_SECURITY_CONTROL = "update_security_control"
    DEPRECATE_CAPABILITY = "deprecate_capability"
    REVIEW_REQUIRED = "review_required"


class AdoptionDecisionStatus(StrEnum):
    """Human-controlled adoption lifecycle for a catalog update proposal."""

    PENDING_HUMAN_REVIEW = "pending_human_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    DEFERRED = "deferred"
    SUPERSEDED = "superseded"


class SourceEvidence(BaseModel):
    """Traceable external source record backing a technical change and proposal."""

    model_config = ConfigDict(frozen=True)

    source_id: str = Field(default_factory=lambda: _new_id("src"), min_length=1)
    title: str = Field(min_length=1)
    url: str = Field(min_length=1)
    source_class: SourceClass = SourceClass.OFFICIAL_DOCS
    authority_tier: AuthorityTier = AuthorityTier.OFFICIAL_DOCS
    published_at: datetime = Field(default_factory=_utcnow)
    retrieved_at: datetime = Field(default_factory=_utcnow)
    excerpt: str = Field(min_length=1)
    content_sha256: str = Field(default="", validate_default=True)
    freshness: FreshnessLabel = FreshnessLabel.CURRENT

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        cleaned = value.strip()
        parsed = urlparse(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("source url must be a valid http(s) URL with a host")
        return cleaned

    @field_validator("title", "excerpt")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("field must not be blank")
        return cleaned

    @field_validator("content_sha256", mode="after")
    @classmethod
    def _ensure_digest(cls, value: str, info: object) -> str:
        cleaned = value.strip()
        if cleaned:
            return cleaned
        data = getattr(info, "data", {}) or {}
        seed = f"{data.get('url', '')}|{data.get('excerpt', '')}"
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()


class TrackedCapabilityProfile(BaseModel):
    """Catalog capability profile monitored for relevant upstream technical changes."""

    capability_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    dependencies: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    standards: list[str] = Field(default_factory=list)
    security_controls: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    owner: str = Field(default="platform-engineering", min_length=1)
    registered_at: datetime = Field(default_factory=_utcnow)


class TechnicalChangeEvent(BaseModel):
    """Detected change in a dependency, framework, standard, or security guidance."""

    change_id: str = Field(default_factory=lambda: _new_id("chg"), min_length=1)
    domain: ResearchDomain
    subject: str = Field(min_length=1)
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    from_version: str | None = None
    to_version: str | None = None
    severity: SeverityLevel = SeverityLevel.MEDIUM
    breaking: bool = False
    evidence: list[SourceEvidence] = Field(min_length=1)
    detected_at: datetime = Field(default_factory=_utcnow)

    @field_validator("subject", "title", "summary")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("field must not be blank")
        return cleaned


class RelevanceExplanation(BaseModel):
    """Deterministic explanation of why a technical change matters to a capability."""

    model_config = ConfigDict(frozen=True)

    capability_id: str = Field(min_length=1)
    matched_domain: ResearchDomain
    matched_subjects: list[str] = Field(min_length=1)
    relevance_score: float = Field(ge=0.0, le=1.0)
    impact_summary: str = Field(min_length=1)
    recommended_action: CatalogUpdateAction
    evidence_source_ids: list[str] = Field(min_length=1)


class HumanAdoptionDecision(BaseModel):
    """Auditable human-controlled decision on a catalog update proposal."""

    model_config = ConfigDict(frozen=True)

    decision_id: str = Field(default_factory=lambda: _new_id("dec"), min_length=1)
    status: AdoptionDecisionStatus
    decided_by: str = Field(min_length=1)
    decided_at: datetime = Field(default_factory=_utcnow)
    rationale: str = Field(min_length=1)
    target_version: str | None = None
    supersedes_proposal_id: str | None = None

    @field_validator("decided_by")
    @classmethod
    def _require_human_actor(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("decided_by must be a non-empty human reviewer identifier")
        lowered = cleaned.lower()
        if lowered in _DISALLOWED_HUMAN_ACTORS or lowered.startswith(("auto:", "bot:", "agent:")):
            raise ValueError(
                f"adoption decision requires a human reviewer, not automated actor '{cleaned}'"
            )
        return cleaned

    @field_validator("rationale")
    @classmethod
    def _require_rationale(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("rationale must not be blank")
        return cleaned

    @field_validator("status")
    @classmethod
    def _require_explicit_decision(cls, value: AdoptionDecisionStatus) -> AdoptionDecisionStatus:
        if value == AdoptionDecisionStatus.PENDING_HUMAN_REVIEW:
            raise ValueError("human adoption decision cannot be 'pending_human_review'")
        return value


class CatalogUpdateProposal(BaseModel):
    """Evidence-backed catalog update proposal awaiting human adoption decision."""

    proposal_id: str = Field(default_factory=lambda: _new_id("prop"), min_length=1)
    change_id: str = Field(min_length=1)
    capability_id: str = Field(min_length=1)
    domain: ResearchDomain
    title: str = Field(min_length=1)
    proposed_action: CatalogUpdateAction
    severity: SeverityLevel
    source_evidence: list[SourceEvidence] = Field(min_length=1)
    relevance_explanation: RelevanceExplanation
    adoption_status: AdoptionDecisionStatus = AdoptionDecisionStatus.PENDING_HUMAN_REVIEW
    adoption_decision: HumanAdoptionDecision | None = None
    decision_history: list[HumanAdoptionDecision] = Field(default_factory=list)
    applied_to_catalog: bool = False
    applied_at: datetime | None = None
    applied_by: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class RegisterTrackedCapabilityRequest(BaseModel):
    """API request to enroll a catalog capability into continuous research tracking."""

    capability_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    dependencies: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    standards: list[str] = Field(default_factory=list)
    security_controls: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    owner: str = Field(default="platform-engineering", min_length=1)


class IngestTechnicalChangeRequest(BaseModel):
    """API request to ingest a technical change and generate catalog update proposals."""

    change_id: str | None = None
    domain: ResearchDomain
    subject: str = Field(min_length=1)
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    from_version: str | None = None
    to_version: str | None = None
    severity: SeverityLevel = SeverityLevel.MEDIUM
    breaking: bool = False
    evidence: list[SourceEvidence] = Field(min_length=1)


class RecordAdoptionDecisionRequest(BaseModel):
    """API request for a human reviewer to approve, reject, defer, or supersede a proposal."""

    status: AdoptionDecisionStatus
    decided_by: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    target_version: str | None = None
    supersedes_proposal_id: str | None = None


class ApplyProposalRequest(BaseModel):
    """API request to apply an already human-approved proposal to the catalog."""

    applied_by: str = Field(min_length=1)


class ResearchDigestSummary(BaseModel):
    """Operational summary of continuous engineering research state."""

    tracked_capabilities: int
    total_changes: int
    changes_by_domain: dict[str, int]
    total_proposals: int
    proposals_by_status: dict[str, int]
    pending_human_reviews: int
    applied_updates: int
    l3_capabilities_reused: int = len(L3_VERIFIED_CAPABILITIES)
    generated_at: datetime = Field(default_factory=_utcnow)
