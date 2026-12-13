"""Bounded repair loop for build and test failures (PR 14.7).

Allows limited repair attempts with diff review and re-running of
affected and full checks. Records each attempt, budget, diff review,
and test results, stopping on resolution, budget exhaustion, diff
rejection, or repeated identical failures.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional

from workers.testing.failure_diagnosis import DiagnosisReport


class RepairStopReason(str, Enum):
    """Reason the bounded repair loop terminated."""

    RESOLVED = "resolved"
    BUDGET_EXHAUSTED = "budget_exhausted"
    REPEATED_FAILURE = "repeated_failure"
    DIFF_REJECTED = "diff_rejected"
    NO_PATCH_PROPOSED = "no_patch_proposed"


@dataclass(frozen=True)
class RepairBudget:
    """Execution bounds for the repair loop."""

    max_attempts: int = 3
    max_repeated_failures: int = 2
    max_diff_lines: int = 500

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if self.max_repeated_failures < 1:
            raise ValueError("max_repeated_failures must be >= 1")
        if self.max_diff_lines < 1:
            raise ValueError("max_diff_lines must be >= 1")


@dataclass(frozen=True)
class DiffReviewResult:
    """Outcome of reviewing a proposed repair diff."""

    approved: bool
    reason: str
    diff_lines_changed: int
    files_touched: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CheckRunResult:
    """Result of running affected or full verification checks."""

    passed: bool
    scope: str  # "affected" or "full"
    failure_signature: Optional[str] = None
    output: str = ""
    diagnosis: Optional[DiagnosisReport] = None


@dataclass
class RepairAttempt:
    """Recorded state for a single repair attempt."""

    attempt_number: int
    diff_text: str
    diff_review: DiffReviewResult
    affected_check: Optional[CheckRunResult] = None
    full_check: Optional[CheckRunResult] = None
    resolved: bool = False


@dataclass
class RepairLoopResult:
    """Final recorded outcome of a bounded repair loop run."""

    stop_reason: RepairStopReason
    resolved: bool
    budget: RepairBudget
    attempts: list[RepairAttempt] = field(default_factory=list)
    final_failure_signature: Optional[str] = None

    @property
    def attempts_used(self) -> int:
        """Return the number of repair attempts executed."""
        return len(self.attempts)


def _extract_files_from_diff(diff_text: str) -> list[str]:
    files: list[str] = []
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:].strip()
            if path and path not in files:
                files.append(path)
    return files


def review_diff(
    diff_text: str,
    max_lines: int = 500,
    blocked_paths: tuple[str, ...] = (),
) -> DiffReviewResult:
    """Review a unified diff against size and path policies."""
    if not diff_text or not diff_text.strip():
        return DiffReviewResult(
            approved=False,
            reason="Empty diff cannot be applied.",
            diff_lines_changed=0,
            files_touched=[],
        )

    lines = diff_text.splitlines()
    changed_lines = sum(
        1
        for line in lines
        if (line.startswith("+") and not line.startswith("+++"))
        or (line.startswith("-") and not line.startswith("---"))
    )
    files_touched = _extract_files_from_diff(diff_text)

    if changed_lines > max_lines:
        return DiffReviewResult(
            approved=False,
            reason=f"Diff exceeds max_lines ({changed_lines} > {max_lines}).",
            diff_lines_changed=changed_lines,
            files_touched=files_touched,
        )

    for file_path in files_touched:
        if any(blocked in file_path for blocked in blocked_paths):
            return DiffReviewResult(
                approved=False,
                reason=f"Diff touches blocked path: {file_path}",
                diff_lines_changed=changed_lines,
                files_touched=files_touched,
            )

    return DiffReviewResult(
        approved=True,
        reason="Diff approved.",
        diff_lines_changed=changed_lines,
        files_touched=files_touched,
    )


def run_bounded_repair_loop(
    initial_failure: CheckRunResult,
    propose_patch: Callable[[int, Optional[str], Optional[DiagnosisReport]], Optional[str]],
    run_affected_checks: Callable[[str], CheckRunResult],
    run_full_checks: Optional[Callable[[str], CheckRunResult]] = None,
    budget: Optional[RepairBudget] = None,
    diff_reviewer: Optional[Callable[[str], DiffReviewResult]] = None,
) -> RepairLoopResult:
    """Execute a bounded repair loop with diff review and check re-runs."""
    active_budget = budget or RepairBudget()
    reviewer = diff_reviewer or (
        lambda diff: review_diff(diff, max_lines=active_budget.max_diff_lines)
    )

    attempts: list[RepairAttempt] = []
    current_failure = initial_failure
    last_signature = initial_failure.failure_signature
    consecutive_repeats = 0

    for attempt_num in range(1, active_budget.max_attempts + 1):
        diff_text = propose_patch(
            attempt_num,
            current_failure.failure_signature,
            current_failure.diagnosis,
        )
        if not diff_text or not diff_text.strip():
            return RepairLoopResult(
                stop_reason=RepairStopReason.NO_PATCH_PROPOSED,
                resolved=False,
                budget=active_budget,
                attempts=attempts,
                final_failure_signature=current_failure.failure_signature,
            )

        diff_review = reviewer(diff_text)
        if not diff_review.approved:
            attempts.append(
                RepairAttempt(
                    attempt_number=attempt_num,
                    diff_text=diff_text,
                    diff_review=diff_review,
                    resolved=False,
                )
            )
            return RepairLoopResult(
                stop_reason=RepairStopReason.DIFF_REJECTED,
                resolved=False,
                budget=active_budget,
                attempts=attempts,
                final_failure_signature=current_failure.failure_signature,
            )

        affected_result = run_affected_checks(diff_text)
        full_result: Optional[CheckRunResult] = None

        if affected_result.passed:
            if run_full_checks is not None:
                full_result = run_full_checks(diff_text)
                if full_result.passed:
                    attempts.append(
                        RepairAttempt(
                            attempt_number=attempt_num,
                            diff_text=diff_text,
                            diff_review=diff_review,
                            affected_check=affected_result,
                            full_check=full_result,
                            resolved=True,
                        )
                    )
                    return RepairLoopResult(
                        stop_reason=RepairStopReason.RESOLVED,
                        resolved=True,
                        budget=active_budget,
                        attempts=attempts,
                        final_failure_signature=None,
                    )
                current_failure = full_result
            else:
                attempts.append(
                    RepairAttempt(
                        attempt_number=attempt_num,
                        diff_text=diff_text,
                        diff_review=diff_review,
                        affected_check=affected_result,
                        full_check=None,
                        resolved=True,
                    )
                )
                return RepairLoopResult(
                    stop_reason=RepairStopReason.RESOLVED,
                    resolved=True,
                    budget=active_budget,
                    attempts=attempts,
                    final_failure_signature=None,
                )
        else:
            current_failure = affected_result

        attempts.append(
            RepairAttempt(
                attempt_number=attempt_num,
                diff_text=diff_text,
                diff_review=diff_review,
                affected_check=affected_result,
                full_check=full_result,
                resolved=False,
            )
        )

        new_sig = current_failure.failure_signature
        if new_sig and new_sig == last_signature:
            consecutive_repeats += 1
        else:
            consecutive_repeats = 1 if new_sig else 0
            last_signature = new_sig

        if consecutive_repeats >= active_budget.max_repeated_failures:
            return RepairLoopResult(
                stop_reason=RepairStopReason.REPEATED_FAILURE,
                resolved=False,
                budget=active_budget,
                attempts=attempts,
                final_failure_signature=new_sig,
            )

    return RepairLoopResult(
        stop_reason=RepairStopReason.BUDGET_EXHAUSTED,
        resolved=False,
        budget=active_budget,
        attempts=attempts,
        final_failure_signature=current_failure.failure_signature,
    )
