"""Workflow durability, state ownership, recovery, and reconciliation contracts (P9-02).

Provides coherent local (SQLite) and production (RDS + SQS) workflow semantics:
- State ownership rules across SQLite, RDS, and SQS
- Durable event and job contracts with hash-chained auditability
- Retry and idempotency semantics preventing duplicate side effects
- Explicit pause / resume / cancel lifecycle transitions
- Worker-restart recovery and SQLite/RDS/SQS conflict detection & reconciliation
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.lifecycle import InvalidStateTransitionError

WORKFLOW_DURABILITY_SCHEMA_VERSION = "1.0.0"

P9_02_REUSED_L3_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ExecutionMode(StrEnum):
    """Runtime mode for durable workflow execution."""

    LOCAL = "local"
    PRODUCTION = "production"


class StateBackend(StrEnum):
    """Persistence or transport backend participating in workflow state."""

    SQLITE = "sqlite"
    RDS = "rds"
    SQS = "sqs"


class StateDomain(StrEnum):
    """Logical state domain governed by explicit ownership rules."""

    WORKFLOW_STATE = "workflow_state"
    JOB_LEDGER = "job_ledger"
    EVENT_LOG = "event_log"
    CHECKPOINT = "checkpoint"
    SIDE_EFFECT_LEDGER = "side_effect_ledger"
    QUEUE_DELIVERY = "queue_delivery"


class WorkflowStatus(StrEnum):
    """Canonical durable workflow lifecycle states."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


ALLOWED_WORKFLOW_TRANSITIONS: dict[WorkflowStatus, frozenset[WorkflowStatus]] = {
    WorkflowStatus.QUEUED: frozenset(
        {
            WorkflowStatus.RUNNING,
            WorkflowStatus.PAUSED,
            WorkflowStatus.CANCELLED,
            WorkflowStatus.FAILED,
        }
    ),
    WorkflowStatus.RUNNING: frozenset(
        {
            WorkflowStatus.QUEUED,
            WorkflowStatus.PAUSED,
            WorkflowStatus.SUCCEEDED,
            WorkflowStatus.FAILED,
            WorkflowStatus.CANCELLED,
        }
    ),
    WorkflowStatus.PAUSED: frozenset(
        {
            WorkflowStatus.QUEUED,
            WorkflowStatus.CANCELLED,
        }
    ),
    WorkflowStatus.FAILED: frozenset(
        {
            WorkflowStatus.QUEUED,
            WorkflowStatus.CANCELLED,
        }
    ),
    WorkflowStatus.SUCCEEDED: frozenset(),
    WorkflowStatus.CANCELLED: frozenset(),
}

TERMINAL_WORKFLOW_STATES: frozenset[WorkflowStatus] = frozenset(
    {WorkflowStatus.SUCCEEDED, WorkflowStatus.CANCELLED}
)


def validate_workflow_transition(
    current: WorkflowStatus, target: WorkflowStatus
) -> None:
    """Validate a workflow lifecycle state transition or raise InvalidStateTransitionError."""
    if target not in ALLOWED_WORKFLOW_TRANSITIONS.get(current, frozenset()):
        raise InvalidStateTransitionError(
            f"Invalid workflow state transition: {current.value} -> {target.value}"
        )


class StateOwnershipRule(BaseModel):
    """Explicit ownership rule declaring the authoritative backend per state domain."""

    model_config = ConfigDict(frozen=True)

    domain: StateDomain
    authoritative_local: StateBackend
    authoritative_production: StateBackend
    non_authoritative_backends: tuple[StateBackend, ...] = ()
    conflict_authority: str
    description: str


