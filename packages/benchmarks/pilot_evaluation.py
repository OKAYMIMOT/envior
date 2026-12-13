"""Controlled pilot evaluation against a baseline with safeguards (PR 22.9)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from packages.benchmarks.models import BenchmarkRun


class PilotApprovalError(PermissionError):
    """Raised when a controlled pilot is executed without explicit approval."""


class PilotOutcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    ABORTED = "aborted"


class PilotSafeguards(BaseModel):
    """Operational and governance safeguards for a controlled pilot."""

    require_approval: bool = True
    max_budget_usd: float = Field(default=10.0, gt=0.0)
    max_duration_seconds: int = Field(default=3600, gt=0)
    kill_switch_armed: bool = True
    allow_real_beneficiary_data: bool = False


class PilotApproval(BaseModel):
    """Explicit human approval record required before running a pilot."""

    approved: bool
    approved_by: str = Field(min_length=1)
    approved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    ticket_id: str | None = None


class PilotEvaluationResult(BaseModel):
    """Reproducible comparison of a controlled pilot against a baseline."""

    pilot_id: str = Field(min_length=2)
    baseline_run_id: str = Field(min_length=2)
    pilot_run_id: str = Field(min_length=2)
    outcome: PilotOutcome
    baseline_score: float = Field(ge=0.0, le=1.0)
    pilot_score: float = Field(ge=0.0, le=1.0)
    score_delta: float
    failed_or_inconclusive_cases: list[str] = Field(default_factory=list)
    safeguards_triggered: list[str] = Field(default_factory=list)
    reproducible_seed: int = Field(default=42, ge=0)
    release_claim_supported: bool
    notes: str = ""


def _mean_score(run: BenchmarkRun) -> float:
    if not run.case_results:
        return 0.0
    return sum(c.score for c in run.case_results) / len(run.case_results)


class ControlledPilotEvaluator:
    """Evaluates a controlled pilot run against a baseline with safeguards."""

    def evaluate(
        self,
        *,
        pilot_id: str,
        baseline_run: BenchmarkRun,
        pilot_run: BenchmarkRun,
        approval: PilotApproval | None,
        safeguards: PilotSafeguards | None = None,
        min_sample_size: int = 1,
        min_improvement: float = 0.0,
        cost_usd: float = 0.0,
        duration_seconds: int = 0,
        reproducible_seed: int = 42,
    ) -> PilotEvaluationResult:
        """Compare pilot_run against baseline_run, enforcing approval and safeguards."""
        cfg = safeguards or PilotSafeguards()
        if cfg.require_approval and (approval is None or not approval.approved):
            raise PilotApprovalError("Controlled pilot evaluation requires explicit approval.")

        triggered: list[str] = []
        if cost_usd > cfg.max_budget_usd:
            triggered.append(f"budget_exceeded:{cost_usd}>{cfg.max_budget_usd}")
        if duration_seconds > cfg.max_duration_seconds:
            triggered.append(f"duration_exceeded:{duration_seconds}>{cfg.max_duration_seconds}")

        baseline_score = _mean_score(baseline_run)
        pilot_score = _mean_score(pilot_run)
        score_delta = round(pilot_score - baseline_score, 6)

        failed_cases = [
            c.fixture_id
            for c in pilot_run.case_results
            if not c.passed or c.error is not None
        ]

        if triggered:
            return PilotEvaluationResult(
                pilot_id=pilot_id,
                baseline_run_id=baseline_run.run_id,
                pilot_run_id=pilot_run.run_id,
                outcome=PilotOutcome.ABORTED,
                baseline_score=baseline_score,
                pilot_score=pilot_score,
                score_delta=score_delta,
                failed_or_inconclusive_cases=failed_cases,
                safeguards_triggered=triggered,
                reproducible_seed=reproducible_seed,
                release_claim_supported=False,
                notes="Pilot aborted due to triggered operational safeguards.",
            )

        if (
            len(pilot_run.case_results) < min_sample_size
            or len(baseline_run.case_results) < min_sample_size
        ):
            return PilotEvaluationResult(
                pilot_id=pilot_id,
                baseline_run_id=baseline_run.run_id,
                pilot_run_id=pilot_run.run_id,
                outcome=PilotOutcome.INCONCLUSIVE,
                baseline_score=baseline_score,
                pilot_score=pilot_score,
                score_delta=score_delta,
                failed_or_inconclusive_cases=failed_cases,
                safeguards_triggered=[],
                reproducible_seed=reproducible_seed,
                release_claim_supported=False,
                notes="Inconclusive: sample size below minimum threshold.",
            )

        if failed_cases or score_delta < min_improvement:
            return PilotEvaluationResult(
                pilot_id=pilot_id,
                baseline_run_id=baseline_run.run_id,
                pilot_run_id=pilot_run.run_id,
                outcome=PilotOutcome.FAILED,
                baseline_score=baseline_score,
                pilot_score=pilot_score,
                score_delta=score_delta,
                failed_or_inconclusive_cases=failed_cases,
                safeguards_triggered=[],
                reproducible_seed=reproducible_seed,
                release_claim_supported=False,
                notes="Pilot failed acceptance criteria; failed cases remain visible.",
            )

        return PilotEvaluationResult(
            pilot_id=pilot_id,
            baseline_run_id=baseline_run.run_id,
            pilot_run_id=pilot_run.run_id,
            outcome=PilotOutcome.PASSED,
            baseline_score=baseline_score,
            pilot_score=pilot_score,
            score_delta=score_delta,
            failed_or_inconclusive_cases=[],
            safeguards_triggered=[],
            reproducible_seed=reproducible_seed,
            release_claim_supported=True,
            notes="Controlled pilot passed all acceptance criteria.",
        )
