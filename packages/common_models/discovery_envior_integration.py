"""Canonical versioned Pydantic models for P5-05 Discovery-to-ENVIOR Integration Contract.

Ensures Discovery and ENVIOR exchange structured, provenance-bearing evidence
rather than loose text, with:
- Versioned API and event contracts (reusing `packages.discovery_contracts.api_contracts`)
- Shared source and claim identifiers across P5-01 (`LiveSourceRecord`) and P5-02 (`ClaimRecord`)
- Project-context handoff packages compiling into ENVIOR `ProjectContract` (P1-01)
- Explicit permission and data-scope policies (blocking direct verified-catalog writes)
- Bounded failure/retry semantics and dead-letter records
- End-to-end trace correlation and explicit live/simulated/disconnected mode identification
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from packages.common_models.live_source_adapters import (
    SourceClass as LiveSourceClass,
)
from packages.common_models.live_source_adapters import (
    SourceExecutionMode,
)
from packages.common_models.project_contract import (
    DataSensitivity,
    RequirementKind,
    RequirementPriority,
)
from packages.discovery_contracts.api_contracts import (
    API_VERSION,
    DeliveryGuarantee,
    _validate_semver_major,
)
from packages.discovery_contracts.models import SCHEMA_VERSION

INTEGRATION_CONTRACT_VERSION = SCHEMA_VERSION
INTEGRATION_API_VERSION = API_VERSION


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class IntegrationMode(StrEnum):
    """Explicitly identifies whether an integration path is live, simulated, or disconnected."""

    LIVE = "live"
    SIMULATED = "simulated"
    DISCONNECTED = "disconnected"


class IntegrationEventType(StrEnum):
    """Versioned cross-system event types exchanged between Discovery and ENVIOR."""

    EVIDENCE_PACKAGED = "discovery.evidence.packaged"
    PROJECT_HANDOFF_SUBMITTED = "discovery.project_handoff.submitted"
    PROJECT_HANDOFF_ACCEPTED = "discovery.project_handoff.accepted"
    PROJECT_HANDOFF_FAILED = "discovery.project_handoff.failed"
    PROJECT_HANDOFF_RETRIED = "discovery.project_handoff.retried"
    CATALOG_PROPOSAL_STAGED = "discovery.catalog_proposal.staged"
    CATALOG_PROPOSAL_REJECTED = "discovery.catalog_proposal.rejected"
    CATALOG_PROPOSAL_VALIDATED = "discovery.catalog_proposal.validated"


class IntegrationPermissionScope(StrEnum):
    """Fine-grained permission scopes for the Discovery <-> ENVIOR boundary."""

    HEALTH_READ = "integration:health:read"
    HANDOFF_SUBMIT = "integration:handoff:submit"
    HANDOFF_READ = "integration:handoff:read"
    CATALOG_PROPOSE = "integration:catalog:propose"
    CATALOG_VALIDATE = "integration:catalog:validate"
    TRACE_READ = "integration:trace:read"


class HandoffDeliveryStatus(StrEnum):
    """Lifecycle status of a Discovery-to-ENVIOR project-context handoff."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    RETRYING = "retrying"
    DEAD_LETTERED = "dead_lettered"
    DISCONNECTED = "disconnected"


class CatalogWriteTarget(StrEnum):
    """Target store for a catalog write request."""

    STAGING_CANDIDATE = "staging_candidate"
    VERIFIED_CATALOG = "verified_catalog"


class CatalogProposalStatus(StrEnum):
    """Validation gate status for Discovery-originated catalog proposals."""

    PENDING_VALIDATION = "pending_validation"
    VALIDATED = "validated"
    REJECTED = "rejected"


