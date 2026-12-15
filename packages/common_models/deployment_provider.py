"""Canonical schemas for P9-03 Deployment Provider Framework.

Reuses ENVIOR's existing ``EnvironmentName`` (``workers.deployment.environment_profiles``),
``SecretScope`` (``workers.security.secrets_management``), and ``GateCategory``
(``workers.security.approval_gates``) without duplicating core contracts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from workers.deployment.environment_profiles import EnvironmentName
from workers.security.secrets_management import SecretScope

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Hardened non-root container blueprint for generated deployment IaC templates",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 contracts for environments, secrets, cost estimates, and evidence",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Thin FastAPI control-plane routes for provider-agnostic deployments",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Ephemeral preview container packaging and health-check conventions",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Structured actor/approval attribution metadata for opt-in deployment gates",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured evidence and capability-matrix query schemas",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Opt-in feature-gated rollout and reversible deployment configuration",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Strict API boundary validation, idempotency, and credential redaction conventions",
    },
}


class DeploymentStatus(StrEnum):
    """Lifecycle states of a provider-managed deployment."""

    PLANNED = "planned"
    DEPLOYED = "deployed"
    PREVIEW = "preview"
    VERIFIED = "verified"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class IaCFormat(StrEnum):
    """Supported infrastructure-as-code template formats."""

    TERRAFORM_HCL = "terraform_hcl"
    DOCKER_COMPOSE = "docker_compose"
    KNATIVE_YAML = "knative_yaml"


class SecretContract(BaseModel):
    """Scoped secret requirement for a deployment environment (never holds raw values)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    required: bool = True
    allowed_scopes: list[SecretScope] = Field(default_factory=lambda: [SecretScope.EXECUTION])
    target_env_var: str | None = None
    description: str = ""

    @field_validator("allowed_scopes")
    @classmethod
    def _enforce_no_log_or_export_scopes(cls, scopes: list[SecretScope]) -> list[SecretScope]:
        disallowed = {SecretScope.LOG, SecretScope.PROMPT, SecretScope.ARTIFACT, SecretScope.EXPORT}
        bad = [s.value for s in scopes if s in disallowed]
        if bad:
            raise ValueError(
                f"Secret contract may not allow non-execution exposure scopes: {', '.join(bad)}"
            )
        if not scopes:
            raise ValueError("Secret contract must include at least SecretScope.EXECUTION")
        return scopes


class EnvironmentContract(BaseModel):
    """Provider-agnostic environment, runtime, and secret contract for a project."""

    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=128)
    environment: EnvironmentName
    image_ref: str = Field(min_length=1, max_length=256)
    port: int = Field(default=8000, ge=1, le=65535)
    cpu_units: int = Field(default=256, ge=64, le=16384)
    memory_mb: int = Field(default=512, ge=128, le=65536)
    replicas: int = Field(default=1, ge=1, le=100)
    health_check_path: str = Field(default="/health", min_length=1)
    smoke_paths: list[str] = Field(default_factory=lambda: ["/health"])
    env_vars: dict[str, str] = Field(default_factory=dict)
    secrets: list[SecretContract] = Field(default_factory=list)
    opt_in_enabled: bool = False
    region: str = "us-west-2"
    preview_ttl_minutes: int = Field(default=60, ge=5, le=1440)


class ProviderCapabilities(BaseModel):
    """Capability declaration for a single deployment provider."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str
    display_name: str
    supports_preview: bool
    supports_rollback: bool
    supports_autoscaling: bool
    supports_zero_downtime: bool
    iac_formats: list[IaCFormat]
    supported_environments: list[EnvironmentName]
    secret_backend: str
    max_preview_ttl_minutes: int = Field(ge=1)
    estimated_cold_start_ms: int = Field(ge=0)


class ProviderCapabilityMatrix(BaseModel):
    """Comparison matrix across all registered deployment providers."""

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    providers: list[ProviderCapabilities]
    l3_capabilities_reused: list[str] = Field(
        default_factory=lambda: list(L3_VERIFIED_CAPABILITIES.keys())
    )


class IaCArtifact(BaseModel):
    """Generated infrastructure-as-code template artifact (guaranteed secret-free)."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str
    project_id: str
    environment: EnvironmentName
    release_version: str
    iac_format: IaCFormat
    filename: str
    content: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CostLineItem(BaseModel):
    """Single cost component in a pre-deployment estimate."""

    model_config = ConfigDict(extra="forbid")

    category: str
    description: str
    monthly_usd: float = Field(ge=0.0)


