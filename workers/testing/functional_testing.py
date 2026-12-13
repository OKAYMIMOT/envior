"""Functional testing runner for end-to-end workflows linked to build revisions."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass
class WorkflowStep:
    """A single step in an end-to-end functional test workflow."""

    name: str
    action: Callable[[dict[str, Any]], dict[str, Any]]
    expected_outcomes: dict[str, Any] = field(default_factory=dict)


@dataclass
class StepResult:
    """Machine-readable result for a single workflow step."""

    step_name: str
    passed: bool
    actual_outcomes: dict[str, Any]
    expected_outcomes: dict[str, Any]
    duration_ms: float
    error: str | None = None


@dataclass
class FunctionalTestReport:
    """Machine-readable functional test report linked to a build revision."""

    workflow_name: str
    build_revision: str
    passed: bool
    total_steps: int
    passed_steps: int
    failed_steps: int
    duration_ms: float
    step_results: list[StepResult]
    executed_at: str

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation."""
        return asdict(self)

    def to_json(self) -> str:
        """Return a machine-readable JSON string representation."""
        return json.dumps(self.to_dict(), indent=2)


class FunctionalTestRunner:
    """Runs end-to-end workflows and verifies observable outcomes."""

    def run_workflow(
        self,
        workflow_name: str,
        steps: list[WorkflowStep],
        build_revision: str,
        initial_context: dict[str, Any] | None = None,
    ) -> FunctionalTestReport:
        """Execute a workflow's steps and verify observable outcomes."""
        if not build_revision or not build_revision.strip():
            raise ValueError("build_revision must be a non-empty string")

        context: dict[str, Any] = dict(initial_context or {})
        step_results: list[StepResult] = []
        workflow_start = time.perf_counter()

        for step in steps:
            step_start = time.perf_counter()
            error: str | None = None
            actual: dict[str, Any] = {}
            passed = False

            try:
                result = step.action(context)
                actual = dict(result) if isinstance(result, dict) else {"result": result}
                context.update(actual)
                passed = self._verify_outcomes(actual, step.expected_outcomes)
                if not passed:
                    error = (
                        f"Outcome mismatch: expected {step.expected_outcomes}, "
                        f"got {actual}"
                    )
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                passed = False

            step_duration = (time.perf_counter() - step_start) * 1000.0
            step_results.append(
                StepResult(
                    step_name=step.name,
                    passed=passed,
                    actual_outcomes=actual,
                    expected_outcomes=dict(step.expected_outcomes),
                    duration_ms=round(step_duration, 3),
                    error=error,
                )
            )

        total_duration = (time.perf_counter() - workflow_start) * 1000.0
        passed_count = sum(1 for r in step_results if r.passed)
        failed_count = len(step_results) - passed_count

        return FunctionalTestReport(
            workflow_name=workflow_name,
            build_revision=build_revision.strip(),
            passed=failed_count == 0,
            total_steps=len(step_results),
            passed_steps=passed_count,
            failed_steps=failed_count,
            duration_ms=round(total_duration, 3),
            step_results=step_results,
            executed_at=datetime.now(UTC).isoformat(),
        )

    def run_suite(
        self,
        workflows: dict[str, list[WorkflowStep]],
        build_revision: str,
        initial_context: dict[str, Any] | None = None,
    ) -> list[FunctionalTestReport]:
        """Execute multiple workflows against the same build revision."""
        return [
            self.run_workflow(name, steps, build_revision, initial_context)
            for name, steps in workflows.items()
        ]

    @staticmethod
    def _verify_outcomes(
        actual: dict[str, Any], expected: dict[str, Any]
    ) -> bool:
        """Verify all expected key/value pairs are present in actual outcomes."""
        for key, value in expected.items():
            if key not in actual or actual[key] != value:
                return False
        return True