class TraceContext(BaseModel):
    """Distributed trace context correlated across Discovery and ENVIOR."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str = Field(default_factory=lambda: _new_id("trc"), min_length=8)
    correlation_id: str = Field(default_factory=lambda: _new_id("cor"), min_length=8)
    span_id: str = Field(default_factory=lambda: _new_id("spn"), min_length=8)
    parent_span_id: str | None = None
    discovery_run_id: str | None = None
    envior_project_id: str | None = None
    envior_job_id: str | None = None
    origin_system: str = Field(default="discovery", min_length=2)

    def child_span(
        self,
        *,
        origin_system: str,
        envior_project_id: str | None = None,
        envior_job_id: str | None = None,
    ) -> TraceContext:
        """Create a child span preserving trace_id and correlation_id."""
        return TraceContext(
            trace_id=self.trace_id,
            correlation_id=self.correlation_id,
            span_id=_new_id("spn"),
            parent_span_id=self.span_id,
            discovery_run_id=self.discovery_run_id,
            envior_project_id=envior_project_id or self.envior_project_id,
            envior_job_id=envior_job_id or self.envior_job_id,
            origin_system=origin_system,
        )

    def to_headers(self) -> dict[str, str]:
        """Serialize correlation fields into standard HTTP propagation headers."""
        headers = {
            "X-Trace-Id": self.trace_id,
            "X-Correlation-Id": self.correlation_id,
            "X-Span-Id": self.span_id,
            "X-Origin-System": self.origin_system,
        }
        if self.parent_span_id:
            headers["X-Parent-Span-Id"] = self.parent_span_id
        if self.discovery_run_id:
            headers["X-Discovery-Run-Id"] = self.discovery_run_id
        return headers


class DataScopePolicy(BaseModel):
    """Explicit data-scope and boundary rules for Discovery-to-ENVIOR payloads."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(default="default", min_length=1)
    max_sensitivity: DataSensitivity = DataSensitivity.INTERNAL
    allow_private_to_shared_catalog: bool = False
    allow_direct_verified_catalog_write: bool = False
    permitted_source_classes: list[LiveSourceClass] = Field(
        default_factory=lambda: list(LiveSourceClass)
    )


class SharedSourceRef(BaseModel):
    """Shared canonical source reference exchanged between Discovery and ENVIOR."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=3)
    canonical_url: str = Field(min_length=4, max_length=4000)
    title: str = Field(min_length=1, max_length=500)
    source_class: LiveSourceClass
    content_hash: str = Field(min_length=8)
    execution_mode: SourceExecutionMode = SourceExecutionMode.LIVE
    retrieved_at: datetime = Field(default_factory=_utcnow)
    published_at: datetime | None = None
    publisher: str = Field(default="unknown", min_length=1)
    license: str = Field(default="unknown", min_length=1)


class SharedClaimRef(BaseModel):
    """Shared canonical claim reference linked to SharedSourceRef identifiers."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(min_length=3)
    statement: str = Field(min_length=3, max_length=2000)
    lifecycle_stage: str = Field(default="source_supported_fact", min_length=2)
    confidence: float = Field(ge=0.0, le=1.0)
    supporting_source_ids: list[str] = Field(default_factory=list)
    contradicting_source_ids: list[str] = Field(default_factory=list)
    has_unresolved_contradiction: bool = False


class DerivedRequirementItem(BaseModel):
    """A structured requirement derived from Discovery claims and sources."""

    model_config = ConfigDict(extra="forbid")

    requirement_id: str = Field(default_factory=lambda: _new_id("req"), min_length=3)
    title: str = Field(min_length=3, max_length=300)
    description: str = Field(min_length=3, max_length=3000)
    kind: RequirementKind = RequirementKind.FUNCTIONAL
    priority: RequirementPriority = RequirementPriority.MUST
    claim_ids: list[str] = Field(min_length=1)
    source_ids: list[str] = Field(min_length=1)
    acceptance_criteria: list[str] = Field(min_length=1)
    evidence_backed: bool = True