DEFAULT_STATE_OWNERSHIP_RULES: tuple[StateOwnershipRule, ...] = (
    StateOwnershipRule(
        domain=StateDomain.WORKFLOW_STATE,
        authoritative_local=StateBackend.SQLITE,
        authoritative_production=StateBackend.RDS,
        non_authoritative_backends=(StateBackend.SQS,),
        conflict_authority="authoritative_db_with_optimistic_version",
        description=(
            "Workflow lifecycle status, attempt_count, and optimistic version are owned "
            "by SQLite in local mode and RDS in production mode. SQS never overrides DB state."
        ),
    ),
    StateOwnershipRule(
        domain=StateDomain.JOB_LEDGER,
        authoritative_local=StateBackend.SQLITE,
        authoritative_production=StateBackend.RDS,
        non_authoritative_backends=(StateBackend.SQS,),
        conflict_authority="authoritative_db",
        description=(
            "Job contracts, idempotency keys, and execution outcomes are owned by the "
            "relational store (SQLite locally, RDS in production)."
        ),
    ),
    StateOwnershipRule(
        domain=StateDomain.EVENT_LOG,
        authoritative_local=StateBackend.SQLITE,
        authoritative_production=StateBackend.RDS,
        non_authoritative_backends=(),
        conflict_authority="append_only_sequence_hash_chain",
        description=(
            "Append-only, hash-chained workflow events are owned by the relational store "
            "and ordered monotonically by sequence_no."
        ),
    ),
    StateOwnershipRule(
        domain=StateDomain.CHECKPOINT,
        authoritative_local=StateBackend.SQLITE,
        authoritative_production=StateBackend.RDS,
        non_authoritative_backends=(StateBackend.SQS,),
        conflict_authority="highest_step_index_in_authoritative_db",
        description=(
            "Step checkpoints survive worker restarts in SQLite (local) or RDS (production)."
        ),
    ),
    StateOwnershipRule(
        domain=StateDomain.SIDE_EFFECT_LEDGER,
        authoritative_local=StateBackend.SQLITE,
        authoritative_production=StateBackend.RDS,
        non_authoritative_backends=(StateBackend.SQS,),
        conflict_authority="immutable_committed_key_union",
        description=(
            "Committed side-effect keys are immutable once recorded; retries check the "
            "ledger before executing external side effects."
        ),
    ),
    StateOwnershipRule(
        domain=StateDomain.QUEUE_DELIVERY,
        authoritative_local=StateBackend.SQLITE,
        authoritative_production=StateBackend.SQS,
        non_authoritative_backends=(),
        conflict_authority="at_least_once_delivery_gated_by_db_state",
        description=(
            "Queue delivery is at-least-once transport (SQLite queue table locally, SQS "
            "in production). Orphan or duplicate messages are dropped when DB state is terminal."
        ),
    ),
)


def get_authoritative_backend(
    domain: StateDomain, mode: ExecutionMode
) -> StateBackend:
    """Return the authoritative backend for a given state domain and execution mode."""
    for rule in DEFAULT_STATE_OWNERSHIP_RULES:
        if rule.domain == domain:
            return (
                rule.authoritative_local
                if mode == ExecutionMode.LOCAL
                else rule.authoritative_production
            )
    raise KeyError(f"Unknown state domain: {domain}")


def assert_backend_owns_domain(
    backend: StateBackend, domain: StateDomain, mode: ExecutionMode
) -> None:
    """Raise PermissionError if a backend attempts an authoritative write it does not own."""
    expected = get_authoritative_backend(domain, mode)
    if backend != expected:
        raise PermissionError(
            f"Backend '{backend.value}' does not own domain '{domain.value}' in "
            f"'{mode.value}' mode (authoritative owner: '{expected.value}')."
        )


class RetryPolicy(BaseModel):
    """Deterministic retry and backoff contract for durable jobs."""

    max_attempts: int = Field(default=3, ge=1, le=20)
    base_backoff_seconds: float = Field(default=1.0, ge=0.0, le=300.0)
    max_backoff_seconds: float = Field(default=60.0, ge=0.0, le=3600.0)
    backoff_multiplier: float = Field(default=2.0, ge=1.0, le=10.0)
    retryable_errors: list[str] = Field(
        default_factory=lambda: ["timeout", "transient", "connection_reset"]
    )

    def compute_backoff_seconds(self, attempt: int) -> float:
        """Compute bounded exponential backoff delay for a 1-indexed attempt."""
        exponent = max(0, attempt - 1)
        delay = self.base_backoff_seconds * (self.backoff_multiplier**exponent)
        return float(min(delay, self.max_backoff_seconds))


