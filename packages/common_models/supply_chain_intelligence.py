"""Canonical schemas for P10-03 Software Supply-Chain Intelligence.

Tracks dependency vulnerabilities, license changes, upstream releases,
breaking changes, maintainer activity, abandoned projects, compromised
packages and suspicious releases, CycloneDX/SPDX SBOMs, provenance
attestations, reproducible build metadata, and catalog confidence/review
triggers.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.common_models.security_verification import SeverityLevel

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized supply-chain scanner and SBOM generation blueprint",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 supply-chain signal, SBOM, and attestation schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane router patterns for supply-chain endpoints",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Review notification delivery blueprint for material upstream changes",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Structured review handoff and triage state models",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Catalog index metadata and confidence scoring records",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy toggle blueprint for blocking degraded capabilities",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent REST API and webhook-style signal ingestion patterns",
    },
}


class CatalogStatus(StrEnum):
    """Operational trust status of a catalog capability."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    REVIEW_REQUIRED = "review_required"
    BLOCKED = "blocked"


class SignalType(StrEnum):
    """Categories of upstream software supply-chain signals."""

    VULNERABILITY = "vulnerability"
    LICENSE_CHANGE = "license_change"
    RELEASE = "release"
    BREAKING_CHANGE = "breaking_change"
    MAINTAINER_ACTIVITY = "maintainer_activity"
    ABANDONED_PROJECT = "abandoned_project"
    COMPROMISED_PACKAGE = "compromised_package"
    SUSPICIOUS_RELEASE = "suspicious_release"
    PROVENANCE_FAILURE = "provenance_failure"
    REPRODUCIBILITY_FAILURE = "reproducibility_failure"


class ReviewStatus(StrEnum):
    """Workflow status of a catalog review triggered by an upstream change."""

    OPEN = "open"
    IN_REVIEW = "in_review"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class LicenseRisk(StrEnum):
    """Classification of an SPDX license identifier."""

    PERMISSIVE = "permissive"
    WEAK_COPYLEFT = "weak_copyleft"
    RESTRICTED_BLOCKED = "restricted_blocked"
    UNKNOWN = "unknown"


class SBOMFormat(StrEnum):
    """Supported Software Bill of Materials output formats."""

    CYCLONEDX_JSON = "cyclonedx-json"
    SPDX_JSON = "spdx-json"


class AttestationStatus(StrEnum):
    """Verification state for a provenance attestation."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    INVALID = "invalid"
    MISSING = "missing"


class DependencyRef(BaseModel):
    """A single dependency pinned by a tracked capability."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    ecosystem: str = Field(default="pypi", min_length=1)
    license_id: str = Field(default="UNKNOWN", min_length=1)
    purl: str = ""
    direct: bool = True
    sha256: str = ""

    @field_validator("name", "version", "ecosystem", "license_id")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank")
        return cleaned


class MaintainerProfile(BaseModel):
    """Snapshot of upstream maintainer and release health for a package."""

    package_name: str = Field(min_length=1)
    ecosystem: str = Field(default="pypi", min_length=1)
    active_maintainers: int = Field(ge=0)
    commits_last_90d: int = Field(ge=0)
    days_since_last_release: int = Field(ge=0)
    days_since_last_commit: int = Field(ge=0)
    archived: bool = False
    bus_factor: int = Field(default=1, ge=0)
    recent_maintainer_turnover: bool = False
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DependencyHealthScore(BaseModel):
    """Computed health score and risk flags for an upstream package."""

    package_name: str
    ecosystem: str
    health_score: float = Field(ge=0.0, le=1.0)
    abandoned: bool = False
    bus_factor_risk: bool = False
    stale_release: bool = False
    active_vulnerabilities: int = Field(default=0, ge=0)
    reasons: list[str] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ProvenanceAttestation(BaseModel):
    """SLSA-style provenance attestation bound to a capability artifact."""

    attestation_id: str
    capability_id: str
    subject_name: str = Field(min_length=1)
    subject_version: str = Field(min_length=1)
    subject_digest: str = Field(min_length=1)
    predicate_type: str = "https://slsa.dev/provenance/v1"
    builder_id: str = Field(min_length=1)
    source_repo: str = Field(min_length=1)
    source_commit: str = Field(min_length=7)
    signature_verified: bool = False
    status: AttestationStatus = AttestationStatus.UNVERIFIED
    verified_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReproducibleBuildMetadata(BaseModel):
    """Reproducible build verification metadata for a capability."""

    build_id: str
    capability_id: str
    source_commit: str = Field(min_length=7)
    builder_image_digest: str = Field(min_length=1)
    lockfile_digest: str = Field(min_length=1)
    output_digest: str = Field(min_length=1)
    hermetic: bool = True
    verified_reproducible: bool = False
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SBOMComponent(BaseModel):
    """Component entry inside a generated SBOM document."""

    model_config = ConfigDict(frozen=True)

    name: str
    version: str
    ecosystem: str
    purl: str
    license_id: str
    sha256: str = ""
    direct: bool = True


class SBOMDocument(BaseModel):
    """Deterministic SBOM artifact for a tracked capability."""

    sbom_id: str
    capability_id: str
    capability_version: str
    format: SBOMFormat
    spec_version: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    components: list[SBOMComponent] = Field(default_factory=list)
    content_sha256: str


