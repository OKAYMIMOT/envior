"""P6-07 — Verification Center Data Models.

Makes product quality understandable at a glance by projecting independent
verifier records (P4-01) and release decision dossiers (P4-06) into:
- Requirement-to-gate traceability matrix with explicit passed/failed/not_run/waived states
- Inspectable evidence viewer index (screenshots, traces, logs, reports)
- Defect register with severity and actionable remediation links
- Transparent release readiness explanation where no aggregate score hides critical failures
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.common_models.release_dossier import (
    ReleaseDecisionDossier,
    ReleaseDecisionStatus,
    ReleaseGateRecord,
    ReleaseWaiver,
    RequirementInput,
    RiskEntry,
    RiskSeverity,
)
from workers.testing.evidence_contract_verifier import (
    BuilderClaim,
    GateArtifact,
    GateCheckResult,
    GateStatus,
)


class CanonicalVerificationStatus(StrEnum):
    """Canonical six-state verification status (UI-12 Master Spec Section 7.6).

    Never collapse NOT_RUN, BLOCKED, WAIVED, or STALE into PASS.
    """

    PASS = "PASS"
    FAIL = "FAIL"
    NOT_RUN = "NOT_RUN"
    BLOCKED = "BLOCKED"
    WAIVED = "WAIVED"
    STALE = "STALE"


class VerificationGateState(StrEnum):
    """Explicit six-state verification status displayed in the Verification Center."""

    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"
    BLOCKED = "blocked"
    WAIVED = "waived"
    STALE = "stale"

    def to_canonical(self) -> CanonicalVerificationStatus:
        """Map internal snake_case gate state to canonical Section 7.6 status."""
        mapping = {
            VerificationGateState.PASSED: CanonicalVerificationStatus.PASS,
            VerificationGateState.FAILED: CanonicalVerificationStatus.FAIL,
            VerificationGateState.NOT_RUN: CanonicalVerificationStatus.NOT_RUN,
            VerificationGateState.BLOCKED: CanonicalVerificationStatus.BLOCKED,
            VerificationGateState.WAIVED: CanonicalVerificationStatus.WAIVED,
            VerificationGateState.STALE: CanonicalVerificationStatus.STALE,
        }
        return mapping[self]


class EvidenceArtifactKind(StrEnum):
    """Categorized evidence types supported by the Verification Center viewer."""

    SCREENSHOT = "screenshot"
    TRACE = "trace"
    LOG = "log"
    REPORT = "report"
    OTHER = "other"


class DefectSeverity(StrEnum):
    """Severity levels for verification defects."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class QualityHeadlineState(StrEnum):
    """Top-level honest quality banner state (never masked by aggregate percentages)."""

    CRITICAL_FAILURE = "critical_failure"
    BLOCKED = "blocked"
    PENDING_APPROVAL = "pending_approval"
    READY_WITH_WAIVERS = "ready_with_waivers"
    VERIFIED_READY = "verified_ready"


class EvidenceViewerItem(BaseModel):
    """Inspectable evidence artifact linked to one or more gates/requirements."""

    model_config = ConfigDict(frozen=True)

    artifact_id: str = Field(min_length=1)
    gate_id: str = Field(min_length=1)
    requirement_ids: list[str] = Field(default_factory=list)
    kind: EvidenceArtifactKind
    name: str = Field(min_length=1)
    path: str | None = None
    media_type: str = "application/json"
    sha256: str = Field(min_length=64, max_length=64)
    size_bytes: int = Field(default=0, ge=0)
    preview_text: str = ""
    content_url: str = Field(min_length=1)
    verifier_tool: str = ""
    verifier_version: str = ""
    recorded_at: str = ""


class VerificationDefectInput(BaseModel):
    """Explicit defect record submitted alongside independent verifier results."""

    model_config = ConfigDict(frozen=True)

    defect_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    severity: DefectSeverity
    gate_id: str = Field(min_length=1)
    requirement_ids: list[str] = Field(default_factory=list)
    description: str = Field(min_length=1)
    remediation_summary: str = Field(min_length=1)
    remediation_link: str = Field(min_length=1)
    artifact_ids: list[str] = Field(default_factory=list)
    blocking: bool = True


class VerificationDefect(BaseModel):
    """Normalized defect displayed in the Verification Center with remediation link."""

    model_config = ConfigDict(frozen=True)

    defect_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    severity: DefectSeverity
    gate_id: str = Field(min_length=1)
    requirement_ids: list[str] = Field(default_factory=list)
    description: str = Field(min_length=1)
    remediation_summary: str = Field(min_length=1)
    remediation_link: str = Field(min_length=1)
    artifact_ids: list[str] = Field(default_factory=list)
    blocking: bool = True
    waived: bool = False
    waiver_id: str | None = None
    source: str = "independent_verifier"


class RequirementGateCell(BaseModel):
    """Single cell in the requirement-to-gate matrix."""

    model_config = ConfigDict(frozen=True)

    requirement_id: str = Field(min_length=1)
    gate_id: str = Field(min_length=1)
    state: VerificationGateState
    mandatory: bool = True
    evidence_summary: str = Field(min_length=1)
    artifact_ids: list[str] = Field(default_factory=list)
    artifact_hash: str = ""
    waiver_id: str | None = None
    tool_name: str = ""
    tool_version: str = ""
    timestamp: str = ""
    from_independent_verifier: bool = True


