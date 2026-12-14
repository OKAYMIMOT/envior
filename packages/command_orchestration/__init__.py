"""Unified Command & Job Orchestration package (PR 4.0)."""

from packages.command_orchestration.lifecycle import (
    ALLOWED_TRANSITIONS,
    TERMINAL_STATES,
    InvalidStateTransitionError,
    JobState,
    redact_secrets,
    validate_transition,
)
from packages.command_orchestration.registry import (
    ApprovalPolicy,
    CommandDefinition,
    CommandRegistry,
    CommandValidationError,
    ExecutionClass,
    IdempotencyBehavior,
    build_default_registry,
)
from packages.command_orchestration.service import (
    CommandOrchestrator,
    JobEvent,
    OrchestratedJob,
)

__all__ = [
    "ALLOWED_TRANSITIONS",
    "ApprovalPolicy",
    "CommandDefinition",
    "CommandOrchestrator",
    "CommandRegistry",
    "CommandValidationError",
    "ExecutionClass",
    "IdempotencyBehavior",
    "InvalidStateTransitionError",
    "JobEvent",
    "JobState",
    "OrchestratedJob",
    "TERMINAL_STATES",
    "build_default_registry",
    "redact_secrets",
    "validate_transition",
]
