"""Canonical schemas for P4-03 Security and Supply-Chain Verification.

Provides explicit severity policies, finding triage linked to code and
dependencies, mandatory-metadata suppressions (reason, owner, expiry),
formal critical-finding waivers, scanner execution/version provenance,
CycloneDX SBOM + provenance, license compliance, threat-model / trust-boundary
review, sandbox isolation, egress/credential-scope, and prompt-injection /
hostile-repository verification contracts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SeverityLevel(StrEnum):
    """Canonical finding severity levels ordered from highest to lowest."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


class FindingCategory(StrEnum):
    """Security and supply-chain verification categories."""

    STATIC_ANALYSIS = "static_analysis"
    DEPENDENCY = "dependency"
    SECRET = "secret"
    CONTAINER_IMAGE = "container_image"
    SBOM_PROVENANCE = "sbom_provenance"
    LICENSE = "license"
    THREAT_MODEL = "threat_model"
    SANDBOX_ISOLATION = "sandbox_isolation"
    EGRESS_CREDENTIAL_SCOPE = "egress_credential_scope"
    PROMPT_INJECTION = "prompt_injection"
    HOSTILE_REPOSITORY = "hostile_repository"
    DYNAMIC = "dynamic"


class TriageStatus(StrEnum):
    """Policy-evaluated triage outcome for a finding."""

    BLOCKING = "blocking"
    NON_BLOCKING = "non_blocking"
    SUPPRESSED = "suppressed"
    WAIVED = "waived"


class ScannerStatus(StrEnum):
    """Execution status for an individual security scanner."""

    EXECUTED = "executed"
    FALLBACK_EXECUTED = "fallback_executed"
    MISSING = "missing"
    FAILED = "failed"
    SKIPPED = "skipped"


class FindingSuppression(BaseModel):
    """Explicit suppression record requiring reason, owner, and expiry."""

    model_config = ConfigDict(frozen=True)

    finding_id: str = Field(min_length=1)
    reason: str = Field(min_length=5)
    owner: str = Field(min_length=1)
    expires_at: datetime

    @field_validator("finding_id", "reason", "owner")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank")
        return cleaned

    def is_expired(self, *, now: datetime | None = None) -> bool:
        """Return True if this suppression has expired at ``now``."""
        reference = now or datetime.now(UTC)
        expiry = self.expires_at
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=UTC)
        return expiry <= reference


class CriticalWaiver(BaseModel):
    """Formal waiver required to allow release when a CRITICAL finding exists."""

    model_config = ConfigDict(frozen=True)

    finding_id: str = Field(min_length=1)
    reason: str = Field(min_length=10)
    owner: str = Field(min_length=1)
    approved_by: str = Field(min_length=1)
    expires_at: datetime
    ticket_ref: str = ""

    @field_validator("finding_id", "reason", "owner", "approved_by")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank")
        return cleaned

    def is_expired(self, *, now: datetime | None = None) -> bool:
        """Return True if this formal waiver has expired at ``now``."""
        reference = now or datetime.now(UTC)
        expiry = self.expires_at
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=UTC)
        return expiry <= reference


class SeverityPolicy(BaseModel):
    """Explicit project-specific security & supply-chain release policy."""

    model_config = ConfigDict(frozen=True)

    policy_version: str = "1.0.0"
    blocking_severities: tuple[SeverityLevel, ...] = (
        SeverityLevel.CRITICAL,
        SeverityLevel.HIGH,
    )
    require_formal_waiver_for_critical: bool = True
    mandatory_scanners: tuple[str, ...] = ()
    allowed_licenses: tuple[str, ...] = (
        "MIT",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "PSF-2.0",
        "MPL-2.0",
        "Unlicense",
        "0BSD",
    )
    denied_licenses: tuple[str, ...] = (
        "AGPL-3.0",
        "AGPL-3.0-only",
        "AGPL-3.0-or-later",
        "GPL-3.0",
        "GPL-3.0-only",
        "GPL-3.0-or-later",
        "SSPL-1.0",
    )
    allowed_egress_hosts: tuple[str, ...] = (
        "localhost",
        "127.0.0.1",
        "api.github.com",
        "pypi.org",
        "registry.npmjs.org",
    )
    suppressions: tuple[FindingSuppression, ...] = ()
    critical_waivers: tuple[CriticalWaiver, ...] = ()


class ScannerExecutionRecord(BaseModel):
    """Provenance record for a scanner run, including exact version and mode."""

    model_config = ConfigDict(frozen=True)

    scanner_name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    status: ScannerStatus
    mode: str = Field(default="builtin_deterministic")
    duration_ms: float = Field(ge=0.0, default=0.0)
    executed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    detail: str = ""


class LinkedSecurityFinding(BaseModel):
    """Triaged security finding linked to code location and/or dependency."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    tool: str = Field(min_length=1)
    category: FindingCategory
    severity: SeverityLevel
    title: str = Field(min_length=1)
    location: str = ""
    code_ref: str | None = None
    dependency_ref: str | None = None
    triage_status: TriageStatus = TriageStatus.NON_BLOCKING
    remediation: str = ""
    suppression_ref: str | None = None
    waiver_ref: str | None = None


class SBOMComponent(BaseModel):
    """Normalized CycloneDX component entry."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1)
    version: str = "unspecified"
    ecosystem: str = "python"
    purl: str = ""
    license: str = "UNKNOWN"
    source_file: str = ""