class RequirementMatrixRow(BaseModel):
    """Row in the requirement-to-gate matrix showing state and evidence links."""

    model_config = ConfigDict(frozen=True)

    requirement_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    priority: str = "must"
    mandatory: bool = True
    acceptance_criteria: list[str] = Field(default_factory=list)
    overall_state: VerificationGateState
    gate_cells: list[RequirementGateCell] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    defect_ids: list[str] = Field(default_factory=list)
    waiver_id: str | None = None
    rationale: str = Field(min_length=1)


class BuildEnvironmentIdentity(BaseModel):
    """Environment and commit/build identity for reproducible verification (UI-12)."""

    model_config = ConfigDict(frozen=True)

    commit_sha: str = Field(default="unknown", min_length=1)
    build_id: str = Field(default="unknown", min_length=1)
    environment_name: str = Field(default="sandbox", min_length=1)
    environment_kind: str = Field(default="isolated-poc-lab", min_length=1)
    branch: str = Field(default="main", min_length=1)
    config_hash: str = ""


class ReproducibilityInfo(BaseModel):
    """Reproducibility contract for an independent verification gate (UI-12)."""

    model_config = ConfigDict(frozen=True)

    command: str = Field(default="", max_length=1000)
    working_dir: str = "."
    tool_name: str = ""
    tool_version: str = ""
    agent_actor: str = "independent-verifier"
    artifact_sha256: str = ""
    deterministic_seed: str | None = None


class EvidenceContractSpec(BaseModel):
    """Per-gate evidence contract; a basic health check never implies other gates passed."""

    model_config = ConfigDict(frozen=True)

    gate_id: str = Field(min_length=1)
    scope_description: str = Field(min_length=1)
    required_artifact_kinds: list[EvidenceArtifactKind] = Field(default_factory=list)
    independent_of_gates: list[str] = Field(default_factory=list)


class VerificationWaiverRecord(BaseModel):
    """Transparent waiver/approval record with rationale and expiry (UI-12)."""

    model_config = ConfigDict(frozen=True)

    waiver_id: str = Field(min_length=1)
    scope_type: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    approved_by: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    approved_at: str = ""
    expires_at: str = ""
    review_condition: str = ""
    is_active: bool = True


class WaiverCreateRequest(BaseModel):
    """Request payload for recording an explicit waiver on a Verification Center session."""

    model_config = ConfigDict(frozen=True)

    target_id: str = Field(min_length=1)
    scope_type: str = Field(default="gate", pattern="^(gate|requirement|risk)$")
    approved_by: str = Field(min_length=1)
    reason: str = Field(min_length=5)
    expires_at: datetime | None = None
    review_condition: str = ""


class InvalidateEvidenceRequest(BaseModel):
    """Request payload for marking session evidence STALE against a new commit/build."""

    model_config = ConfigDict(frozen=True)

    new_commit_sha: str = Field(min_length=4)
    new_build_id: str = Field(default="", max_length=128)
    reason: str = Field(default="Source commit or build configuration changed after verification.")


class GateSummaryRow(BaseModel):
    """Independent verifier gate summary row with evidence links and provenance."""

    model_config = ConfigDict(frozen=True)

    gate_id: str = Field(min_length=1)
    state: VerificationGateState
    canonical_status: CanonicalVerificationStatus = CanonicalVerificationStatus.NOT_RUN
    raw_verifier_status: GateStatus
    mandatory: bool = True
    waivable: bool = False
    waiver_id: str | None = None
    blocked_reason: str = ""
    stale_reason: str = ""
    evidence_commit_sha: str = ""
    evidence_build_id: str = ""
    agent_actor: str = "independent-verifier"
    evidence_summary: str = Field(min_length=1)
    artifact_ids: list[str] = Field(default_factory=list)
    artifact_hash: str = ""
    tool_name: str = ""
    tool_version: str = ""
    timestamp: str = ""
    reproducibility: ReproducibilityInfo | None = None
    evidence_contract: EvidenceContractSpec | None = None
    from_independent_verifier: bool = True

    @model_validator(mode="after")
    def _sync_canonical_status(self) -> GateSummaryRow:
        expected = self.state.to_canonical()
        if self.canonical_status != expected:
            object.__setattr__(self, "canonical_status", expected)
        return self


class GateStateCounts(BaseModel):
    """Explicit counts across all six canonical verification states."""

    model_config = ConfigDict(frozen=True)

    passed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    not_run: int = Field(default=0, ge=0)
    blocked: int = Field(default=0, ge=0)
    waived: int = Field(default=0, ge=0)
    stale: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)


