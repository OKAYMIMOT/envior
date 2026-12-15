"""P8-03 — Isolated self-development workspace data models.

Defines typed Pydantic v2 contracts for safe ENVIOR self-modification:
- Approved proposal linkage (every change maps to an approved proposal)
- Protected production branch guards
- Isolated git worktree / ephemeral clone provisioning
- Scoped credential leases (zero raw secret exposure)
- Network and resource restrictions
- Sandboxed test execution records
- Artifact, unified diff, and reproducibility manifests
- Guaranteed cleanup records (success, failure, cancellation)

Reuses ENVIOR L3-verified capability patterns (instructor-data-models,
instructor-api-subsystem, instructor-container-blueprint,
resend-python-container-blueprint, openai-swarm-data-models,
qdrant-client-data-models, unleash-client-python-container-blueprint,
stripe-python-api-subsystem).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated container and restricted subprocess sandbox blueprint for self-dev execution.",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 contracts for workspaces, proposals, leases, diffs, and manifests.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane endpoints for workspace lifecycle, tests, diffs, and cleanup.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Structured audit and cleanup lifecycle notifications for self-dev sessions.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent actor attribution and proposal-mapped change tracking schemas.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Deterministic artifact hashing and reproducibility manifest metadata.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Protected branch guards, restricted-path policies, and resource/network gates.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Scoped credential lease accounting and execution resource-budget limits.",
    },
}

PROTECTED_BRANCH_PATTERNS: tuple[str, ...] = (
    "main",
    "master",
    "production",
    "prod",
    "release/*",
    "hotfix/*",
)

DEFAULT_EXCLUDED_DATA_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "workspaces",
    "secrets",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
)


class WorkspaceIsolationMode(StrEnum):
    """Supported isolation mechanisms for self-development workspaces."""

    GIT_WORKTREE = "git_worktree"
    EPHEMERAL_CLONE = "ephemeral_clone"


class WorkspaceStatus(StrEnum):
    """Lifecycle states of an isolated self-development workspace."""

    PROVISIONING = "provisioning"
    READY = "ready"
    RUNNING_TESTS = "running_tests"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    CLEANED_UP = "cleaned_up"


class ProposalApprovalStatus(StrEnum):
    """Approval status for a self-improvement proposal."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"


class CleanupOutcome(StrEnum):
    """Trigger reason that initiated workspace cleanup."""

    SUCCESS = "success"
    FAILURE = "failure"
    CANCELLATION = "cancellation"
    MANUAL = "manual"


class ApprovedProposalRef(BaseModel):
    """Reference to a self-improvement proposal authorizing workspace changes."""

    proposal_id: str = Field(..., min_length=1, max_length=128)
    approval_status: ProposalApprovalStatus
    approved_by: str = Field(default="", max_length=128)
    approved_at: datetime | None = None
    target_paths: list[str] = Field(
        default_factory=list,
        description="Optional allowlist of relative path prefixes authorized for modification.",
    )
    summary: str = Field(default="", max_length=500)


class ScopedCredentialLease(BaseModel):
    """Metadata-only record of scoped credentials leased to a workspace (never raw values)."""

    lease_id: str
    actor: str
    secret_names: list[str] = Field(default_factory=list)
    allowed_scopes: list[str] = Field(default_factory=lambda: ["execution"])
    issued_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    revoked: bool = False
    revoked_at: datetime | None = None


class ResourceNetworkRestrictions(BaseModel):
    """Network and resource limits enforced during sandboxed execution."""

    allow_network: bool = False
    allowed_egress_hosts: list[str] = Field(default_factory=list)
    timeout_seconds: int = Field(default=60, ge=1, le=600)
    max_memory_mb: int = Field(default=512, ge=64, le=8192)
    max_cpu_seconds: int = Field(default=30, ge=1, le=300)
    max_output_bytes: int = Field(default=65_536, ge=1024, le=1_048_576)
    require_container_isolation: bool = False