class ProjectRequirementEvidencePackage(BaseModel):
    """Versioned project-context handoff package from Discovery to ENVIOR.

    Carries shared source/claim IDs, derived requirements, data-scope policy,
    trace correlation, and explicit live/simulated/disconnected mode metadata.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: str = INTEGRATION_CONTRACT_VERSION
    api_version: str = INTEGRATION_API_VERSION
    package_id: str = Field(default_factory=lambda: _new_id("pkg"))
    investigation_id: str = Field(min_length=3)
    project_name: str = Field(min_length=2, max_length=200)
    problem_summary: str = Field(min_length=10, max_length=4000)
    desired_outcome: str = Field(default="", max_length=4000)
    target_domain: str = Field(default="general", min_length=1, max_length=120)
    data_sensitivity: DataSensitivity = DataSensitivity.INTERNAL
    data_scope: DataScopePolicy = Field(default_factory=DataScopePolicy)
    sources: list[SharedSourceRef] = Field(min_length=1)
    claims: list[SharedClaimRef] = Field(min_length=1)
    requirements: list[DerivedRequirementItem] = Field(min_length=1)
    unresolved_contradictions: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    trace: TraceContext = Field(default_factory=TraceContext)
    integration_mode: IntegrationMode = IntegrationMode.LIVE
    mode_warnings: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)
    provenance_hash: str = ""

    @field_validator("schema_version")
    @classmethod
    def _validate_version(cls, value: str) -> str:
        return _validate_semver_major(value)

    @model_validator(mode="after")
    def _validate_cross_references_and_hash(self) -> ProjectRequirementEvidencePackage:
        source_ids = {s.source_id for s in self.sources}
        claim_ids = {c.claim_id for c in self.claims}

        for claim in self.claims:
            missing_sup = [sid for sid in claim.supporting_source_ids if sid not in source_ids]
            missing_con = [sid for sid in claim.contradicting_source_ids if sid not in source_ids]
            if missing_sup or missing_con:
                raise ValueError(
                    f"Claim {claim.claim_id!r} references unknown source_ids: "
                    f"supporting={missing_sup}, contradicting={missing_con}"
                )

        for req in self.requirements:
            missing_claims = [cid for cid in req.claim_ids if cid not in claim_ids]
            missing_sources = [sid for sid in req.source_ids if sid not in source_ids]
            if missing_claims or missing_sources:
                raise ValueError(
                    f"Requirement {req.requirement_id!r} references unknown IDs: "
                    f"claims={missing_claims}, sources={missing_sources}"
                )

        has_synthetic = any(
            s.execution_mode == SourceExecutionMode.SYNTHETIC_FIXTURE for s in self.sources
        )
        if has_synthetic and self.integration_mode == IntegrationMode.LIVE:
            raise ValueError(
                "ProjectRequirementEvidencePackage cannot claim integration_mode='live' "
                "when synthetic fixture sources are present."
            )

        if not self.provenance_hash:
            canonical = {
                "schema_version": self.schema_version,
                "investigation_id": self.investigation_id,
                "source_hashes": sorted(f"{s.source_id}:{s.content_hash}" for s in self.sources),
                "claim_ids": sorted(claim_ids),
                "requirement_ids": sorted(r.requirement_id for r in self.requirements),
                "integration_mode": self.integration_mode.value,
            }
            digest = hashlib.sha256(
                json.dumps(canonical, sort_keys=True).encode("utf-8")
            ).hexdigest()
            self.provenance_hash = digest
        return self

    @property
    def is_live(self) -> bool:
        """Return True only when backed by live integration and non-synthetic sources."""
        return self.integration_mode == IntegrationMode.LIVE and all(
            s.execution_mode == SourceExecutionMode.LIVE for s in self.sources
        )


class DiscoveryHandoffSubmission(BaseModel):
    """Idempotent API request submitting a Discovery package into ENVIOR."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = INTEGRATION_CONTRACT_VERSION
    idempotency_key: str = Field(min_length=8, max_length=128)
    requester_service: str = Field(default="discovery-service", min_length=2)
    tenant_id: str = Field(default="default", min_length=1)
    scopes: list[IntegrationPermissionScope] = Field(min_length=1)
    package: ProjectRequirementEvidencePackage

    @field_validator("schema_version")
    @classmethod
    def _validate_version(cls, value: str) -> str:
        return _validate_semver_major(value)


class RetryAttemptRecord(BaseModel):
    """Record of a single delivery/retry attempt across the integration boundary."""

    model_config = ConfigDict(extra="forbid")

    attempt: int = Field(ge=1)
    status_code: int | None = None
    error_code: str | None = None
    message: str = ""
    retryable: bool = False
    backoff_seconds: float = Field(default=0.0, ge=0.0)
    timestamp: datetime = Field(default_factory=_utcnow)


class IntegrationFailureRecord(BaseModel):
    """Durable record of a failed or dead-lettered integration delivery."""

    model_config = ConfigDict(extra="forbid")

    failure_id: str = Field(default_factory=lambda: _new_id("fail"))
    idempotency_key: str = Field(min_length=8, max_length=128)
    trace_id: str = Field(min_length=8)
    correlation_id: str = Field(min_length=8)
    operation: str = Field(min_length=2)
    error_code: str = Field(min_length=2)
    message: str = Field(min_length=2)
    retryable: bool
    dead_lettered: bool = False
    attempts: list[RetryAttemptRecord] = Field(default_factory=list)
    integration_mode: IntegrationMode = IntegrationMode.LIVE
    recorded_at: datetime = Field(default_factory=_utcnow)