class SupplyChainSignal(BaseModel):
    """An observed upstream supply-chain event affecting packages or capabilities."""

    signal_id: str
    signal_type: SignalType
    package_name: str
    ecosystem: str = "pypi"
    affected_version_spec: str = "*"
    severity: SeverityLevel
    title: str
    summary: str = ""
    advisory_id: str = ""
    old_license: str = ""
    new_license: str = ""
    old_version: str = ""
    new_version: str = ""
    suspicious_indicators: list[str] = Field(default_factory=list)
    source_evidence: str = ""
    material: bool = True
    detected_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReviewTrigger(BaseModel):
    """Review task opened when a material upstream change affects a capability."""

    review_id: str
    capability_id: str
    trigger_signal_ids: list[str] = Field(default_factory=list)
    reason: str
    severity: SeverityLevel
    confidence_before: float = Field(ge=0.0, le=1.0)
    confidence_after: float = Field(ge=0.0, le=1.0)
    status_before: CatalogStatus
    status_after: CatalogStatus
    review_status: ReviewStatus = ReviewStatus.OPEN
    reviewer: str = ""
    resolution_note: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TrackedCapability(BaseModel):
    """Catalog capability monitored by Software Supply-Chain Intelligence."""

    capability_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    ecosystem: str = "pypi"
    license_id: str = "MIT"
    source_repo: str = ""
    source_commit: str = ""
    maturity_level: str = "L3"
    base_confidence: float = Field(default=0.90, ge=0.0, le=1.0)
    current_confidence: float = Field(default=0.90, ge=0.0, le=1.0)
    status: CatalogStatus = CatalogStatus.HEALTHY
    dependencies: list[DependencyRef] = Field(default_factory=list)
    provenance: ProvenanceAttestation | None = None
    reproducible_build: ReproducibleBuildMetadata | None = None
    latest_sbom_id: str = ""
    active_signal_ids: list[str] = Field(default_factory=list)
    open_review_ids: list[str] = Field(default_factory=list)
    blocked_reasons: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SupplyChainImpactReport(BaseModel):
    """Result of evaluating a supply-chain signal against the capability catalog."""

    signal: SupplyChainSignal
    affected_capability_ids: list[str] = Field(default_factory=list)
    blocked_capability_ids: list[str] = Field(default_factory=list)
    review_ids: list[str] = Field(default_factory=list)
    confidence_deltas: dict[str, float] = Field(default_factory=dict)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RegisterCapabilityRequest(BaseModel):
    """Request to enroll a catalog capability into supply-chain monitoring."""

    capability_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    ecosystem: str = Field(default="pypi", min_length=1)
    license_id: str = Field(default="MIT", min_length=1)
    source_repo: str = ""
    source_commit: str = ""
    maturity_level: str = "L3"
    base_confidence: float = Field(default=0.90, ge=0.0, le=1.0)
    dependencies: list[DependencyRef] = Field(default_factory=list)


class IngestVulnerabilityRequest(BaseModel):
    """Request to ingest an upstream dependency vulnerability advisory."""

    advisory_id: str = Field(min_length=1)
    package_name: str = Field(min_length=1)
    ecosystem: str = Field(default="pypi", min_length=1)
    affected_version_spec: str = "*"
    severity: SeverityLevel
    title: str = Field(min_length=1)
    summary: str = ""
    source_evidence: str = Field(default="osv-advisory", min_length=1)


class RecordLicenseChangeRequest(BaseModel):
    """Request to record a license change for a dependency or capability."""

    package_name: str = Field(min_length=1)
    ecosystem: str = Field(default="pypi", min_length=1)
    old_license: str = Field(min_length=1)
    new_license: str = Field(min_length=1)
    source_evidence: str = Field(default="upstream-release-metadata", min_length=1)


class RecordReleaseEventRequest(BaseModel):
    """Request to record an upstream release, breaking change, or compromise."""

    package_name: str = Field(min_length=1)
    ecosystem: str = Field(default="pypi", min_length=1)
    old_version: str = ""
    new_version: str = Field(min_length=1)
    is_breaking: bool = False
    is_compromised: bool = False
    suspicious_indicators: list[str] = Field(default_factory=list)
    summary: str = ""
    source_evidence: str = Field(default="registry-release-feed", min_length=1)


class RecordMaintainerActivityRequest(BaseModel):
    """Request to record upstream maintainer and release cadence telemetry."""

    package_name: str = Field(min_length=1)
    ecosystem: str = Field(default="pypi", min_length=1)
    active_maintainers: int = Field(ge=0)
    commits_last_90d: int = Field(ge=0)
    days_since_last_release: int = Field(ge=0)
    days_since_last_commit: int = Field(ge=0)
    archived: bool = False
    bus_factor: int = Field(default=1, ge=0)
    recent_maintainer_turnover: bool = False
    source_evidence: str = Field(default="repo-activity-telemetry", min_length=1)


class RecordProvenanceRequest(BaseModel):
    """Request to attach and verify a provenance attestation."""

    subject_name: str = Field(min_length=1)
    subject_version: str = Field(min_length=1)
    subject_digest: str = Field(min_length=1)
    predicate_type: str = "https://slsa.dev/provenance/v1"
    builder_id: str = Field(min_length=1)
    source_repo: str = Field(min_length=1)
    source_commit: str = Field(min_length=7)
    signature_verified: bool = False


class RecordReproducibleBuildRequest(BaseModel):
    """Request to record reproducible build metadata for a capability."""

    source_commit: str = Field(min_length=7)
    builder_image_digest: str = Field(min_length=1)
    lockfile_digest: str = Field(min_length=1)
    output_digest: str = Field(min_length=1)
    hermetic: bool = True
    verified_reproducible: bool = False


class GenerateSBOMRequest(BaseModel):
    """Request to generate a deterministic SBOM for a capability."""

    format: SBOMFormat = SBOMFormat.CYCLONEDX_JSON


class ResolveReviewRequest(BaseModel):
    """Request to resolve or dismiss an open supply-chain review."""

    reviewer: str = Field(min_length=1)
    resolution: ReviewStatus = ReviewStatus.RESOLVED
    resolution_note: str = Field(min_length=3)
    restore_confidence: bool = False
