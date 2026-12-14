"""PR 7.5: Reproducibility harness for re-running evaluations from stored snapshots."""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from packages.failure_lab.reproduction_check import (
    CalculationSpec,
    EnvironmentSpec,
    OutputDiff,
    ReproductionChecker,
    ReproductionStatus,
    _compare_outputs,
)


@dataclass(frozen=True)
class EvaluationSnapshot:
    """Stored inputs, versions, configuration, and expected output for an evaluation."""

    snapshot_id: str
    name: str
    inputs: dict[str, Any]
    versions: dict[str, str]
    configuration: dict[str, Any]
    expected_output: Any
    environment: EnvironmentSpec = field(default_factory=EnvironmentSpec)
    permitted: bool = True
    runner: Callable[[dict[str, Any]], Any] | None = None
    script: str | None = None


@dataclass(frozen=True)
class DifferenceExplanation:
    """Visible, human-readable explanation for a reproduction difference."""

    category: str
    location: str
    explanation: str


@dataclass(frozen=True)
class HarnessReport:
    """Result of re-running an evaluation snapshot through the reproducibility harness."""

    snapshot_id: str
    status: ReproductionStatus
    is_reproducible: bool
    reproduced_output: Any
    output_diff: OutputDiff
    version_diffs: list[str] = field(default_factory=list)
    config_diffs: list[str] = field(default_factory=list)
    explanations: list[DifferenceExplanation] = field(default_factory=list)
    error: str | None = None


def _explain_diffs(
    *,
    status: ReproductionStatus,
    output_diffs: list[str],
    version_diffs: list[str],
    config_diffs: list[str],
    error: str | None,
) -> list[DifferenceExplanation]:
    """Generate structured explanations for all detected reproduction differences."""
    explanations: list[DifferenceExplanation] = []

    if status == ReproductionStatus.DENIED:
        explanations.append(
            DifferenceExplanation(
                category="permission_denied",
                location="snapshot.permitted",
                explanation=error or "Evaluation snapshot is not permitted to re-run.",
            )
        )
        return explanations

    if status == ReproductionStatus.ERROR:
        explanations.append(
            DifferenceExplanation(
                category="execution_error",
                location="runner",
                explanation=f"Evaluation failed during reproduction: {error or 'unknown error'}.",
            )
        )

    for diff in version_diffs:
        explanations.append(
            DifferenceExplanation(
                category="version_drift",
                location=diff.split(":", 1)[0],
                explanation=f"Version mismatch detected ({diff}); this may alter evaluation behavior.",
            )
        )

    for diff in config_diffs:
        explanations.append(
            DifferenceExplanation(
                category="config_drift",
                location=diff.split(":", 1)[0],
                explanation=f"Configuration mismatch detected ({diff}); parameters differ from stored snapshot.",
            )
        )

    for diff in output_diffs:
        explanations.append(
            DifferenceExplanation(
                category="output_mismatch",
                location=diff.split(":", 1)[0],
                explanation=f"Reproduced output differs from stored expected output ({diff}).",
            )
        )

    return explanations


class ReproducibilityHarness:
    """Re-runs research or engineering evaluations from stored inputs, versions, and configs."""

    def __init__(self, checker: ReproductionChecker | None = None) -> None:
        self._checker = checker or ReproductionChecker()
        self._snapshots: dict[str, EvaluationSnapshot] = {}

    def register(self, snapshot: EvaluationSnapshot) -> None:
        """Store an evaluation snapshot for later reproduction."""
        self._snapshots[snapshot.snapshot_id] = snapshot

    def get(self, snapshot_id: str) -> EvaluationSnapshot:
        """Retrieve a stored evaluation snapshot by ID."""
        if snapshot_id not in self._snapshots:
            raise KeyError(f"Unknown evaluation snapshot: {snapshot_id}")
        return self._snapshots[snapshot_id]

    def rerun(
        self,
        snapshot_id: str,
        *,
        current_versions: dict[str, str] | None = None,
        current_configuration: dict[str, Any] | None = None,
        runner_override: Callable[[dict[str, Any]], Any] | None = None,
    ) -> HarnessReport:
        """Re-run a stored evaluation and explain any differences."""
        snapshot = self.get(snapshot_id)

        version_diffs = (
            _compare_outputs(snapshot.versions, current_versions, path="versions")
            if current_versions is not None
            else []
        )
        config_diffs = (
            _compare_outputs(snapshot.configuration, current_configuration, path="configuration")
            if current_configuration is not None
            else []
        )

        calc = CalculationSpec(
            calc_id=snapshot.snapshot_id,
            name=snapshot.name,
            permitted=snapshot.permitted,
            inputs=copy.deepcopy(snapshot.inputs),
            expected_output=copy.deepcopy(snapshot.expected_output),
            runner=runner_override or snapshot.runner,
            script=snapshot.script,
        )

        record = self._checker.reproduce(
            calc,
            environment=snapshot.environment,
        )

        explanations = _explain_diffs(
            status=record.status,
            output_diffs=record.diff.differences,
            version_diffs=version_diffs,
            config_diffs=config_diffs,
            error=record.error,
        )

        is_reproducible = (
            record.status == ReproductionStatus.MATCHED and not version_diffs and not config_diffs
        )

        return HarnessReport(
            snapshot_id=snapshot.snapshot_id,
            status=record.status,
            is_reproducible=is_reproducible,
            reproduced_output=record.output,
            output_diff=record.diff,
            version_diffs=version_diffs,
            config_diffs=config_diffs,
            explanations=explanations,
            error=record.error,
        )
