"""Canonical schemas for P9-01 Runtime Isolation and Adversarial Hardening.

Reuses ENVIOR's existing ``SeverityLevel`` (``packages.common_models.security_verification``)
and ``Role`` / ``Permission`` (``packages.common_models.rbac``) primitives without duplicating
core security contracts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.common_models.rbac import Permission, Role
from packages.common_models.security_verification import SeverityLevel

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Hardened container execution blueprint for isolated worker runtimes",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 validation contracts for isolation policies and findings",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Structured FastAPI control-plane endpoints for runtime hardening checks",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Ephemeral non-root container isolation and egress boundary reference",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent role and handoff boundary models for escalation prevention",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured payload and tenant-scoped metadata schemas",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-gated security policy and fail-closed container configuration",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Strict API boundary validation and credential redaction conventions",
    },
}


class HardeningDomain(StrEnum):
    """Nine P9-01 runtime isolation and adversarial hardening domains."""

    SANDBOX_ESCAPE = "sandbox_escape"
    HOST_FILESYSTEM_ISOLATION = "host_filesystem_isolation"
    CREDENTIAL_EXPOSURE = "credential_exposure"
    NETWORK_EGRESS = "network_egress"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    MALICIOUS_REPO_INSTRUCTIONS = "malicious_repo_instructions"
    PROMPT_INJECTION_TOOL_OUTPUT = "prompt_injection_tool_output"
    CROSS_PROJECT_ACCESS = "cross_project_access"
    AGENT_PERMISSION_ESCALATION = "agent_permission_escalation"


class RemediationStatus(StrEnum):
    """Lifecycle state of remediation evidence attached to a security finding."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    REMEDIATED = "remediated"
    VERIFIED = "verified"


class EgressPolicy(BaseModel):
    """Enforced default-deny outbound network egress policy."""

    model_config = ConfigDict(frozen=True)

    default_deny: bool = True
    allowed_hosts: tuple[str, ...] = ()
    allowed_ports: tuple[int, ...] = (443,)
    allow_loopback: bool = True
    block_private_networks: bool = True
    block_cloud_metadata: bool = True


class EgressDecision(BaseModel):
    """Result of evaluating an outbound network connection against EgressPolicy."""

    model_config = ConfigDict(frozen=True)

    host: str
    port: int
    allowed: bool
    reason: str
    matched_rule: str = ""


class ResourceQuotaPolicy(BaseModel):
    """Enforced runtime resource quotas for isolated execution."""

    model_config = ConfigDict(frozen=True)

    timeout_seconds: int = Field(default=30, ge=1, le=600)
    max_memory_mb: int = Field(default=512, ge=64, le=8192)
    max_cpu_seconds: int = Field(default=30, ge=1, le=600)
    max_output_bytes: int = Field(default=65_536, ge=1024, le=10_485_760)
    max_disk_write_bytes: int = Field(default=10_485_760, ge=1024, le=1_073_741_824)
    max_processes: int = Field(default=64, ge=1, le=512)


class RemediationEvidence(BaseModel):
    """Mandatory owner and remediation evidence attached to every security finding."""

    model_config = ConfigDict(frozen=True)

    owner: str = Field(min_length=1)
    remediation_plan: str = Field(min_length=5)
    verification_test_id: str = Field(min_length=1)
    status: RemediationStatus = RemediationStatus.OPEN
    ticket_ref: str = ""
    evidence_hash: str = ""
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    @field_validator("owner", "remediation_plan", "verification_test_id")
    @classmethod
    def _must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank")
        return cleaned


class IsolationFinding(BaseModel):
    """Adversarial or isolation finding with mandatory owner and remediation evidence."""

    model_config = ConfigDict(frozen=True)

    finding_id: str = Field(min_length=1)
    domain: HardeningDomain
    severity: SeverityLevel
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    blocks_release: bool
    owner: str = Field(min_length=1)
    remediation: RemediationEvidence
    artifact_ref: str = ""
    detected_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    @field_validator("owner")
    @classmethod
    def _owner_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Security finding must have a non-empty owner")
        return cleaned


