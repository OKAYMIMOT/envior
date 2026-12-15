"""P4-06 — Release Decision and Evidence Dossier Data Models.

Defines canonical Pydantic v2 models for transparent release readiness:
- Requirement-to-evidence matrix
- Gate status and immutable artifacts
- Explicit, scoped, time-bound risk and waiver register
- Build provenance and reused L3-verified ENVIOR capabilities
- Deployment and rollback proof
- Known limitations
- Human approval records
- Deterministic release decision and user-facing summary
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from workers.testing.evidence_contract_verifier import (
    GateArtifact,
    GateStatus,
)

MAX_WAIVER_DURATION_DAYS = 90
_FORBIDDEN_WILDCARD_TARGETS = frozenset({"*", "all", "any", "global", "everything"})


class ReleaseDecisionStatus(StrEnum):
    """Final transparent verdict for a release candidate."""

    READY = "ready"
    READY_WITH_WAIVERS = "ready_with_waivers"
    PENDING_APPROVAL = "pending_approval"
    BLOCKED = "blocked"


class RequirementEvidenceStatus(StrEnum):
    """Verification outcome for a single requirement in the dossier matrix."""

    VERIFIED = "verified"
    WAIVED = "waived"
    FAILED = "failed"
    MISSING_EVIDENCE = "missing_evidence"


class RiskSeverity(StrEnum):
    """Severity classification for entries in the risk register."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RiskStatus(StrEnum):
    """Lifecycle state of a tracked release risk."""

    OPEN = "open"
    MITIGATED = "mitigated"
    ACCEPTED = "accepted"


class WaiverScopeType(StrEnum):
    """Entity type targeted by an explicit release waiver."""

    GATE = "gate"
    REQUIREMENT = "requirement"
    RISK = "risk"


