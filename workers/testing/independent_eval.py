"""Independent build evaluation for PR 14.8.

Evaluates build outputs using a separate test/evaluation path so that
the same generation process cannot self-certify its own output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import uuid


class SelfCertificationError(ValueError):
    """Raised when a generation process attempts to self-certify its output."""


class EvaluationPath(str, Enum):
    """Supported independent evaluation paths."""

    INDEPENDENT_TEST_SUITE = "independent_test_suite"
    SANDBOX_REPLAY = "sandbox_replay"
    EXTERNAL_VERIFIER = "external_verifier"


@dataclass(frozen=True)
class EvaluationCheck:
    """Single independent verification check."""

    name: str
    passed: bool
    evidence: str = ""


@dataclass(frozen=True)
class IndependentEvaluationRequest:
    """Input for evaluating a build revision independently."""

    build_revision: str
    generator_process_id: str
    evaluator_process_id: str
    evaluation_path: EvaluationPath
    checks: list[EvaluationCheck] = field(default_factory=list)


@dataclass(frozen=True)
class IndependentEvaluationResult:
    """Outcome of an independent build evaluation."""

    evaluation_id: str
    build_revision: str
    generator_process_id: str
    evaluator_process_id: str
    evaluation_path: EvaluationPath
    certified: bool
    passed_checks: list[str]
    failed_checks: list[str]
    rejection_reason: str | None = None


class IndependentBuildEvaluator:
    """Evaluates build outputs via an independent process and path."""

    def evaluate(
        self, request: IndependentEvaluationRequest
    ) -> IndependentEvaluationResult:
        """Evaluate a build revision, rejecting any self-certification attempt."""
        if not request.build_revision.strip():
            raise ValueError("build_revision must not be empty")
        if not request.generator_process_id.strip():
            raise ValueError("generator_process_id must not be empty")
        if not request.evaluator_process_id.strip():
            raise ValueError("evaluator_process_id must not be empty")

        if request.generator_process_id == request.evaluator_process_id:
            raise SelfCertificationError(
                f"Process '{request.generator_process_id}' cannot self-certify its own build."
            )

        passed = [c.name for c in request.checks if c.passed]
        failed = [c.name for c in request.checks if not c.passed]

        if not request.checks:
            return IndependentEvaluationResult(
                evaluation_id=f"eval-{uuid.uuid4().hex[:12]}",
                build_revision=request.build_revision,
                generator_process_id=request.generator_process_id,
                evaluator_process_id=request.evaluator_process_id,
                evaluation_path=request.evaluation_path,
                certified=False,
                passed_checks=[],
                failed_checks=[],
                rejection_reason="No independent evaluation checks were executed.",
            )

        certified = len(failed) == 0
        rejection_reason = (
            None
            if certified
            else f"Failed independent checks: {', '.join(failed)}"
        )

        return IndependentEvaluationResult(
            evaluation_id=f"eval-{uuid.uuid4().hex[:12]}",
            build_revision=request.build_revision,
            generator_process_id=request.generator_process_id,
            evaluator_process_id=request.evaluator_process_id,
            evaluation_path=request.evaluation_path,
            certified=certified,
            passed_checks=passed,
            failed_checks=failed,
            rejection_reason=rejection_reason,
        )
