"""Asynchronous build, test, scan, and benchmark execution for ENVIOR (PR 9.5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4


class ExecutionError(Exception):
    """Raised when job submission, state transition, or evidence retrieval fails."""


class JobType(str, Enum):
    """Supported execution job types in the POC Lab."""

    BUILD = "build"
    TEST = "test"
    SCAN = "scan"
    BENCHMARK = "benchmark"


class JobStatus(str, Enum):
    """Lifecycle states of an asynchronous execution job."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATUSES = frozenset({JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED})


@dataclass(frozen=True)
class ArtifactReference:
    """Reference to an immutable artifact produced during job execution."""

    artifact_id: str
    name: str
    uri: str
    content_hash: str
    media_type: str = "application/octet-stream"
    size_bytes: int = 0


@dataclass(frozen=True)
class RunProvenance:
    """Immutable provenance metadata preserved for every execution run."""

    source_commit: str
    image_digest: str
    dependency_lock: str
    sbom_ref: str
    environment_metadata: dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        """Ensure all required provenance fields are populated."""
        missing = [
            name
            for name, value in (
                ("source_commit", self.source_commit),
                ("image_digest", self.image_digest),
                ("dependency_lock", self.dependency_lock),
                ("sbom_ref", self.sbom_ref),
            )
            if not value or not value.strip()
        ]
        if missing:
            raise ExecutionError(
                f"Missing required provenance metadata: {', '.join(missing)}"
            )


@dataclass(frozen=True)
class RunEvidence:
    """Verifiable run evidence and artifact references delivered to Discovery Core."""

    job_id: str
    workspace_id: str
    job_type: JobType
    status: JobStatus
    provenance: RunProvenance
    artifacts: list[ArtifactReference] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    verified_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class ExecutionJob:
    """Asynchronous build, test, scan, or benchmark job."""

    job_id: str
    workspace_id: str
    job_type: JobType
    command: str
    provenance: RunProvenance
    status: JobStatus = JobStatus.PENDING
    logs: list[str] = field(default_factory=list)
    artifacts: list[ArtifactReference] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ExecutionJobManager:
    """Manages asynchronous execution jobs, logs, artifacts, and verifiable run evidence."""

    def __init__(self) -> None:
        self._jobs: dict[str, ExecutionJob] = {}

    def submit_job(
        self,
        workspace_id: str,
        job_type: JobType,
        command: str,
        provenance: RunProvenance,
        job_id: str | None = None,
    ) -> ExecutionJob:
        """Submit a new asynchronous job after validating provenance."""
        if not workspace_id or not workspace_id.strip():
            raise ExecutionError("workspace_id is required")
        if not command or not command.strip():
            raise ExecutionError("command is required")
        provenance.validate()

        resolved_id = job_id or f"job-{uuid4().hex[:12]}"
        if resolved_id in self._jobs:
            raise ExecutionError(f"Job '{resolved_id}' already exists")

        job = ExecutionJob(
            job_id=resolved_id,
            workspace_id=workspace_id,
            job_type=job_type,
            command=command,
            provenance=provenance,
        )
        self._jobs[resolved_id] = job
        return job

    def start_job(self, job_id: str) -> ExecutionJob:
        """Transition a pending job to running."""
        job = self.get_job(job_id)
        if job.status != JobStatus.PENDING:
            raise ExecutionError(
                f"Cannot start job '{job_id}' from status '{job.status.value}'"
            )
        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(timezone.utc)
        job.logs.append(f"Started {job.job_type.value} job: {job.command}")
        return job

    def append_log(self, job_id: str, line: str) -> None:
        """Append a log line to an active or pending job."""
        job = self.get_job(job_id)
        if job.status in TERMINAL_STATUSES:
            raise ExecutionError(
                f"Cannot append logs to completed job '{job_id}'"
            )
        job.logs.append(line)

    def record_artifact(self, job_id: str, artifact: ArtifactReference) -> None:
        """Attach an artifact reference to a job."""
        job = self.get_job(job_id)
        if job.status in TERMINAL_STATUSES:
            raise ExecutionError(
                f"Cannot attach artifacts to completed job '{job_id}'"
            )
        job.artifacts.append(artifact)

    def complete_job(
        self,
        job_id: str,
        succeeded: bool = True,
        metrics: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> ExecutionJob:
        """Mark a running job as succeeded or failed."""
        job = self.get_job(job_id)
        if job.status != JobStatus.RUNNING:
            raise ExecutionError(
                f"Cannot complete job '{job_id}' from status '{job.status.value}'"
            )
        job.status = JobStatus.SUCCEEDED if succeeded else JobStatus.FAILED
        job.completed_at = datetime.now(timezone.utc)
        if metrics:
            job.metrics.update(metrics)
        if error_message:
            job.error_message = error_message
        job.logs.append(f"Completed {job.job_type.value} job with status '{job.status.value}'")
        return job

    def cancel_job(self, job_id: str, reason: str = "cancelled") -> ExecutionJob:
        """Cancel a pending or running job."""
        job = self.get_job(job_id)
        if job.status in TERMINAL_STATUSES:
            raise ExecutionError(
                f"Cannot cancel job '{job_id}' from status '{job.status.value}'"
            )
        job.status = JobStatus.CANCELLED
        job.completed_at = datetime.now(timezone.utc)
        job.error_message = reason
        job.logs.append(f"Cancelled job: {reason}")
        return job

    def get_job(self, job_id: str) -> ExecutionJob:
        """Retrieve a job by ID."""
        if job_id not in self._jobs:
            raise ExecutionError(f"Job '{job_id}' not found")
        return self._jobs[job_id]

    def list_jobs(
        self,
        workspace_id: str | None = None,
        job_type: JobType | None = None,
    ) -> list[ExecutionJob]:
        """List jobs, optionally filtered by workspace_id and/or job_type."""
        jobs = list(self._jobs.values())
        if workspace_id is not None:
            jobs = [j for j in jobs if j.workspace_id == workspace_id]
        if job_type is not None:
            jobs = [j for j in jobs if j.job_type == job_type]
        return jobs

    def get_run_evidence(self, job_id: str) -> RunEvidence:
        """Build verifiable run evidence for Discovery Core from a finished job."""
        job = self.get_job(job_id)
        if job.status not in TERMINAL_STATUSES:
            raise ExecutionError(
                f"Job '{job_id}' is still '{job.status.value}'; evidence requires completion"
            )
        job.provenance.validate()
        return RunEvidence(
            job_id=job.job_id,
            workspace_id=job.workspace_id,
            job_type=job.job_type,
            status=job.status,
            provenance=job.provenance,
            artifacts=list(job.artifacts),
            logs=list(job.logs),
            metrics=dict(job.metrics),
        )