class WorkspaceCreateRequest(BaseModel):
    """Request to provision an isolated self-development workspace."""

    proposal: ApprovedProposalRef
    source_repo_path: str = Field(..., min_length=1)
    target_branch: str = Field(..., min_length=1, max_length=128)
    isolation_mode: WorkspaceIsolationMode = WorkspaceIsolationMode.EPHEMERAL_CLONE
    scoped_secret_names: list[str] = Field(default_factory=list)
    restrictions: ResourceNetworkRestrictions = Field(
        default_factory=ResourceNetworkRestrictions
    )
    actor: str = Field(default="envior-self-dev", min_length=1, max_length=128)
    reproducibility_seed: str | None = Field(default=None, max_length=128)

    @field_validator("target_branch")
    @classmethod
    def _strip_branch(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("target_branch must be non-empty")
        return cleaned


class WorkspaceChangeRecord(BaseModel):
    """Audit record mapping a single workspace file change to its approved proposal."""

    file_path: str
    proposal_id: str
    change_type: Literal["added", "modified", "deleted"]
    sha256_before: str | None = None
    sha256_after: str | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SandboxedTestRun(BaseModel):
    """Structured result of a sandboxed test command executed in the workspace."""

    run_id: str
    workspace_id: str
    command: list[str]
    backend: str
    returncode: int
    passed: bool
    stdout: str
    stderr: str
    duration_ms: float
    timed_out: bool = False
    cancelled: bool = False
    network_allowed: bool = False
    executed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DiffCaptureArtifact(BaseModel):
    """Captured unified diff and metadata preserved across workspace cleanup."""

    artifact_id: str
    workspace_id: str
    proposal_id: str
    base_commit: str
    branch_name: str
    changed_files: list[str] = Field(default_factory=list)
    unified_diff: str
    diff_sha256: str
    artifact_path: str | None = None
    redacted: bool = True
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReproducibilityManifest(BaseModel):
    """Deterministic manifest enabling reproducible verification of a self-dev session."""

    workspace_id: str
    proposal_id: str
    isolation_mode: WorkspaceIsolationMode
    source_commit: str
    branch_name: str
    python_version: str
    restrictions: ResourceNetworkRestrictions
    diff_sha256: str | None = None
    reproducibility_seed: str | None = None
    reproducibility_hash: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CleanupRecord(BaseModel):
    """Evidence that workspace teardown, pruning, and credential revocation occurred."""

    workspace_id: str
    trigger: CleanupOutcome
    workspace_dir_removed: bool
    worktree_pruned: bool
    credentials_revoked: bool
    artifacts_preserved: bool
    cleaned_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SelfDevWorkspaceRecord(BaseModel):
    """Complete state and evidence record for an isolated self-development workspace."""

    workspace_id: str
    proposal: ApprovedProposalRef
    isolation_mode: WorkspaceIsolationMode
    source_repo_path: str
    workspace_path: str
    branch_name: str
    base_commit: str
    status: WorkspaceStatus
    credential_lease: ScopedCredentialLease
    restrictions: ResourceNetworkRestrictions
    excluded_patterns: list[str] = Field(
        default_factory=lambda: list(DEFAULT_EXCLUDED_DATA_PATTERNS)
    )
    changes: list[WorkspaceChangeRecord] = Field(default_factory=list)
    test_runs: list[SandboxedTestRun] = Field(default_factory=list)
    diff_artifact: DiffCaptureArtifact | None = None
    reproducibility_manifest: ReproducibilityManifest | None = None
    cleanup_record: CleanupRecord | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class WorkspaceEditRequest(BaseModel):
    """API request to apply a proposal-mapped file edit inside an isolated workspace."""

    proposal_id: str = Field(..., min_length=1, max_length=128)
    file_path: str = Field(..., min_length=1)
    content: str


class WorkspaceTestRequest(BaseModel):
    """API request to execute a sandboxed test command inside an isolated workspace."""

    command: list[str] = Field(..., min_length=1)


class WorkspaceCleanupRequest(BaseModel):
    """API request to clean up a workspace with an explicit lifecycle trigger."""

    trigger: CleanupOutcome = CleanupOutcome.MANUAL