class ReleaseReadinessExplanation(BaseModel):
    """Transparent release readiness verdict that never masks critical failures."""

    model_config = ConfigDict(frozen=True)

    decision: ReleaseDecisionStatus
    headline_state: QualityHeadlineState
    is_ready: bool
    headline: str = Field(min_length=1)
    critical_failures_present: bool = False
    critical_failure_count: int = Field(default=0, ge=0)
    blocking_failure_count: int = Field(default=0, ge=0)
    aggregate_score_suppressed: bool = False
    suppression_reason: str = ""
    pass_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    what_works: list[str] = Field(default_factory=list)
    what_does_not_work: list[str] = Field(default_factory=list)
    what_remains_uncertain: list[str] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)
    waived_items: list[str] = Field(default_factory=list)
    pending_approvals: list[str] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _enforce_no_hidden_critical_failures(self) -> ReleaseReadinessExplanation:
        if self.critical_failures_present:
            if self.is_ready:
                raise ValueError(
                    "Release cannot be marked ready while critical failures are present."
                )
            if self.pass_rate_pct is not None or not self.aggregate_score_suppressed:
                raise ValueError(
                    "Aggregate pass_rate_pct must be suppressed (None) when critical failures are present."
                )
        return self


class VerificationCenterInput(BaseModel):
    """Input payload for building a Verification Center session from verifier records."""

    model_config = ConfigDict(frozen=True)

    project_slug: str = Field(min_length=1)
    release_version: str = Field(default="0.1.0", min_length=1)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    dossier: ReleaseDecisionDossier | None = None
    requirements: list[RequirementInput] = Field(default_factory=list)
    gate_results: list[GateCheckResult] = Field(default_factory=list)
    gate_records: list[ReleaseGateRecord] = Field(default_factory=list)
    waivers: list[ReleaseWaiver] = Field(default_factory=list)
    risks: list[RiskEntry] = Field(default_factory=list)
    defects: list[VerificationDefectInput] = Field(default_factory=list)
    artifact_previews: dict[str, str] = Field(default_factory=dict)
    builder_claims: list[BuilderClaim] = Field(default_factory=list)
    remediation_base_url: str = Field(default="/api/v1/verification-center/remediation")
    environment_identity: BuildEnvironmentIdentity | None = None
    gate_commit_shas: dict[str, str] = Field(default_factory=dict)
    blocked_gates: dict[str, str] = Field(default_factory=dict)
    gate_reproducibility: dict[str, ReproducibilityInfo] = Field(default_factory=dict)
    gate_contracts: dict[str, EvidenceContractSpec] = Field(default_factory=dict)
    is_simulated: bool = False


class VerificationCenterSnapshot(BaseModel):
    """Complete Verification Center view backed by independent verifier records (P6-07 + UI-12)."""

    model_config = ConfigDict(frozen=True)

    session_id: str = Field(min_length=1)
    project_slug: str = Field(min_length=1)
    release_version: str = Field(min_length=1)
    evaluated_at: str = Field(min_length=1)
    source_dossier_id: str | None = None
    backed_by_independent_verifier: bool = True
    untrusted_builder_claims_ignored: int = Field(default=0, ge=0)
    is_simulated: bool = False
    environment_identity: BuildEnvironmentIdentity | None = None
    gate_counts: GateStateCounts
    requirement_counts: GateStateCounts
    matrix_gate_ids: list[str] = Field(default_factory=list)
    requirement_matrix: list[RequirementMatrixRow] = Field(default_factory=list)
    gates: list[GateSummaryRow] = Field(default_factory=list)
    evidence_items: list[EvidenceViewerItem] = Field(default_factory=list)
    evidence_by_kind: dict[str, int] = Field(default_factory=dict)
    defects: list[VerificationDefect] = Field(default_factory=list)
    waiver_records: list[VerificationWaiverRecord] = Field(default_factory=list)
    unresolved_risks: list[str] = Field(default_factory=list)
    not_run_checks: list[str] = Field(default_factory=list)
    blocked_checks: list[str] = Field(default_factory=list)
    stale_checks: list[str] = Field(default_factory=list)
    readiness: ReleaseReadinessExplanation
    reused_l3_capabilities: dict[str, dict[str, str]] = Field(default_factory=dict)


class EvidenceViewerDetail(BaseModel):
    """Detailed response returned when a user opens a specific evidence artifact."""

    model_config = ConfigDict(frozen=True)

    session_id: str
    artifact: EvidenceViewerItem
    gate: GateSummaryRow | None = None
    linked_requirements: list[str] = Field(default_factory=list)
    linked_defects: list[str] = Field(default_factory=list)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "BuildEnvironmentIdentity",
    "CanonicalVerificationStatus",
    "DefectSeverity",
    "EvidenceArtifactKind",
    "EvidenceContractSpec",
    "EvidenceViewerDetail",
    "EvidenceViewerItem",
    "GateArtifact",
    "GateStateCounts",
    "GateSummaryRow",
    "InvalidateEvidenceRequest",
    "QualityHeadlineState",
    "ReleaseReadinessExplanation",
    "ReproducibilityInfo",
    "RequirementGateCell",
    "RequirementMatrixRow",
    "RiskSeverity",
    "VerificationCenterInput",
    "VerificationCenterSnapshot",
    "VerificationDefect",
    "VerificationDefectInput",
    "VerificationGateState",
    "VerificationWaiverRecord",
    "WaiverCreateRequest",
]
