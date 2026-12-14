"""Unified Command & Job Orchestration Service (PR 4.0)."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field

from packages.command_orchestration.lifecycle import (
    JobState,
    redact_secrets,
    validate_transition,
)
from packages.command_orchestration.registry import (
    CommandDefinition,
    CommandRegistry,
    IdempotencyBehavior,
    build_default_registry,
)
from packages.common_models.rbac import Role, has_permission


def _utcnow() -> datetime:
    return datetime.now(UTC)


class JobEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    seq: int
    job_id: str
    event_type: str
    state: JobState
    correlation_id: str
    trace_id: str
    actor: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=_utcnow)


class OrchestratedJob(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    command_name: str
    command_version: str
    params: dict[str, Any] = Field(default_factory=dict)
    state: JobState = JobState.CREATED
    correlation_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    trace_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    requester: str
    client_source: str = "api"  # api | cli | mcp | dashboard | bridge
    approver: str | None = None
    worker_id: str | None = None
    executor: str | None = None
    execution_preview: str = ""
    idempotency_key: str | None = None
    attempt_count: int = 0
    max_attempts: int = 3
    timeout_seconds: int = 300
    lease_expires_at: datetime | None = None
    timeout_at: datetime | None = None
    input_refs: list[str] = Field(default_factory=list)
    output_refs: list[str] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    last_error: str = ""
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class CommandOrchestrator:
    """Authoritative backend service for command submission and job lifecycle."""

    def __init__(self, registry: CommandRegistry | None = None) -> None:
        self.registry = registry or build_default_registry()
        self._jobs: dict[str, OrchestratedJob] = {}
        self._idempotency_index: dict[str, str] = {}
        self._events: dict[str, list[JobEvent]] = {}
        self._seen_event_ids: set[str] = set()

    def _transition(
        self,
        job: OrchestratedJob,
        target: JobState,
        event_type: str,
        actor: str = "",
        payload: dict[str, Any] | None = None,
    ) -> OrchestratedJob:
        validate_transition(job.state, target)
        job.state = target
        job.updated_at = _utcnow()
        self.record_event(
            job_id=job.id,
            event_type=event_type,
            actor=actor,
            payload=payload or {},
        )
        return job

    def record_event(
        self,
        job_id: str,
        event_type: str,
        actor: str = "",
        payload: dict[str, Any] | None = None,
        event_id: str | None = None,
    ) -> JobEvent | None:
        """Append a lifecycle event, deduplicating by event_id."""
        eid = event_id or str(uuid.uuid4())
        if eid in self._seen_event_ids:
            return None
        job = self.get_job(job_id)
        events = self._events.setdefault(job_id, [])
        event = JobEvent(
            event_id=eid,
            seq=len(events) + 1,
            job_id=job_id,
            event_type=event_type,
            state=job.state,
            correlation_id=job.correlation_id,
            trace_id=job.trace_id,
            actor=actor,
            payload=payload or {},
        )
        events.append(event)
        self._seen_event_ids.add(eid)
        return event

    def get_job(self, job_id: str) -> OrchestratedJob:
        job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(f"Job not found: {job_id}")
        return job

    def list_jobs(self, state: JobState | None = None) -> list[OrchestratedJob]:
        jobs = list(self._jobs.values())
        if state is not None:
            jobs = [j for j in jobs if j.state == state]
        return sorted(jobs, key=lambda j: j.created_at)

    def list_events(self, job_id: str, after_seq: int = 0) -> list[JobEvent]:
        self.get_job(job_id)
        return [e for e in self._events.get(job_id, []) if e.seq > after_seq]

    def _resolve_idempotency_key(
        self, cmd: CommandDefinition, params: dict[str, Any], explicit_key: str | None
    ) -> str | None:
        if cmd.idempotency_behavior == IdempotencyBehavior.NONE:
            return explicit_key
        if explicit_key:
            return explicit_key
        if cmd.idempotency_behavior == IdempotencyBehavior.CONTENT_HASH:
            raw = json.dumps(
                {"command": cmd.name, "version": cmd.version, "params": params},
                sort_keys=True,
            )
            return hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return None

    def submit_command(
        self,
        command_name: str,
        params: dict[str, Any],
        requester: str,
        role: Role,
        client_source: str = "api",
        command_version: str | None = None,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
        trace_id: str | None = None,
        input_refs: list[str] | None = None,
        max_attempts: int = 3,
    ) -> OrchestratedJob:
        """Validate, authorize, and enqueue (or hold for approval) a command."""
        cmd = self.registry.get(command_name, version=command_version)
        if not has_permission(role, cmd.required_permission):
            raise PermissionError(
                f"Role {role.value!r} lacks permission {cmd.required_permission.value!r} "
                f"for command {cmd.name!r}."
            )

        validated_params = self.registry.validate_input(cmd, params)
        resolved_key = self._resolve_idempotency_key(cmd, validated_params, idempotency_key)
        if resolved_key and resolved_key in self._idempotency_index:
            return self._jobs[self._idempotency_index[resolved_key]]

        preview = ""
        if cmd.execution_preview_template:
            try:
                preview = cmd.execution_preview_template.format(**validated_params)
            except KeyError:
                preview = cmd.execution_preview_template

        job = OrchestratedJob(
            command_name=cmd.name,
            command_version=cmd.version,
            params=validated_params,
            state=JobState.CREATED,
            correlation_id=correlation_id or str(uuid.uuid4()),
            trace_id=trace_id or str(uuid.uuid4()),
            requester=requester,
            client_source=client_source,
            execution_preview=preview,
            idempotency_key=resolved_key,
            max_attempts=max_attempts,
            timeout_seconds=cmd.timeout_seconds,
            input_refs=list(input_refs or []),
        )
        self._jobs[job.id] = job
        if resolved_key:
            self._idempotency_index[resolved_key] = job.id

        self.record_event(job.id, "job.created", actor=requester, payload={"client": client_source})
        self._transition(job, JobState.VALIDATING, "job.validating", actor="system")

        if cmd.requires_approval():
            self._transition(
                job,
                JobState.AWAITING_APPROVAL,
                "job.awaiting_approval",
                actor="system",
                payload={"preview": preview},
            )
        else:
            self._transition(job, JobState.QUEUED, "job.queued", actor="system")

        return job

    def approve_job(
        self,
        job_id: str,
        approver: str,
        approver_role: Role,
        approved: bool,
        reason: str = "",
    ) -> OrchestratedJob:
        """Server-side approval gate for consequential commands."""
        job = self.get_job(job_id)
        cmd = self.registry.get(job.command_name, job.command_version)
        if not has_permission(approver_role, cmd.required_permission):
            raise PermissionError(
                f"Approver role {approver_role.value!r} lacks {cmd.required_permission.value!r}."
            )
        job.approver = approver
        if approved:
            return self._transition(
                job, JobState.QUEUED, "job.approved", actor=approver, payload={"reason": reason}
            )
        return self._transition(
            job, JobState.CANCELLED, "job.denied", actor=approver, payload={"reason": reason}
        )

    def transition_job(
        self,
        job_id: str,
        target_state: JobState,
        *,
        actor: str = "system",
    ) -> OrchestratedJob:
        """Transition a job to a target state via the state machine."""
        job = self.get_job(job_id)
        return self._transition(job, target_state, f"job.{target_state.value}", actor=actor)

    def claim_job(
        self,
        job_id: str,
        worker_id: str,
        executor: str = "sandbox",
        lease_seconds: int = 60,
    ) -> OrchestratedJob:
        job = self.get_job(job_id)
        now = _utcnow()
        job.worker_id = worker_id
        job.executor = executor
        job.attempt_count += 1
        job.lease_expires_at = now + timedelta(seconds=lease_seconds)
        job.timeout_at = now + timedelta(seconds=job.timeout_seconds)
        return self._transition(
            job,
            JobState.RUNNING,
            "job.started",
            actor=worker_id,
            payload={"attempt": job.attempt_count, "executor": executor},
        )

    def heartbeat(self, job_id: str, worker_id: str, lease_seconds: int = 60) -> OrchestratedJob:
        job = self.get_job(job_id)
        if job.state != JobState.RUNNING:
            raise ValueError(f"Cannot heartbeat job in state {job.state.value!r}")
        if job.worker_id != worker_id:
            raise PermissionError(f"Worker {worker_id!r} does not own lease for job {job_id!r}")
        job.lease_expires_at = _utcnow() + timedelta(seconds=lease_seconds)
        job.updated_at = _utcnow()
        return job

    def append_log(self, job_id: str, message: str) -> OrchestratedJob:
        job = self.get_job(job_id)
        job.logs.append(redact_secrets(message))
        job.updated_at = _utcnow()
        return job

    def complete_job(self, job_id: str, output_refs: list[str] | None = None) -> OrchestratedJob:
        job = self.get_job(job_id)
        if output_refs:
            job.output_refs.extend(output_refs)
        return self._transition(
            job,
            JobState.SUCCEEDED,
            "job.succeeded",
            actor=job.worker_id or "system",
            payload={"output_refs": job.output_refs},
        )

    def fail_job(self, job_id: str, error: str, retryable: bool = False) -> OrchestratedJob:
        job = self.get_job(job_id)
        job.last_error = redact_secrets(error)
        if retryable and job.attempt_count < job.max_attempts:
            return self._transition(
                job,
                JobState.QUEUED,
                "job.retry_queued",
                actor="system",
                payload={"attempt": job.attempt_count, "error": job.last_error},
            )
        return self._transition(
            job,
            JobState.FAILED,
            "job.failed",
            actor=job.worker_id or "system",
            payload={"error": job.last_error},
        )

    def cancel_job(self, job_id: str, actor: str) -> OrchestratedJob:
        job = self.get_job(job_id)
        if job.state in (
            JobState.CREATED,
            JobState.VALIDATING,
            JobState.AWAITING_APPROVAL,
            JobState.QUEUED,
        ):
            return self._transition(job, JobState.CANCELLED, "job.cancelled", actor=actor)
        self._transition(job, JobState.CANCELLING, "job.cancelling", actor=actor)
        return self._transition(job, JobState.CANCELLED, "job.cancelled", actor=actor)

    def recover_abandoned_jobs(self, now: datetime | None = None) -> list[OrchestratedJob]:
        """Detect expired leases or timed-out running jobs and transition them."""
        check_time = now or _utcnow()
        recovered: list[OrchestratedJob] = []
        for job in self._jobs.values():
            if job.state != JobState.RUNNING:
                continue
            if job.timeout_at and check_time >= job.timeout_at:
                self._transition(job, JobState.TIMED_OUT, "job.timed_out", actor="recovery")
                recovered.append(job)
            elif job.lease_expires_at and check_time >= job.lease_expires_at:
                self._transition(job, JobState.INTERRUPTED, "job.lease_expired", actor="recovery")
                recovered.append(job)
        return recovered

    def mark_interrupted_on_restart(self) -> list[OrchestratedJob]:
        """Mark any in-flight running/cancelling jobs as interrupted after a restart."""
        interrupted: list[OrchestratedJob] = []
        for job in self._jobs.values():
            if job.state in (JobState.RUNNING, JobState.CANCELLING, JobState.PAUSED):
                self._transition(
                    job, JobState.INTERRUPTED, "job.interrupted_on_restart", actor="system"
                )
                interrupted.append(job)
        return interrupted
