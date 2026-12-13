"""Unit tests for PR 14.8 — Independent build evaluation."""

import pytest

from workers.testing.independent_eval import (
    EvaluationCheck,
    EvaluationPath,
    IndependentBuildEvaluator,
    IndependentEvaluationRequest,
    SelfCertificationError,
)


def test_independent_evaluation_certifies_when_all_checks_pass() -> None:
    evaluator = IndependentBuildEvaluator()
    request = IndependentEvaluationRequest(
        build_revision="rev-abc123",
        generator_process_id="gen-worker-1",
        evaluator_process_id="eval-worker-2",
        evaluation_path=EvaluationPath.INDEPENDENT_TEST_SUITE,
        checks=[
            EvaluationCheck(name="unit_tests", passed=True, evidence="12 passed"),
            EvaluationCheck(name="contract_check", passed=True, evidence="schema valid"),
        ],
    )

    result = evaluator.evaluate(request)

    assert result.certified is True
    assert result.build_revision == "rev-abc123"
    assert result.generator_process_id == "gen-worker-1"
    assert result.evaluator_process_id == "eval-worker-2"
    assert result.evaluation_path == EvaluationPath.INDEPENDENT_TEST_SUITE
    assert result.passed_checks == ["unit_tests", "contract_check"]
    assert result.failed_checks == []
    assert result.rejection_reason is None
    assert result.evaluation_id.startswith("eval-")


def test_self_certification_is_rejected() -> None:
    evaluator = IndependentBuildEvaluator()
    request = IndependentEvaluationRequest(
        build_revision="rev-abc123",
        generator_process_id="gen-worker-1",
        evaluator_process_id="gen-worker-1",
        evaluation_path=EvaluationPath.SANDBOX_REPLAY,
        checks=[EvaluationCheck(name="unit_tests", passed=True)],
    )

    with pytest.raises(SelfCertificationError, match="cannot self-certify"):
        evaluator.evaluate(request)


def test_failed_checks_prevent_certification() -> None:
    evaluator = IndependentBuildEvaluator()
    request = IndependentEvaluationRequest(
        build_revision="rev-def456",
        generator_process_id="gen-worker-1",
        evaluator_process_id="eval-worker-3",
        evaluation_path=EvaluationPath.EXTERNAL_VERIFIER,
        checks=[
            EvaluationCheck(name="unit_tests", passed=True),
            EvaluationCheck(name="smoke_test", passed=False, evidence="timeout"),
        ],
    )

    result = evaluator.evaluate(request)

    assert result.certified is False
    assert result.passed_checks == ["unit_tests"]
    assert result.failed_checks == ["smoke_test"]
    assert result.rejection_reason == "Failed independent checks: smoke_test"


def test_empty_checks_cannot_certify() -> None:
    evaluator = IndependentBuildEvaluator()
    request = IndependentEvaluationRequest(
        build_revision="rev-empty",
        generator_process_id="gen-worker-1",
        evaluator_process_id="eval-worker-2",
        evaluation_path=EvaluationPath.INDEPENDENT_TEST_SUITE,
        checks=[],
    )

    result = evaluator.evaluate(request)

    assert result.certified is False
    assert result.rejection_reason == "No independent evaluation checks were executed."


def test_empty_identifiers_raise_value_error() -> None:
    evaluator = IndependentBuildEvaluator()
    request = IndependentEvaluationRequest(
        build_revision=" ",
        generator_process_id="gen-1",
        evaluator_process_id="eval-1",
        evaluation_path=EvaluationPath.INDEPENDENT_TEST_SUITE,
    )

    with pytest.raises(ValueError, match="build_revision"):
        evaluator.evaluate(request)