class ApprovalDecision(StrEnum):
    """Decision state for a required human approval."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ReleaseGateRecord(BaseModel):
    """Normalized gate status and immutable evidence artifacts for the dossier."""

    model_config = ConfigDict(frozen=True)

    gate_id: str = Field(min_length=1)
    status: GateStatus
    mandatory: bool = True
    waivable: bool = False
    evidence_summary: str = Field(min_length=1)
    artifacts: list[GateArtifact] = Field(default_factory=list)
    artifact_hash: str = ""
    tool_name: str = ""
    tool_version: str = ""
    timestamp: str = ""


class RequirementInput(BaseModel):
    """Requirement entry mapped into the requirement-to-evidence matrix."""

    model_config = ConfigDict(frozen=True)

    requirement_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    priority: str = "must"
    mandatory: bool = True
    acceptance_criteria: list[str] = Field(default_factory=list)
    required_gates: list[str] = Field(default_factory=list)
    test_ids: list[str] = Field(default_factory=list)


class RequirementEvidenceRow(BaseModel):
    """Single row in the requirement-to-evidence traceability matrix."""

    model_config = ConfigDict(frozen=True)

    requirement_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    priority: str = "must"
    mandatory: bool = True
    acceptance_criteria: list[str] = Field(default_factory=list)
    required_gates: list[str] = Field(default_factory=list)
    passed_gates: list[str] = Field(default_factory=list)
    failed_gates: list[str] = Field(default_factory=list)
    missing_gates: list[str] = Field(default_factory=list)
    test_ids: list[str] = Field(default_factory=list)
    artifact_hashes: list[str] = Field(default_factory=list)
    waiver_id: str | None = None
    status: RequirementEvidenceStatus
    rationale: str = Field(min_length=1)


class RiskEntry(BaseModel):
    """Entry in the release risk register."""

    model_config = ConfigDict(frozen=True)

    risk_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    severity: RiskSeverity
    description: str = Field(min_length=1)
    mitigation: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    status: RiskStatus = RiskStatus.OPEN
    affected_gates: list[str] = Field(default_factory=list)
    affected_requirements: list[str] = Field(default_factory=list)


class ReleaseWaiver(BaseModel):
    """Explicit, scoped, and time-bound waiver for a gate, requirement, or risk."""

    model_config = ConfigDict(frozen=True)

    waiver_id: str = Field(min_length=1)
    scope_type: WaiverScopeType
    target_id: str = Field(min_length=1)
    scope_description: str = Field(min_length=10)
    justification: str = Field(min_length=10)
    approved_by: str = Field(min_length=1)
    issued_at: datetime
    expires_at: datetime
    mitigation_plan: str = Field(min_length=5)

    @field_validator("target_id")
    @classmethod
    def _reject_wildcard_target(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or normalized.lower() in _FORBIDDEN_WILDCARD_TARGETS or "*" in normalized:
            raise ValueError(
                "Waiver target_id must be explicitly scoped to a single gate, requirement, or risk (wildcards are forbidden)."
            )
        return normalized

    @model_validator(mode="after")
    def _validate_time_bounds(self) -> ReleaseWaiver:
        issued = self.issued_at
        expires = self.expires_at
        if issued.tzinfo is None:
            issued = issued.replace(tzinfo=UTC)
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires <= issued:
            raise ValueError("Waiver expires_at must be strictly after issued_at.")
        if expires - issued > timedelta(days=MAX_WAIVER_DURATION_DAYS):
            raise ValueError(
                f"Waiver duration cannot exceed {MAX_WAIVER_DURATION_DAYS} days."
            )
        return self

    def is_active_at(self, reference_time: datetime) -> bool:
        """Return True if the waiver is active and not expired at reference_time."""
        ref = reference_time if reference_time.tzinfo else reference_time.replace(tzinfo=UTC)
        issued = self.issued_at if self.issued_at.tzinfo else self.issued_at.replace(tzinfo=UTC)
        expires = self.expires_at if self.expires_at.tzinfo else self.expires_at.replace(tzinfo=UTC)
        return issued <= ref < expires


class WaiverEvaluation(BaseModel):
    """Audit record showing whether a waiver was active, expired, or rejected."""

    model_config = ConfigDict(frozen=True)

    waiver_id: str
    scope_type: WaiverScopeType
    target_id: str
    active: bool
    reason: str
    expires_at: str


class BuildProvenance(BaseModel):
    """Immutable build provenance recorded in the release dossier."""

    model_config = ConfigDict(frozen=True)

    build_id: str = Field(min_length=1)
    commit_sha: str = Field(min_length=7)
    branch: str = Field(min_length=1)
    built_at: datetime
    builder_identity: str = Field(min_length=1)
    source_repo: str = Field(min_length=1)
    artifact_digest_sha256: str = Field(min_length=64, max_length=64)
    dependencies_digest_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    environment: dict[str, str] = Field(default_factory=dict)
    reused_l3_capabilities: list[str] = Field(default_factory=list)


class DeploymentRollbackProof(BaseModel):
    """Evidence proving deployment health and verified rollback capability."""

    model_config = ConfigDict(frozen=True)

    environment: str = Field(min_length=1)
    deployment_id: str = Field(min_length=1)
    deployed_at: datetime
    health_verified: bool
    smoke_test_passed: bool
    rollback_tested: bool
    rollback_verified: bool
    rollback_target_version: str = Field(min_length=1)
    rollback_duration_seconds: float | None = Field(default=None, ge=0.0)
    artifact_hashes: list[str] = Field(default_factory=list)
    notes: str = ""

    @property
    def is_complete(self) -> bool:
        """Return True when both deployment health and rollback have been verified."""
        return (
            self.health_verified
            and self.smoke_test_passed
            and self.rollback_tested
            and self.rollback_verified
        )


class KnownLimitation(BaseModel):
    """Documented limitation included transparently in the release dossier."""

    model_config = ConfigDict(frozen=True)

    limitation_id: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    impact: str = Field(min_length=1)
    workaround: str = ""
    affected_requirements: list[str] = Field(default_factory=list)
    tracking_ref: str = ""


class HumanApprovalRecord(BaseModel):
    """Human approval requirement and recorded decision."""

    model_config = ConfigDict(frozen=True)

    approval_id: str = Field(min_length=1)
    role: str = Field(min_length=1)
    required_reason: str = Field(min_length=1)
    decision: ApprovalDecision = ApprovalDecision.PENDING
    approver: str | None = None
    decided_at: datetime | None = None
    comment: str = ""

    @model_validator(mode="after")
    def _validate_decision_fields(self) -> HumanApprovalRecord:
        if self.decision != ApprovalDecision.PENDING and not self.approver:
            raise ValueError("Non-pending human approval must record an approver.")
        return self


class HumanApprovalUpdateRequest(BaseModel):
    """API payload to record a human approval decision on an existing dossier."""

    approval_id: str = Field(min_length=1)
    decision: ApprovalDecision
    approver: str = Field(min_length=1)
    comment: str = ""


class ReleasePolicy(BaseModel):
    """Configurable release readiness policy."""

    model_config = ConfigDict(frozen=True)

    mandatory_gates: list[str] = Field(default_factory=list)
    require_deployment_rollback_proof: bool = True
    require_human_approval_for_waivers: bool = True
    require_human_approval_for_high_risk: bool = True
    require_explicit_human_approval: bool = False


class ReleaseDossierInput(BaseModel):
    """Canonical self-contained input snapshot used to build or regenerate a dossier."""

    model_config = ConfigDict(frozen=True)

    project_slug: str = Field(min_length=1)
    release_version: str = Field(min_length=1)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    requirements: list[RequirementInput] = Field(default_factory=list)
    gates: list[ReleaseGateRecord] = Field(default_factory=list)
    risks: list[RiskEntry] = Field(default_factory=list)
    waivers: list[ReleaseWaiver] = Field(default_factory=list)
    provenance: BuildProvenance
    deployment_rollback_proof: DeploymentRollbackProof | None = None
    known_limitations: list[KnownLimitation] = Field(default_factory=list)
    human_approvals: list[HumanApprovalRecord] = Field(default_factory=list)
    policy: ReleasePolicy = Field(default_factory=ReleasePolicy)


class UserFacingReleaseSummary(BaseModel):
    """Plain-language summary explaining what works, what does not, and what remains uncertain."""

    model_config = ConfigDict(frozen=True)

    headline: str = Field(min_length=1)
    what_works: list[str] = Field(default_factory=list)
    what_does_not_work: list[str] = Field(default_factory=list)
    what_remains_uncertain: list[str] = Field(default_factory=list)
    markdown_report: str = Field(min_length=1)


class ReleaseDecisionDossier(BaseModel):
    """Complete P4-06 release decision and evidence dossier."""

    model_config = ConfigDict(frozen=True)

    dossier_id: str = Field(min_length=1)
    project_slug: str = Field(min_length=1)
    release_version: str = Field(min_length=1)
    evaluated_at: str = Field(min_length=1)
    decision: ReleaseDecisionStatus
    is_ready: bool
    blocking_reasons: list[str] = Field(default_factory=list)
    requirement_matrix: list[RequirementEvidenceRow] = Field(default_factory=list)
    gate_records: dict[str, ReleaseGateRecord] = Field(default_factory=dict)
    mandatory_gates: list[str] = Field(default_factory=list)
    missing_mandatory_gates: list[str] = Field(default_factory=list)
    failed_mandatory_gates: list[str] = Field(default_factory=list)
    waived_gates: list[str] = Field(default_factory=list)
    risk_register: list[RiskEntry] = Field(default_factory=list)
    waivers: list[ReleaseWaiver] = Field(default_factory=list)
    waiver_evaluations: list[WaiverEvaluation] = Field(default_factory=list)
    provenance: BuildProvenance
    deployment_rollback_proof: DeploymentRollbackProof | None = None
    known_limitations: list[KnownLimitation] = Field(default_factory=list)
    human_approvals: list[HumanApprovalRecord] = Field(default_factory=list)
    human_approval_required: bool = False
    pending_approvals: list[str] = Field(default_factory=list)
    rejected_approvals: list[str] = Field(default_factory=list)
    user_summary: UserFacingReleaseSummary
    reused_l3_capabilities: dict[str, dict[str, str]] = Field(default_factory=dict)
    input_snapshot_sha256: str = Field(min_length=64, max_length=64)
    content_sha256: str = Field(min_length=64, max_length=64)
    canonical_input: dict[str, Any] = Field(default_factory=dict)


class DossierRegenerationCheck(BaseModel):
    """Result of independently regenerating a dossier from its canonical input snapshot."""

    model_config = ConfigDict(frozen=True)

    dossier_id: str
    reproducible: bool
    original_content_sha256: str
    regenerated_content_sha256: str
    decision_matches: bool
    differences: list[str] = Field(default_factory=list)
