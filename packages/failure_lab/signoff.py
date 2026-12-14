"""PR 7.0 — Reliability, Security & Operational Sign-Off.

Provides structured verification models and evaluators for:
- Failure-injection outcomes (ensuring no false-success states)
- Security boundary & secret-redaction checks
- Job budget & iteration-limit enforcement
- Operational sign-off report generation and acceptance evaluation
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class EvidenceStatus(str, Enum):
    """Consistent evidence labels required by PR 7.0."""

    VERIFIED = "Verified"
    PARTIALLY_VERIFIED = "Partially verified"
    UNVERIFIED = "Unverified"
    FAILED = "Failed"
    SKIPPED = "Skipped"
    MOCKED = "Mocked"


class FailureInjectionResult(BaseModel):
    """Outcome of a single reliability/failure-injection scenario."""

    domain: str  # e.g., "ui_api", "discovery", "job_orchestration", "builder"
    scenario: str
    safe_outcome: bool
    false_success_detected: bool = False
    recovered: bool = True
    evidence: EvidenceStatus = EvidenceStatus.VERIFIED
    notes: str = ""


class SecurityCheckResult(BaseModel):
    """Outcome of a security boundary or isolation check."""

    check_name: str
    passed: bool
    severity: str = "high"  # low | medium | high | critical
    details: str = ""


class TestInventorySummary(BaseModel):
    """Test execution summary for operational sign-off."""

    total: int = Field(ge=0)
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    skipped: int = Field(ge=0)

    @property
    def pass_rate(self) -> float:
        if self.total == 0:
            return 0.0
        return round((self.passed / self.total) * 100.0, 2)


class OperationalSignOffReport(BaseModel):
    """PR 7.0 Operational Sign-Off Report."""

    commit_sha: str
    environment: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    test_inventory: TestInventorySummary
    failure_injections: list[FailureInjectionResult] = Field(default_factory=list)
    security_checks: list[SecurityCheckResult] = Field(default_factory=list)
    performance_observations: list[str] = Field(default_factory=list)
    resource_cost_notes: list[str] = Field(default_factory=list)
    recovery_results: list[str] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)
    human_approved: bool = False
    approved_by: str | None = None

    def evaluate_acceptance(self) -> tuple[bool, list[str]]:
        """Evaluate all PR 7.0 acceptance criteria."""
        reasons: list[str] = []

        if self.test_inventory.failed > 0:
            reasons.append(f"Test suite has {self.test_inventory.failed} failing tests.")
        if self.test_inventory.passed == 0:
            reasons.append("No passing tests recorded.")

        if any(not fi.safe_outcome for fi in self.failure_injections):
            reasons.append("One or more failure injections did not produce a safe outcome.")
        if any(fi.false_success_detected for fi in self.failure_injections):
            reasons.append("False-success job state detected during failure injection.")
        if any(not fi.recovered for fi in self.failure_injections):
            reasons.append("Recovery/cleanup failed for one or more failure injections.")

        if any(not sc.passed for sc in self.security_checks):
            reasons.append("One or more security boundary checks failed.")

        if not self.human_approved or not self.approved_by:
            reasons.append("Human sign-off is not recorded.")

        return (len(reasons) == 0, reasons)


_SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.]{8,})['\"]?"),
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
]


def redact_secrets(text: str) -> str:
    """Redact common secret patterns from logs, audit records, and agent outputs."""
    redacted = text
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub("[REDACTED]", redacted)
    return redacted


def enforce_job_limits(
    *,
    iterations_used: int,
    max_iterations: int,
    budget_used: float,
    max_budget: float,
) -> tuple[bool, str]:
    """Enforce builder/job iteration and budget limits without false-success."""
    if iterations_used > max_iterations:
        return False, "iteration_limit_exceeded"
    if budget_used > max_budget:
        return False, "budget_exhausted"
    return True, "within_limits"


def authorize_project_action(
    *,
    actor_project_id: str,
    target_project_id: str,
    command: str,
    allowed_commands: set[str],
    approval_granted: bool,
    requires_approval: bool = True,
) -> tuple[bool, str]:
    """Enforce cross-project isolation, command allowlist, and approval gates."""
    if actor_project_id != target_project_id:
        return False, "cross_project_access_denied"
    if command not in allowed_commands:
        return False, "command_not_authorized"
    if requires_approval and not approval_granted:
        return False, "approval_required"
    return True, "authorized"