class DiscoveryHandoffReceipt(BaseModel):
    """Structured ENVIOR response acknowledging a Discovery project-context handoff."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = INTEGRATION_CONTRACT_VERSION
    api_version: str = INTEGRATION_API_VERSION
    handoff_id: str = Field(default_factory=lambda: _new_id("hnd"))
    package_id: str
    idempotency_key: str
    status: HandoffDeliveryStatus
    envior_project_id: str | None = None
    project_contract_id: str | None = None
    shared_source_ids: list[str] = Field(default_factory=list)
    shared_claim_ids: list[str] = Field(default_factory=list)
    requirement_ids: list[str] = Field(default_factory=list)
    trace: TraceContext
    integration_mode: IntegrationMode
    is_live: bool
    warnings: list[str] = Field(default_factory=list)
    retry_attempts: list[RetryAttemptRecord] = Field(default_factory=list)
    replayed: bool = False
    received_at: datetime = Field(default_factory=_utcnow)


class CatalogWriteProposal(BaseModel):
    """Discovery proposal for a candidate capability/pattern.

    Discovery MUST target `staging_candidate`; any attempt to write directly to
    `verified_catalog` is rejected by ENVIOR's validation gate.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: str = INTEGRATION_CONTRACT_VERSION
    proposal_id: str = Field(default_factory=lambda: _new_id("cprop"))
    idempotency_key: str = Field(min_length=8, max_length=128)
    tenant_id: str = Field(default="default", min_length=1)
    requester_service: str = Field(default="discovery-service", min_length=2)
    scopes: list[IntegrationPermissionScope] = Field(min_length=1)
    target: CatalogWriteTarget = CatalogWriteTarget.STAGING_CANDIDATE
    capability_name: str = Field(min_length=2, max_length=200)
    repository_url: str = Field(min_length=4, max_length=2000)
    commit_sha: str | None = None
    source_ids: list[str] = Field(min_length=1)
    claim_ids: list[str] = Field(min_length=1)
    data_sensitivity: DataSensitivity = DataSensitivity.PUBLIC
    summary: str = Field(min_length=5, max_length=2000)
    trace: TraceContext = Field(default_factory=TraceContext)
    integration_mode: IntegrationMode = IntegrationMode.LIVE

    @field_validator("schema_version")
    @classmethod
    def _validate_version(cls, value: str) -> str:
        return _validate_semver_major(value)


class CatalogProposalValidationRequest(BaseModel):
    """Independent validation request required to promote a staged catalog proposal."""

    model_config = ConfigDict(extra="forbid")

    validator_id: str = Field(min_length=2)
    scopes: list[IntegrationPermissionScope] = Field(min_length=1)
    approved: bool
    evidence_artifacts: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=2000)


class CatalogWriteDecision(BaseModel):
    """Result of a Discovery catalog proposal or independent validation step."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = INTEGRATION_CONTRACT_VERSION
    proposal_id: str
    capability_name: str
    target: CatalogWriteTarget
    status: CatalogProposalStatus
    written_to_verified_catalog: bool = False
    reason: str
    validator_id: str | None = None
    evidence_artifacts: list[str] = Field(default_factory=list)
    trace: TraceContext
    integration_mode: IntegrationMode
    decided_at: datetime = Field(default_factory=_utcnow)


class IntegrationEventEnvelope(BaseModel):
    """Versioned event envelope with trace correlation and explicit integration mode."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = INTEGRATION_CONTRACT_VERSION
    event_id: str = Field(default_factory=lambda: _new_id("evt"))
    event_type: IntegrationEventType
    producer: str = Field(min_length=2)
    occurred_at: datetime = Field(default_factory=_utcnow)
    idempotency_key: str = Field(min_length=8, max_length=128)
    delivery_guarantee: DeliveryGuarantee = DeliveryGuarantee.AT_LEAST_ONCE
    trace: TraceContext
    integration_mode: IntegrationMode
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("schema_version")
    @classmethod
    def _validate_version(cls, value: str) -> str:
        return _validate_semver_major(value)


class IntegrationHealthStatus(BaseModel):
    """Explicit health and connectivity status for Discovery <-> ENVIOR integration."""

    model_config = ConfigDict(extra="forbid")

    contract_version: str = INTEGRATION_CONTRACT_VERSION
    api_version: str = INTEGRATION_API_VERSION
    mode: IntegrationMode
    connected: bool
    is_live: bool
    simulated: bool
    disconnected: bool
    warnings: list[str] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=_utcnow)