class DurableJobContract(BaseModel):
    """Canonical durable job contract shared across local and production modes."""

    job_id: str = Field(default_factory=lambda: f"job-{uuid4().hex[:12]}")
    workflow_id: str = Field(default_factory=lambda: f"wf-{uuid4().hex[:12]}")
    name: str = Field(min_length=1, max_length=128)
    job_type: str = Field(default="workflow_run", min_length=1, max_length=64)
    target: str = Field(default="", max_length=255)
    idempotency_key: str = Field(min_length=1, max_length=128)
    steps: list[str] = Field(default_factory=lambda: ["execute"])
    payload: dict[str, Any] = Field(default_factory=dict)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    lease_ttl_seconds: int = Field(default=60, ge=1, le=3600)
    schema_version: str = Field(default=WORKFLOW_DURABILITY_SCHEMA_VERSION)
    created_at: datetime = Field(default_factory=_utcnow)


class DurableEventType(StrEnum):
    """Canonical append-only event types for durable workflow execution."""

    WORKFLOW_CREATED = "workflow.created"
    WORKFLOW_CLAIMED = "workflow.claimed"
    STEP_COMMITTED = "workflow.step_committed"
    WORKFLOW_RETRY_SCHEDULED = "workflow.retry_scheduled"
    WORKFLOW_PAUSED = "workflow.paused"
    WORKFLOW_RESUMED = "workflow.resumed"
    WORKFLOW_CANCELLED = "workflow.cancelled"
    WORKFLOW_RECOVERED = "workflow.recovered"
    WORKFLOW_SUCCEEDED = "workflow.succeeded"
    WORKFLOW_FAILED = "workflow.failed"
    CONFLICT_RECONCILED = "workflow.conflict_reconciled"


