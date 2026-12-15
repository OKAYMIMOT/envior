"""P10-05 — Portfolio-wide capability transfer data models.

Defines typed Pydantic v2 contracts for transferring proven capabilities across
distinct projects while preserving source provenance, license obligations,
compatibility validation, configuration/schema migration requirements, security
checks, and independent destination verification.

Reuses existing ENVIOR primitives:
- `packages.common_models.capability_contract` (`CapabilityContract`, `CapabilityProvenance`, ...)
- `packages.common_models.knowledge_graph` (`ProvenanceRecord`, `ProvenanceSourceType`)

Reuses L3-verified ENVIOR capabilities:
- instructor-container-blueprint
- instructor-data-models
- instructor-api-subsystem
- resend-python-container-blueprint
- openai-swarm-data-models
- qdrant-client-data-models
- unleash-client-python-container-blueprint
- stripe-python-api-subsystem
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.common_models.capability_contract import CapabilityContract
from packages.common_models.knowledge_graph import ProvenanceRecord


def _utcnow() -> datetime:
    return datetime.now(UTC)


L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized destination sandbox blueprint for isolated post-transfer verification.",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 contracts for transfer evaluations, migrations, and verification.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane endpoints for portfolio capability transfer and lineage.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Transfer audit and security/license gate alert notification payload structure.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Cross-project ownership, actor attribution, and independent verifier metadata.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Deterministic SHA-256 provenance fingerprinting and lineage indexing.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy-gated transfer rollout and destination permission boundary enforcement.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Project dependency and operational configuration diff accounting.",
    },
}


class TransferStatus(StrEnum):
    """Lifecycle states of a cross-project capability transfer."""

    EVALUATED = "evaluated"
    BLOCKED = "blocked"
    TRANSFERRED = "transferred"
    VERIFIED = "verified"
    VERIFICATION_FAILED = "verification_failed"
    ROLLED_BACK = "rolled_back"


class CheckOutcome(StrEnum):
    """Outcome of an individual pre-transfer gate check."""

    PASSED = "passed"
    WARNING = "warning"
    FAILED = "failed"


class LicensePolicyMode(StrEnum):
    """Destination project license compliance policy."""

    PERMISSIVE_ONLY = "permissive_only"
    ALLOW_WEAK_COPYLEFT = "allow_weak_copyleft"
    ALLOW_ALL_OSI = "allow_all_osi"


class LicenseCategory(StrEnum):
    """Normalized SPDX license category."""

    PERMISSIVE = "permissive"
    WEAK_COPYLEFT = "weak_copyleft"
    STRONG_COPYLEFT = "strong_copyleft"
    RESTRICTED_OR_UNKNOWN = "restricted_or_unknown"


class SecurityRiskLevel(StrEnum):
    """Aggregate security risk rating for a capability transfer."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SchemaMigrationSpec(BaseModel):
    """Schema migration required when adopting a capability in a destination project."""

    model_config = ConfigDict(extra="forbid")

    migration_id: str = Field(min_length=1, max_length=128)
    target_table: str = Field(min_length=1, max_length=128)
    operation: str = Field(min_length=1, max_length=128)
    breaking: bool = False
    reversible: bool = True
    up_step: str = Field(min_length=1, max_length=1000)
    down_step: str = Field(default="", max_length=1000)


class SecurityAdvisory(BaseModel):
    """Known security advisory or vulnerability attached to a capability."""

    model_config = ConfigDict(extra="forbid")

    advisory_id: str = Field(min_length=1, max_length=128)
    severity: SecurityRiskLevel
    summary: str = Field(min_length=1, max_length=512)
    mitigated: bool = False


class ProjectProfile(BaseModel):
    """Target or source project metadata used for transfer compatibility and policy checks."""

    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=256)
    owner_team: str = Field(default="platform", max_length=128)
    runtime: str = Field(default="python3.12", max_length=128)
    languages: list[str] = Field(default_factory=lambda: ["python"])
    frameworks: list[str] = Field(default_factory=list)
    stack: list[str] = Field(default_factory=list)
    dependencies: dict[str, str] = Field(default_factory=dict)
    installed_capabilities: list[str] = Field(default_factory=list)
    env_vars: list[str] = Field(default_factory=list)
    configuration: dict[str, str] = Field(default_factory=dict)
    schema_tables: list[str] = Field(default_factory=list)
    schema_version: str = Field(default="1.0.0", max_length=64)
    license_policy: LicensePolicyMode = LicensePolicyMode.PERMISSIVE_ONLY
    allowed_permissions: list[str] = Field(default_factory=list)
    disallowed_permissions: list[str] = Field(default_factory=list)
    data_classification: str = Field(default="internal", max_length=64)
    security_controls: list[str] = Field(default_factory=list)
    registered_at: datetime = Field(default_factory=_utcnow)


