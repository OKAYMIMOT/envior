"""Autonomous Engineering and Bounded Repair Loop (PR 10).

Detects build/dependency/migration/API/UI/integration failures, captures logs,
diagnoses root causes, applies bounded fixes, runs targeted + full regression
suites, stops on repeated identical failures (no infinite retries), and preserves
every attempt and its outcome.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class FailureCategory(StrEnum):
    BUILD = "build"
    DEPENDENCY = "dependency"
    MIGRATION = "migration"
    API = "api"
    UI = "ui"
    INTEGRATION = "integration"


class RepairAttemptRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    attempt: int
    failure_category: FailureCategory
    failure_signature: str
    diagnosis: str
    patch_applied: str
    targeted_passed: bool
    full_regression_passed: bool


class RepairLoopReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    resolved: bool
    stopped_reason: str
    attempts: list[RepairAttemptRecord] = Field(default_factory=list)


@dataclass
class CheckOutcome:
    passed: bool
    category: FailureCategory = FailureCategory.INTEGRATION
    logs: str = ""


class AutonomousRepairLoop:
    """Bounded diagnose -> patch -> targeted retest -> full regression loop."""

    def __init__(self, *, max_attempts: int = 3) -> None:
        self.max_attempts = max_attempts

    def run(
        self,
        *,
        run_targeted: Callable[[], CheckOutcome],
        run_full_regression: Callable[[], CheckOutcome],
        apply_fix: Callable[[FailureCategory, str, int], str],
    ) -> RepairLoopReport:
        attempts: list[RepairAttemptRecord] = []
        seen_signatures: set[str] = set()

        for attempt_num in range(1, self.max_attempts + 1):
            check = run_targeted()
            if check.passed:
                full = run_full_regression()
                if full.passed:
                    return RepairLoopReport(
                        resolved=True,
                        stopped_reason="verified_green",
                        attempts=attempts,
                    )
                check = full

            sig = f"{check.category.value}:{check.logs.strip()[:120]}"
            if sig in seen_signatures:
                attempts.append(
                    RepairAttemptRecord(
                        attempt=attempt_num,
                        failure_category=check.category,
                        failure_signature=sig,
                        diagnosis=f"Repeated identical failure detected: {sig}",
                        patch_applied="none (loop breaker)",
                        targeted_passed=False,
                        full_regression_passed=False,
                    )
                )
                return RepairLoopReport(
                    resolved=False,
                    stopped_reason="repeated_failure_detected",
                    attempts=attempts,
                )
            seen_signatures.add(sig)

            diagnosis = f"Root cause in {check.category.value}: {check.logs.strip()[:120]}"
            patch = apply_fix(check.category, check.logs, attempt_num)
            post_targeted = run_targeted()
            post_full = run_full_regression() if post_targeted.passed else CheckOutcome(False)
            attempts.append(
                RepairAttemptRecord(
                    attempt=attempt_num,
                    failure_category=check.category,
                    failure_signature=sig,
                    diagnosis=diagnosis,
                    patch_applied=patch,
                    targeted_passed=post_targeted.passed,
                    full_regression_passed=post_full.passed,
                )
            )
            if post_targeted.passed and post_full.passed:
                return RepairLoopReport(
                    resolved=True,
                    stopped_reason="repaired_and_verified",
                    attempts=attempts,
                )

        return RepairLoopReport(
            resolved=False,
            stopped_reason="max_attempts_exhausted",
            attempts=attempts,
        )
