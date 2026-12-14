"""PR 10: Autonomous Engineering and Bounded Repair Loop tests."""

from __future__ import annotations

from workers.testing.autonomous_repair_loop import (
    AutonomousRepairLoop,
    CheckOutcome,
    FailureCategory,
)


def test_repair_loop_fixes_controlled_failure_and_revalidates() -> None:
    state = {"bug_present": True}

    def targeted() -> CheckOutcome:
        if state["bug_present"]:
            return CheckOutcome(False, FailureCategory.API, "AssertionError: 500 on /api/v1/items")
        return CheckOutcome(True)

    def full_reg() -> CheckOutcome:
        return CheckOutcome(not state["bug_present"])

    def fix(_cat: FailureCategory, _logs: str, _attempt: int) -> str:
        state["bug_present"] = False
        return "fixed null dereference in /api/v1/items"

    report = AutonomousRepairLoop(max_attempts=3).run(
        run_targeted=targeted,
        run_full_regression=full_reg,
        apply_fix=fix,
    )
    assert report.resolved is True
    assert report.stopped_reason == "repaired_and_verified"
    assert len(report.attempts) == 1
    assert report.attempts[0].full_regression_passed is True


def test_repair_loop_stops_on_repeated_identical_failure() -> None:
    def always_fail() -> CheckOutcome:
        return CheckOutcome(False, FailureCategory.MIGRATION, "OperationalError: locked table")

    report = AutonomousRepairLoop(max_attempts=5).run(
        run_targeted=always_fail,
        run_full_regression=always_fail,
        apply_fix=lambda _c, _l, _a: "noop patch",
    )
    assert report.resolved is False
    assert report.stopped_reason == "repeated_failure_detected"
    assert len(report.attempts) == 2