class ProjectCapabilityRecord(BaseModel):
    """A capability registered inside a specific project with provenance and migration metadata."""

    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=128)
    contract: CapabilityContract
    schema_migrations: list[SchemaMigrationSpec] = Field(default_factory=list)
    security_advisories: list[SecurityAdvisory] = Field(default_factory=list)
    origin_transfer_id: str | None = None
    lineage_projects: list[str] = Field(default_factory=list)
    destination_verified: bool = True
    verification_evidence_refs: list[str] = Field(default_factory=list)
    registered_at: datetime = Field(default_factory=_utcnow)


class ProvenanceCheckResult(BaseModel):
    """Result of verifying immutable source provenance and transfer lineage."""

    outcome: CheckOutcome
    source_repo: str = ""
    source_commit: str = ""
    source_file_count: int = 0
    lineage_chain: list[str] = Field(default_factory=list)
    fingerprint_sha256: str = ""
    issues: list[str] = Field(default_factory=list)


class LicenseCheckResult(BaseModel):
    """Result of verifying license obligations against destination project policy."""

    outcome: CheckOutcome
    detected_license: str
    category: LicenseCategory
    policy_mode: LicensePolicyMode
    obligations: list[str] = Field(default_factory=list)
    attribution_notice: str = ""
    issues: list[str] = Field(default_factory=list)


class CompatibilityCheckResult(BaseModel):
    """Result of checking runtime, dependency, conflict, and adapter compatibility."""

    outcome: CheckOutcome
    runtime_match: bool = True
    language_matches: list[str] = Field(default_factory=list)
    framework_matches: list[str] = Field(default_factory=list)
    dependency_conflicts: list[str] = Field(default_factory=list)
    capability_conflicts: list[str] = Field(default_factory=list)
    required_adapters: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class ConfigDiffEntry(BaseModel):
    """Configuration difference between capability defaults and destination project."""

    key: str
    capability_default: str
    destination_value: str | None = None
    action: str


class MigrationCheckResult(BaseModel):
    """Result of analyzing configuration differences and schema migration requirements."""

    outcome: CheckOutcome
    missing_env_vars: list[str] = Field(default_factory=list)
    config_diffs: list[ConfigDiffEntry] = Field(default_factory=list)
    required_schema_migrations: list[SchemaMigrationSpec] = Field(default_factory=list)
    breaking_migrations: list[str] = Field(default_factory=list)
    all_reversible: bool = True
    issues: list[str] = Field(default_factory=list)


class SecurityCheckResult(BaseModel):
    """Result of checking permissions, data access, trust assumptions, and advisories."""

    outcome: CheckOutcome
    new_permissions: list[str] = Field(default_factory=list)
    disallowed_permissions: list[str] = Field(default_factory=list)
    data_access_scopes: list[str] = Field(default_factory=list)
    trust_assumptions: list[str] = Field(default_factory=list)
    blocking_advisories: list[str] = Field(default_factory=list)
    risk_level: SecurityRiskLevel = SecurityRiskLevel.LOW
    issues: list[str] = Field(default_factory=list)


class TransferEvaluationReport(BaseModel):
    """Composite pre-transfer evaluation across all five governance checks."""

    source_project_id: str
    destination_project_id: str
    capability_name: str
    capability_version: str
    overall_outcome: CheckOutcome
    transferable: bool
    provenance: ProvenanceCheckResult
    license: LicenseCheckResult
    compatibility: CompatibilityCheckResult
    migration: MigrationCheckResult
    security: SecurityCheckResult
    blocking_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=_utcnow)


class DestinationVerificationRecord(BaseModel):
    """Independent verification evidence captured inside the destination project."""

    verification_id: str
    transfer_id: str
    destination_project_id: str
    verifier_id: str = Field(min_length=1, max_length=128)
    independent_from_source: bool
    tests_passed: bool
    test_command: str = Field(min_length=1, max_length=512)
    test_summary: str = Field(default="", max_length=1000)
    checks_run: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    verdict: CheckOutcome
    verified_at: datetime = Field(default_factory=_utcnow)


