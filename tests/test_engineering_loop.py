"""Unit tests for PR 17.6 — Autonomous engineering loop."""

import pytest

from packages.network_orchestration.engineering_loop import (
    AutonomousEngineeringLoop,
    DefaultEngineeringStageRunner,
    EngineeringRequest,
    EngineeringStage,
    EngineeringValidationError,
    StageResult,
    UnapprovedEngineeringRequestError,
)


def _make_valid_request(**overrides) -> EngineeringRequest:
    defaults = {
        "request_id": "req-17-6-001",
        "project_id": "proj-envior",
        "spec_id": "spec-001",
        "spec_title": "Add autonomous loop",
        "spec_body": "Implement planning, assembly, testing, repair, and verification.",
        "approved": True,
        "approved_by": "lead-architect",
        "approval_token": "tok-approved-123",
        "target_capabilities": ["instructor-api-subsystem"],
        "max_repair_attempts": 2,
    }
    defaults.update(overrides)
    return EngineeringRequest(**defaults)


def test_happy_path_runs_all_stages():
    loop = AutonomousEngineeringLoop()
    result = loop.run(_make_valid_request())

    assert result.succeeded is True
    assert result.final_stage == EngineeringStage.COMPLETED
    assert result.repair_attempts_used == 0
    assert [s.stage for s in result.stages] == [
        EngineeringStage.PLANNING,
        EngineeringStage.ASSEMBLY,
        EngineeringStage.TESTING,
        EngineeringStage.VERIFICATION,
    ]
    assert result.verification_evidence.get("verified") is True


@pytest.mark.parametrize(
    "overrides",
    [
        {"approved": False},
        {"approved_by": None},
        {"approved_by": "   "},
        {"approval_token": None},
        {"approval_token": ""},
    ],
)
def test_unapproved_request_is_rejected_before_execution(overrides):
    class SpyRunner(DefaultEngineeringStageRunner):
        def __init__(self) -> None:
            self.called = False

        def plan(self, request: EngineeringRequest) -> StageResult:
            self.called = True
            return super().plan(request)

    spy = SpyRunner()
    loop = AutonomousEngineeringLoop(runner=spy)

    with pytest.raises(UnapprovedEngineeringRequestError):
        loop.run(_make_valid_request(**overrides))

    assert spy.called is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"request_id": ""},
        {"project_id": "  "},
        {"spec_id": ""},
        {"spec_title": ""},
        {"spec_body": "   "},
        {"max_repair_attempts": -1},
    ],
)
def test_invalid_request_is_rejected_before_execution(overrides):
    loop = AutonomousEngineeringLoop()
    with pytest.raises(EngineeringValidationError):
        loop.run(_make_valid_request(**overrides))


def test_repair_loop_recovers_from_initial_test_failure():
    class FlakyTestRunner(DefaultEngineeringStageRunner):
        def test(
            self,
            request: EngineeringRequest,
            assembly_result: StageResult,
            attempt: int = 1,
        ) -> StageResult:
            if attempt == 1:
                return StageResult(
                    stage=EngineeringStage.TESTING,
                    success=False,
                    attempt=attempt,
                    summary="Initial test failed",
                )
            return super().test(request, assembly_result, attempt=attempt)

    loop = AutonomousEngineeringLoop(runner=FlakyTestRunner())
    result = loop.run(_make_valid_request(max_repair_attempts=2))

    assert result.succeeded is True
    assert result.final_stage == EngineeringStage.COMPLETED
    assert result.repair_attempts_used == 1
    assert [s.stage for s in result.stages] == [
        EngineeringStage.PLANNING,
        EngineeringStage.ASSEMBLY,
        EngineeringStage.TESTING,
        EngineeringStage.REPAIR,
        EngineeringStage.TESTING,
        EngineeringStage.VERIFICATION,
    ]


def test_exhausted_repair_attempts_fails():
    class AlwaysFailTestRunner(DefaultEngineeringStageRunner):
        def test(
            self,
            request: EngineeringRequest,
            assembly_result: StageResult,
            attempt: int = 1,
        ) -> StageResult:
            return StageResult(
                stage=EngineeringStage.TESTING,
                success=False,
                attempt=attempt,
                summary=f"Test failed on attempt {attempt}",
            )

    loop = AutonomousEngineeringLoop(runner=AlwaysFailTestRunner())
    result = loop.run(_make_valid_request(max_repair_attempts=2))

    assert result.succeeded is False
    assert result.final_stage == EngineeringStage.FAILED
    assert result.repair_attempts_used == 2


def test_verification_failure_marks_run_failed():
    class FailVerifyRunner(DefaultEngineeringStageRunner):
        def verify(self, request: EngineeringRequest, test_result: StageResult) -> StageResult:
            return StageResult(
                stage=EngineeringStage.VERIFICATION,
                success=False,
                summary="Verification check failed",
            )

    loop = AutonomousEngineeringLoop(runner=FailVerifyRunner())
    result = loop.run(_make_valid_request())

    assert result.succeeded is False
    assert result.final_stage == EngineeringStage.FAILED