class DurableEventContract(BaseModel):
    """Hash-chained append-only event record for durable workflow auditing."""

    event_id: str = Field(default_factory=lambda: f"evt-{uuid4().hex[:12]}")
    workflow_id: str
    job_id: str = ""
    sequence_no: int = Field(ge=1)
    event_type: DurableEventType
    idempotency_key: str = Field(default_factory=lambda: f"ek-{uuid4().hex[:12]}")
    payload: dict[str, Any] = Field(default_factory=dict)
    source_backend: StateBackend = StateBackend.SQLITE
    prev_hash: str = ""
    event_hash: str = ""
    emitted_at: datetime = Field(default_factory=_utcnow)

    def compute_hash(self) -> str:
        """Compute deterministic SHA-256 hash linking this event to prev_hash."""
        canonical = json.dumps(
            {
                "event_id": self.event_id,
                "workflow_id": self.workflow_id,
                "job_id": self.job_id,
                "sequence_no": self.sequence_no,
                "event_type": self.event_type.value,
                "idempotency_key": self.idempotency_key,
                "payload": self.payload,
                "source_backend": self.source_backend.value,
                "prev_hash": self.prev_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class WorkflowCheckpoint(BaseModel):
    """Durable execution checkpoint persisted across retries and worker restarts."""

    step_index: int = Field(default=0, ge=0)
    completed_steps: list[str] = Field(default_factory=list)
    side_effect_keys: list[str] = Field(default_factory=list)
    cursor: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime = Field(default_factory=_utcnow)


class WorkflowRecord(BaseModel):
    """Canonical durable workflow state record."""

    workflow_id: str
    job_id: str
    name: str
    job_type: str
    target: str = ""
    mode: ExecutionMode = ExecutionMode.LOCAL
    backend: StateBackend = StateBackend.SQLITE
    status: WorkflowStatus = WorkflowStatus.QUEUED
    version: int = Field(default=1, ge=1)
    attempt_count: int = Field(default=0, ge=0)
    max_attempts: int = Field(default=3, ge=1)
    idempotency_key: str
    steps: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
    checkpoint: WorkflowCheckpoint = Field(default_factory=WorkflowCheckpoint)
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    last_error: str = ""
    pause_reason: str = ""
    cancel_reason: str = ""
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class ConflictType(StrEnum):
    """Explicit categories of state divergence across SQLite, RDS, and SQS."""

    STATUS_DIVERGENCE = "status_divergence"
    VERSION_DRIFT = "version_drift"
    ORPHAN_SQS_MESSAGE = "orphan_sqs_message"
    STALE_INFLIGHT_LEASE = "stale_inflight_lease"
    MISSING_IN_TARGET = "missing_in_target"
    CHECKPOINT_DIVERGENCE = "checkpoint_divergence"


class ConflictResolutionStrategy(StrEnum):
    """Explicit resolution strategy for cross-backend state conflicts."""

    PREFER_AUTHORITATIVE_DB = "prefer_authoritative_db"
    PREFER_HIGHER_VERSION = "prefer_higher_version"
    PREFER_TERMINAL_STATE = "prefer_terminal_state"
    REQUEUE_FROM_DB = "requeue_from_db"
    DROP_STALE_QUEUE_MSG = "drop_stale_queue_msg"
    MANUAL_REQUIRED = "manual_required"


class StateSnapshot(BaseModel):
    """Point-in-time view of a workflow from a specific backend (SQLite, RDS, or SQS)."""

    backend: StateBackend
    workflow_id: str
    status: WorkflowStatus
    version: int = Field(default=1, ge=1)
    attempt_count: int = Field(default=0, ge=0)
    step_index: int = Field(default=0, ge=0)
    completed_steps: list[str] = Field(default_factory=list)
    queue_message_id: str | None = None
    lease_expired: bool = False
    updated_at: datetime = Field(default_factory=_utcnow)


class StateConflict(BaseModel):
    """Detected state conflict between two backends."""

    conflict_id: str = Field(default_factory=lambda: f"cnf-{uuid4().hex[:10]}")
    workflow_id: str
    conflict_type: ConflictType
    source_backend: StateBackend
    target_backend: StateBackend
    source_status: WorkflowStatus | None = None
    target_status: WorkflowStatus | None = None
    source_version: int | None = None
    target_version: int | None = None
    recommended_strategy: ConflictResolutionStrategy
    details: str


class ReconciliationAction(BaseModel):
    """Explicit resolution applied (or proposed in dry-run) for a detected conflict."""

    conflict_id: str
    workflow_id: str
    strategy: ConflictResolutionStrategy
    resolved_status: WorkflowStatus | None = None
    resolved_version: int | None = None
    applied: bool = False
    drop_queue_message_id: str | None = None
    reason: str


class ReconciliationReport(BaseModel):
    """Audit report of conflict detection and reconciliation across SQLite, RDS, and SQS."""

    report_id: str = Field(default_factory=lambda: f"rec-{uuid4().hex[:10]}")
    compared_backends: list[StateBackend]
    conflicts_detected: list[StateConflict] = Field(default_factory=list)
    actions_taken: list[ReconciliationAction] = Field(default_factory=list)
    unresolved_count: int = 0
    dry_run: bool = False
    generated_at: datetime = Field(default_factory=_utcnow)


# --- Control Plane API Schemas ---


class SubmitWorkflowRequest(BaseModel):
    """API request to submit a durable workflow."""

    name: str = Field(min_length=1, max_length=128)
    job_type: str = Field(default="workflow_run", min_length=1, max_length=64)
    target: str = Field(default="", max_length=255)
    idempotency_key: str = Field(min_length=1, max_length=128)
    steps: list[str] = Field(default_factory=lambda: ["prepare", "execute", "verify"])
    payload: dict[str, Any] = Field(default_factory=dict)
    max_attempts: int = Field(default=3, ge=1, le=20)
    mode: ExecutionMode = ExecutionMode.LOCAL


class PauseCancelRequest(BaseModel):
    """API request body for pausing or cancelling a workflow."""

    reason: str = Field(default="", max_length=256)


class RecoverRequest(BaseModel):
    """API request to trigger worker-restart recovery."""

    worker_id: str | None = None
    force_expired_only: bool = False


class ReconcileRequest(BaseModel):
    """API request to detect and resolve conflicts across SQLite, RDS, and SQS snapshots."""

    sqlite_snapshots: list[StateSnapshot] = Field(default_factory=list)
    rds_snapshots: list[StateSnapshot] = Field(default_factory=list)
    sqs_snapshots: list[StateSnapshot] = Field(default_factory=list)
    strategy: ConflictResolutionStrategy | None = None
    dry_run: bool = False