class SBOMProvenanceDocument(BaseModel):
    """CycloneDX 1.5 SBOM combined with build/commit provenance."""

    model_config = ConfigDict(frozen=True)

    bom_format: str = "CycloneDX"
    spec_version: str = "1.5"
    project_slug: str
    build_revision: str
    commit_sha: str
    generated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    tool_name: str = "envior-security-supply-chain-verifier"
    tool_version: str = "1.0.0-p4-03"
    components: tuple[SBOMComponent, ...] = ()
    reused_capabilities: tuple[str, ...] = ()
    artifact_sha256: str = Field(min_length=64, max_length=64)

    def to_cyclonedx_dict(self) -> dict[str, Any]:
        """Export as CycloneDX 1.5 JSON structure with provenance metadata."""
        return {
            "bomFormat": self.bom_format,
            "specVersion": self.spec_version,
            "metadata": {
                "timestamp": self.generated_at,
                "tools": [{"name": self.tool_name, "version": self.tool_version}],
                "component": {
                    "name": self.project_slug,
                    "version": self.build_revision,
                    "properties": [
                        {"name": "envior:commit_sha", "value": self.commit_sha},
                        {"name": "envior:artifact_sha256", "value": self.artifact_sha256},
                    ],
                },
            },
            "components": [
                {
                    "type": "library",
                    "name": c.name,
                    "version": c.version,
                    "purl": c.purl,
                    "licenses": [{"license": {"id": c.license}}] if c.license else [],
                }
                for c in self.components
            ],
        }


class LicenseCheckResult(BaseModel):
    """Project and dependency license compliance summary."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    detected_project_license: str = "UNKNOWN"
    allowed_count: int = 0
    denied_licenses_found: tuple[str, ...] = ()
    unknown_license_components: tuple[str, ...] = ()


class ThreatModelEntry(BaseModel):
    """Single STRIDE threat identified across a project trust boundary."""

    model_config = ConfigDict(frozen=True)

    threat_id: str = Field(min_length=1)
    stride_category: str = Field(min_length=1)
    trust_boundary: str = Field(min_length=1)
    asset: str = Field(min_length=1)
    description: str = Field(min_length=1)
    mitigated: bool
    mitigation_evidence: str = ""
    severity: SeverityLevel = SeverityLevel.MEDIUM


class TrustBoundaryReview(BaseModel):
    """Project-specific threat model and trust-boundary review outcome."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    trust_boundaries: tuple[str, ...] = ()
    assets: tuple[str, ...] = ()
    threats: tuple[ThreatModelEntry, ...] = ()
    unmitigated_high_or_critical: int = 0


class SandboxIsolationCheckResult(BaseModel):
    """Verification of fail-closed sandbox isolation properties."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    secrets_stripped_from_env: bool
    symlink_escape_blocked: bool
    network_disabled_by_default: bool
    details: tuple[str, ...] = ()


class EgressCredentialCheckResult(BaseModel):
    """Verification of outbound egress policies and actor credential scopes."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    unapproved_egress_targets: tuple[str, ...] = ()
    ssrf_metadata_references: tuple[str, ...] = ()
    credential_scope_violations: tuple[str, ...] = ()


class HostileRepoCheckResult(BaseModel):
    """Results of prompt-injection and hostile-repository checks."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    prompt_injection_hits: tuple[str, ...] = ()
    hostile_repo_indicators: tuple[str, ...] = ()


class SecuritySupplyChainReport(BaseModel):
    """Complete repeatable P4-03 security and supply-chain verification report."""

    model_config = ConfigDict(frozen=True)

    project_slug: str
    build_revision: str
    commit_sha: str
    passed: bool
    release_blocked: bool
    blocking_reasons: tuple[str, ...] = ()
    policy: SeverityPolicy
    findings: tuple[LinkedSecurityFinding, ...] = ()
    expired_suppressions: tuple[str, ...] = ()
    expired_waivers: tuple[str, ...] = ()
    summary_by_severity: dict[str, int] = Field(default_factory=dict)
    summary_by_category: dict[str, int] = Field(default_factory=dict)
    scanners: tuple[ScannerExecutionRecord, ...] = ()
    sbom_provenance: SBOMProvenanceDocument
    license_check: LicenseCheckResult
    threat_model: TrustBoundaryReview
    sandbox_isolation: SandboxIsolationCheckResult
    egress_credential_check: EgressCredentialCheckResult
    hostile_repo_check: HostileRepoCheckResult
    reused_capabilities: tuple[str, ...] = ()
    artifact_sha256: str = Field(min_length=64, max_length=64)
    executed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_sarif(self) -> dict[str, Any]:
        """Export triaged findings as SARIF 2.1.0."""
        return {
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "ENVIOR Security & Supply-Chain Verifier",
                            "version": "1.0.0-p4-03",
                        }
                    },
                    "results": [
                        {
                            "ruleId": f.id,
                            "level": (
                                "error"
                                if f.severity in (SeverityLevel.CRITICAL, SeverityLevel.HIGH)
                                else "warning"
                            ),
                            "message": {"text": f"[{f.tool}/{f.category.value}] {f.title}"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": f.location or "unknown"}
                                    }
                                }
                            ],
                            "properties": {
                                "triage_status": f.triage_status.value,
                                "code_ref": f.code_ref,
                                "dependency_ref": f.dependency_ref,
                            },
                        }
                        for f in self.findings
                    ],
                }
            ],
        }
