"""Unit tests for the bounded repair loop (PR 14.7)."""

from __future__ import annotations

from workers.testing.bounded_repair import (
    CheckRunResult,
    RepairBudget,
    RepairStopReason,
    review_diff,
    run_bounded_repair_loop,
)

_VALID_DIFF = """\
--- a/app/calc.py
+++ b/app/calc.py
@@ -1,2 +1,2 @@
-def add(a, b): return a - b
+def add(a, b): return a + b
"""


def test_repair_loop_resolves_after_affected_and_full_checks() -> None:
    initial = CheckRunResult(
        passed=False,
        scope="affected",
        failure_signature="AssertionError: add(1, 2) == -1",
    )
    proposals = [_VALID_DIFF, _VALID_DIFF]

    def propose_patch(attempt: int, _sig, _diag):
        return proposals[attempt - 1]

    def run_affected(_diff: str) -> CheckRunResult:
        if len(seen_affected) == 0:
            seen_affected.append(1)
            return CheckRunResult(
                passed=False,
                scope="affected",
                failure_signature="AssertionError: edge case",
            )
        seen_affected.append(2)
        return CheckRunResult(passed=True, scope="affected")

    def run_full(_diff: str) -> CheckRunResult:
        return CheckRunResult(passed=True, scope="full")

    seen_affected: list[int] = []
    budget = RepairBudget(max_attempts=3, max_repeated_failures=2)
    result = run_bounded_repair_loop(
        initial_failure=initial,
        propose_patch=propose_patch,
        run_affected_checks=run_affected,
        run_full_checks=run_full,
        budget=budget,
    )

    assert result.resolved is True
    assert result.stop_reason == RepairStopReason.RESOLVED
    assert result.attempts_used == 2
    assert result.attempts[0].resolved is False
    assert result.attempts[1].resolved is True
    assert result.attempts[1].affected_check is not None
    assert result.attempts[1].full_check is not None
    assert result.attempts[1].diff_review.approved is True


def test_repair_loop_stops_on_budget_exhausted() -> None:
    initial = CheckRunResult(
        passed=False,
        scope="affected",
        failure_signature="err-0",
    )

    def propose_patch(_attempt: int, _sig, _diag):
        return _VALID_DIFF

    def run_affected(_diff: str) -> CheckRunResult:
        idx = len(calls) + 1
        calls.append(idx)
        return CheckRunResult(
            passed=False,
            scope="affected",
            failure_signature=f"err-{idx}",
        )

    calls: list[int] = []
    budget = RepairBudget(max_attempts=2, max_repeated_failures=2)
    result = run_bounded_repair_loop(
        initial_failure=initial,
        propose_patch=propose_patch,
        run_affected_checks=run_affected,
        budget=budget,
    )

    assert result.resolved is False
    assert result.stop_reason == RepairStopReason.BUDGET_EXHAUSTED
    assert result.attempts_used == 2
    assert result.final_failure_signature == "err-2"


def test_repair_loop_stops_on_repeated_failure() -> None:
    initial = CheckRunResult(
        passed=False,
        scope="affected",
        failure_signature="same-err",
    )

    result = run_bounded_repair_loop(
        initial_failure=initial,
        propose_patch=lambda _a, _s, _d: _VALID_DIFF,
        run_affected_checks=lambda _d: CheckRunResult(
            passed=False,
            scope="affected",
            failure_signature="same-err",
        ),
        budget=RepairBudget(max_attempts=5, max_repeated_failures=2),
    )

    assert result.resolved is False
    assert result.stop_reason == RepairStopReason.REPEATED_FAILURE
    assert result.attempts_used == 2
    assert result.final_failure_signature == "same-err"


def test_repair_loop_stops_on_rejected_diff() -> None:
    initial = CheckRunResult(
        passed=False,
        scope="affected",
        failure_signature="err",
    )

    result = run_bounded_repair_loop(
        initial_failure=initial,
        propose_patch=lambda _a, _s, _d: _VALID_DIFF,
        run_affected_checks=lambda _d: CheckRunResult(passed=True, scope="affected"),
        diff_reviewer=lambda d: review_diff(d, blocked_paths=("app/calc.py",)),
    )

    assert result.resolved is False
    assert result.stop_reason == RepairStopReason.DIFF_REJECTED
    assert result.attempts_used == 1
    assert result.attempts[0].diff_review.approved is False


def test_repair_loop_stops_when_no_patch_proposed() -> None:
    initial = CheckRunResult(
        passed=False,
        scope="affected",
        failure_signature="err",
    )

    result = run_bounded_repair_loop(
        initial_failure=initial,
        propose_patch=lambda _a, _s, _d: None,
        run_affected_checks=lambda _d: CheckRunResult(passed=True, scope="affected"),
    )

    assert result.resolved is False
    assert result.stop_reason == RepairStopReason.NO_PATCH_PROPOSED
    assert result.attempts_used == 0
