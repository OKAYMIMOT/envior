"""Rejection and escalation workflow for FAILURE LAB (PR 7.6)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class WorkflowOutcome(str, Enum):
    """Supported outcomes for the rejection and escalation workflow."""

    REJECT = "reject"
    REVISE = "revise"
    CONDITIONAL_ACCEPTANCE = "conditional_acceptance"
    HUMAN_ESCALATION = "human_escalation"
    ACCEPTED = "accepted"


class CheckResult(BaseModel):
    """Result of an evaluation or verification check."""

    check_id: str
    name: str
    passed: bool
    blocking: bool = True
    reason: str = ""


class WorkflowDecision(BaseModel):
    """Persisted decision from the rejection and escalation workflow."""

    decision_id: str = Field(default_factory=lambda: f"dec-{uuid4().hex[:12]}")
    target_id: str
    outcome: WorkflowOutcome
    rejection_reasons: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    escalation_target: str | None = None
    failed_checks: list[CheckResult] = Field(default_factory=list)
    rationale: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("rationale")
    @classmethod
    def _rationale_must_not_be_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("rationale must be non-empty")
        return stripped


class RejectionEscalationWorkflow:
    """Manages reject, revise, conditional acceptance, and human escalation.

    Rejection reasons persist per target, and failed checks cannot be bypassed
    silently.
    """

    def __init__(self) -> None:
        self._history: dict[str, list[WorkflowDecision]] = {}

    def evaluate(
        self,
        *,
        target_id: str,
        proposed_outcome: WorkflowOutcome,
        rationale: str,
        checks: list[CheckResult] | None = None,
        rejection_reasons: list[str] | None = None,
        conditions: list[str] | None = None,
        escalation_target: str | None = None,
    ) -> WorkflowDecision:
        """Evaluate a workflow transition and persist the resulting decision."""
        if not target_id or not target_id.strip():
            raise ValueError("target_id must be non-empty")
        if not rationale or not rationale.strip():
            raise ValueError("rationale must be non-empty")

        all_checks = list(checks or [])
        failed_checks = [c for c in all_checks if not c.passed]
        blocking_failures = [c for c in failed_checks if c.blocking]

        reasons = [r.strip() for r in (rejection_reasons or []) if r and r.strip()]
        for check in failed_checks:
            check_reason = check.reason.strip() if check.reason else f"Check '{check.name}' failed"
            if check_reason not in reasons:
                reasons.append(check_reason)

        clean_conditions = [c.strip() for c in (conditions or []) if c and c.strip()]

        if proposed_outcome == WorkflowOutcome.ACCEPTED and failed_checks:
            raise ValueError(
                "Cannot accept target while checks are failing; failed checks cannot be bypassed silently."
            )

        if proposed_outcome == WorkflowOutcome.CONDITIONAL_ACCEPTANCE:
            if blocking_failures:
                raise ValueError(
                    "Cannot conditionally accept target with blocking failed checks."
                )
            if not clean_conditions:
                raise ValueError(
                    "Conditional acceptance requires at least one explicit condition."
                )

        if proposed_outcome == WorkflowOutcome.REJECT and not reasons:
            raise ValueError("Rejection requires at least one rejection reason.")

        if proposed_outcome == WorkflowOutcome.REVISE and not (reasons or clean_conditions):
            raise ValueError("Revise outcome requires at least one reason or condition.")

        resolved_escalation_target: str | None = None
        if proposed_outcome == WorkflowOutcome.HUMAN_ESCALATION:
            resolved_escalation_target = (
                escalation_target.strip()
                if escalation_target and escalation_target.strip()
                else "human_reviewer"
            )

        decision = WorkflowDecision(
            target_id=target_id.strip(),
            outcome=proposed_outcome,
            rejection_reasons=reasons,
            conditions=clean_conditions,
            escalation_target=resolved_escalation_target,
            failed_checks=failed_checks,
            rationale=rationale,
        )
        self._history.setdefault(decision.target_id, []).append(decision)
        return decision

    def get_history(self, target_id: str) -> list[WorkflowDecision]:
        """Return all persisted workflow decisions for a target."""
        return list(self._history.get(target_id, []))

    def get_rejection_reasons(self, target_id: str) -> list[str]:
        """Return all persisted rejection reasons for a target across decisions."""
        persisted: list[str] = []
        for decision in self._history.get(target_id, []):
            for reason in decision.rejection_reasons:
                if reason not in persisted:
                    persisted.append(reason)
        return persisted