class CostEstimate(BaseModel):
    """Pre-deployment cost estimate for a provider + environment contract."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str
    project_id: str
    environment: EnvironmentName
    currency: str = "USD"
    hourly_usd: float = Field(ge=0.0)
    monthly_usd: float = Field(ge=0.0)
    line_items: list[CostLineItem] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


class CheckResult(BaseModel):
    """Result of an individual health or smoke check."""

    model_config = ConfigDict(extra="forbid")

    check_type: str  # "health" or "smoke"
    endpoint: str
    passed: bool
    status_code: int = Field(ge=0, le=599)
    latency_ms: float = Field(ge=0.0)
    detail: str = ""
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SmokeVerificationEvidence(BaseModel):
    """Retained health and smoke-test verification evidence for a deployment revision."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    deployment_id: str
    revision_id: str
    provider_id: str
    overall_passed: bool
    health_check: CheckResult
    smoke_checks: list[CheckResult] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RollbackEvidence(BaseModel):
    """Retained rollback audit and verification evidence."""

    model_config = ConfigDict(extra="forbid")

    rollback_id: str
    deployment_id: str
    provider_id: str
    from_revision: str
    to_revision: str
    actor_id: str
    approval_id: str
    reason: str
    succeeded: bool
    post_rollback_verification: SmokeVerificationEvidence | None = None
    logs: list[str] = Field(default_factory=list)
    rolled_back_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DeploymentRecord(BaseModel):
    """Canonical record of a deployment or preview deployment."""

    model_config = ConfigDict(extra="forbid")

    deployment_id: str
    provider_id: str
    project_id: str
    environment: EnvironmentName
    revision_id: str
    release_version: str
    is_preview: bool = False
    status: DeploymentStatus
    endpoint_url: str
    actor_id: str
    approval_id: str
    secret_names_bound: list[str] = Field(default_factory=list)
    iac_artifact: IaCArtifact
    cost_estimate: CostEstimate
    verification_evidence: list[SmokeVerificationEvidence] = Field(default_factory=list)
    rollback_history: list[RollbackEvidence] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DeploymentEvidenceBundle(BaseModel):
    """Consolidated retained smoke-test and rollback evidence for a deployment."""

    model_config = ConfigDict(extra="forbid")

    deployment_id: str
    provider_id: str
    project_id: str
    current_revision: str
    status: DeploymentStatus
    smoke_evidence: list[SmokeVerificationEvidence] = Field(default_factory=list)
    rollback_evidence: list[RollbackEvidence] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# FastAPI request models
# ---------------------------------------------------------------------------


class RegisterSecretRequest(BaseModel):
    """Register a scoped secret in the deployment secret vault."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    value: str = Field(min_length=1)


class DeploymentApprovalCreateRequest(BaseModel):
    """Request human approval for an opt-in deployment or rollback."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1)
    actor_id: str = Field(min_length=1)
    resource: str = Field(min_length=1)
    environment: EnvironmentName = EnvironmentName.SANDBOX
    reason: str = ""
    amount_usd: float | None = Field(default=None, ge=0.0)


class DeploymentApprovalDecisionRequest(BaseModel):
    """Approve or deny a pending deployment approval request."""

    model_config = ConfigDict(extra="forbid")

    approver_id: str = Field(min_length=1)
    approver_role: str = "reviewer"
    note: str = ""


class IaCGenerateRequest(BaseModel):
    """Generate IaC template for a target provider and environment contract."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(min_length=1)
    contract: EnvironmentContract
    release_version: str = Field(default="0.1.0", min_length=1)


class CostEstimateRequest(BaseModel):
    """Estimate monthly and hourly deployment cost for a provider."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(min_length=1)
    contract: EnvironmentContract


class DeployRequest(BaseModel):
    """Execute an opt-in, approval-gated deployment or preview deployment."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(min_length=1)
    contract: EnvironmentContract
    release_version: str = Field(default="0.1.0", min_length=1)
    actor_id: str = Field(min_length=1)
    approval_id: str | None = None
    is_preview: bool = False


class RollbackRequest(BaseModel):
    """Roll back an existing deployment to a previous revision."""

    model_config = ConfigDict(extra="forbid")

    target_revision: str = Field(min_length=1)
    actor_id: str = Field(min_length=1)
    approval_id: str | None = None
    reason: str = Field(default="Operator-initiated rollback", min_length=1)


class SmokeCheckRequest(BaseModel):
    """Run health and smoke checks against an existing deployment."""

    model_config = ConfigDict(extra="forbid")

    extra_endpoints: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