class TransferAuditEntry(BaseModel):
    """Immutable audit log entry for a capability transfer lifecycle event."""

    timestamp: datetime = Field(default_factory=_utcnow)
    actor: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=128)
    detail: str = Field(default="", max_length=1000)


class CapabilityTransferRecord(BaseModel):
    """Full record of a portfolio-wide capability transfer between two projects."""

    transfer_id: str
    source_project_id: str
    destination_project_id: str
    capability_name: str
    capability_version: str
    status: TransferStatus
    provenance_record: ProvenanceRecord
    evaluation: TransferEvaluationReport
    applied_config_overrides: dict[str, str] = Field(default_factory=dict)
    applied_env_vars: list[str] = Field(default_factory=list)
    applied_migration_ids: list[str] = Field(default_factory=list)
    destination_verification: DestinationVerificationRecord | None = None
    audit_trail: list[TransferAuditEntry] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class CapabilityLineageView(BaseModel):
    """Portfolio-wide lineage view for a capability across projects."""

    capability_name: str
    origin_projects: list[str] = Field(default_factory=list)
    adopted_projects: list[str] = Field(default_factory=list)
    verified_projects: list[str] = Field(default_factory=list)
    transfers: list[dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# API Request Contracts
# ---------------------------------------------------------------------------


class RegisterProjectProfileRequest(BaseModel):
    """Request to register or update a project profile in the transfer registry."""

    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=256)
    owner_team: str = Field(default="platform", max_length=128)
    runtime: str = Field(default="python3.12", max_length=128)
    languages: list[str] = Field(default_factory=lambda: ["python"])
    frameworks: list[str] = Field(default_factory=list)
    stack: list[str] = Field(default_factory=list)
    dependencies: dict[str, str] = Field(default_factory=dict)
    installed_capabilities: list[str] = Field(default_factory=list)
    env_vars: list[str] = Field(default_factory=list)
    configuration: dict[str, str] = Field(default_factory=dict)
    schema_tables: list[str] = Field(default_factory=list)
    schema_version: str = Field(default="1.0.0", max_length=64)
    license_policy: LicensePolicyMode = LicensePolicyMode.PERMISSIVE_ONLY
    allowed_permissions: list[str] = Field(default_factory=list)
    disallowed_permissions: list[str] = Field(default_factory=list)
    data_classification: str = Field(default="internal", max_length=64)
    security_controls: list[str] = Field(default_factory=list)


class RegisterProjectCapabilityRequest(BaseModel):
    """Request to register a proven capability on a source project."""

    model_config = ConfigDict(extra="forbid")

    contract: CapabilityContract
    schema_migrations: list[SchemaMigrationSpec] = Field(default_factory=list)
    security_advisories: list[SecurityAdvisory] = Field(default_factory=list)


class EvaluateTransferRequest(BaseModel):
    """Request to evaluate transferring a capability from source to destination project."""

    model_config = ConfigDict(extra="forbid")

    source_project_id: str = Field(min_length=1, max_length=128)
    destination_project_id: str = Field(min_length=1, max_length=128)
    capability_name: str = Field(min_length=1, max_length=128)
    config_overrides: dict[str, str] = Field(default_factory=dict)
    provided_env_vars: list[str] = Field(default_factory=list)
    allow_breaking_migrations: bool = False


class ExecuteTransferRequest(EvaluateTransferRequest):
    """Request to execute a portfolio-wide capability transfer."""

    actor: str = Field(default="portfolio-operator", min_length=1, max_length=128)
    accept_warnings: bool = True
    apply_migrations: bool = True


class VerifyDestinationTransferRequest(BaseModel):
    """Request to record independent verification in the destination project."""

    model_config = ConfigDict(extra="forbid")

    verifier_id: str = Field(min_length=1, max_length=128)
    independent_from_source: bool = True
    tests_passed: bool
    test_command: str = Field(min_length=1, max_length=512)
    test_summary: str = Field(default="", max_length=1000)
    checks_run: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)

    @field_validator("verifier_id", "test_command")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank.")
        return cleaned


class RollbackTransferRequest(BaseModel):
    """Request to roll back a transferred capability from the destination project."""

    model_config = ConfigDict(extra="forbid")

    actor: str = Field(default="portfolio-operator", min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=512)