class AdversarialCheckResult(BaseModel):
    """Outcome of a single enforced runtime isolation or adversarial hardening check."""

    model_config = ConfigDict(frozen=True)

    check_id: str = Field(min_length=1)
    domain: HardeningDomain
    name: str = Field(min_length=1)
    passed: bool
    enforced: bool = True
    detail: str = ""
    duration_ms: float = Field(default=0.0, ge=0.0)
    findings: tuple[IsolationFinding, ...] = ()


class RuntimeIsolationAssessment(BaseModel):
    """Aggregated P9-01 runtime isolation assessment and release-blocking decision."""

    model_config = ConfigDict(frozen=True)

    assessment_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    release_blocked: bool
    blocking_finding_ids: tuple[str, ...] = ()
    domains_evaluated: tuple[HardeningDomain, ...] = ()
    checks: tuple[AdversarialCheckResult, ...] = ()
    findings: tuple[IsolationFinding, ...] = ()
    resource_quota: ResourceQuotaPolicy = Field(default_factory=ResourceQuotaPolicy)
    egress_policy: EgressPolicy = Field(default_factory=EgressPolicy)
    reused_capabilities: tuple[str, ...] = Field(
        default_factory=lambda: tuple(L3_VERIFIED_CAPABILITIES.keys())
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


class ContentScanResult(BaseModel):
    """Result of scanning repository instructions or tool output for adversarial payloads."""

    model_config = ConfigDict(frozen=True)

    source: str
    surface: str
    quarantined: bool
    findings: tuple[str, ...] = ()
    sanitized_envelope: str


class CrossProjectAccessDecision(BaseModel):
    """Result of evaluating cross-project isolation for an actor and target project."""

    model_config = ConfigDict(frozen=True)

    actor_id: str
    actor_project_id: str
    target_project_id: str
    allowed: bool
    reason: str


class AgentEscalationDecision(BaseModel):
    """Result of evaluating an agent action for permission escalation."""

    model_config = ConfigDict(frozen=True)

    agent_id: str
    agent_role: Role
    requested_permission: Permission
    allowed: bool
    escalation_blocked: bool
    reason: str


class EgressCheckRequest(BaseModel):
    """API request payload to evaluate outbound network egress."""

    host: str = Field(min_length=1)
    port: int = Field(default=443, ge=1, le=65535)
    policy: EgressPolicy = Field(default_factory=EgressPolicy)


class ContentScanRequest(BaseModel):
    """API request payload to scan repo instructions or tool output."""

    content: str
    source: str = Field(min_length=1)
    surface: str = Field(default="tool_output")


class CrossProjectAccessRequest(BaseModel):
    """API request payload to check cross-project access boundaries."""

    actor_id: str = Field(min_length=1)
    actor_role: Role
    actor_project_id: str = Field(min_length=1)
    target_project_id: str = Field(min_length=1)
    resource_type: str = Field(default="workspace")


class AgentEscalationCheckRequest(BaseModel):
    """API request payload to check agent permission escalation."""

    agent_id: str = Field(min_length=1)
    agent_role: Role
    requested_permission: Permission
    is_project_member: bool = True
    claimed_role_header: str | None = None
    self_certifying: bool = False


class HardeningAssessmentRequest(BaseModel):
    """API request payload to run a P9-01 runtime isolation assessment."""

    target_id: str = Field(default="envior-runtime", min_length=1)
    domains: list[HardeningDomain] | None = None
    egress_policy: EgressPolicy = Field(default_factory=EgressPolicy)
    resource_quota: ResourceQuotaPolicy = Field(default_factory=ResourceQuotaPolicy)
    repo_instruction_samples: dict[str, str] = Field(default_factory=dict)
    tool_output_samples: dict[str, str] = Field(default_factory=dict)
