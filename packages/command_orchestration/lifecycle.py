"""Validated Job Lifecycle state machine and log redaction (PR 4.0)."""

from __future__ import annotations

import re
from enum import StrEnum


class JobState(StrEnum):
    CREATED = "created"
    VALIDATING = "validating"
    AWAITING_APPROVAL = "awaiting_approval"
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    CANCELLING = "cancelling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    INTERRUPTED = "interrupted"


TERMINAL_STATES: frozenset[JobState] = frozenset(
    {
        JobState.SUCCEEDED,
        JobState.FAILED,
        JobState.CANCELLED,
        JobState.TIMED_OUT,
        JobState.INTERRUPTED,
    }
)

ALLOWED_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.CREATED: frozenset({JobState.VALIDATING, JobState.FAILED, JobState.CANCELLED}),
    JobState.VALIDATING: frozenset(
        {JobState.AWAITING_APPROVAL, JobState.QUEUED, JobState.FAILED, JobState.CANCELLED}
    ),
    JobState.AWAITING_APPROVAL: frozenset({JobState.QUEUED, JobState.CANCELLED, JobState.FAILED}),
    JobState.QUEUED: frozenset(
        {
            JobState.RUNNING,
            JobState.CANCELLING,
            JobState.CANCELLED,
            JobState.FAILED,
            JobState.INTERRUPTED,
        }
    ),
    JobState.RUNNING: frozenset(
        {
            JobState.PAUSED,
            JobState.CANCELLING,
            JobState.SUCCEEDED,
            JobState.FAILED,
            JobState.TIMED_OUT,
            JobState.INTERRUPTED,
            JobState.QUEUED,  # bounded retry
        }
    ),
    JobState.PAUSED: frozenset(
        {JobState.RUNNING, JobState.CANCELLING, JobState.CANCELLED, JobState.INTERRUPTED}
    ),
    JobState.CANCELLING: frozenset(
        {JobState.CANCELLED, JobState.FAILED, JobState.TIMED_OUT, JobState.INTERRUPTED}
    ),
    JobState.SUCCEEDED: frozenset(),
    JobState.FAILED: frozenset(),
    JobState.CANCELLED: frozenset(),
    JobState.TIMED_OUT: frozenset(),
    JobState.INTERRUPTED: frozenset({JobState.QUEUED}),  # explicit recovery re-queue
}


class InvalidStateTransitionError(ValueError):
    """Raised when an invalid job state transition is attempted."""


def validate_transition(current: JobState, target: JobState) -> JobState:
    """Enforce the backend job lifecycle transition table."""
    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidStateTransitionError(
            f"Invalid job state transition: {current.value} -> {target.value}"
        )
    return target


_SECRET_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"(api[_-]?key\s*[:=]\s*['\"]?)[A-Za-z0-9\-._]{8,}", re.IGNORECASE),
    re.compile(r"(token\s*[:=]\s*['\"]?)[A-Za-z0-9\-._]{8,}", re.IGNORECASE),
    re.compile(r"(password\s*[:=]\s*['\"]?)[^\s'\"]{4,}", re.IGNORECASE),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
]


def redact_secrets(text: str) -> str:
    """Redact common secret patterns from job logs."""
    if not text:
        return text
    redacted = text
    for pattern in _SECRET_PATTERNS:
        if pattern.groups:
            redacted = pattern.sub(r"\1[REDACTED]", redacted)
        else:
            redacted = pattern.sub("[REDACTED]", redacted)
    return redacted
