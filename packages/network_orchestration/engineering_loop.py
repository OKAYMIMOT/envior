"""PR 17.6 — Autonomous engineering loop.

Passes approved specifications to ENVIOR for planning, assembly, testing,
repair, and verification. Engineering cannot start from an unapproved or
invalid request.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol


class EngineeringLoopError(Exception):
    """Base error for the autonomous engineering loop."""


class EngineeringValidationError(EngineeringLoopError, ValueError):
    """Raised when an engineering request is invalid or incomplete."""


class UnapprovedEngineeringRequestError(EngineeringLoopError, PermissionError):
    """Raised when engineering is requested without valid approval."""


class EngineeringStage(StrEnum):
    """Stages of the autonomous engineering loop."""

    PLANNING = "planning"
    ASSEMBLY = "assembly"
    TESTING = "testing"
    REPAIR = "repair"
    VERIFICATION = "verification"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class EngineeringRequest:
    """Specification request submitted to the autonomous engineering loop."""

    request_id: str
    project_id: str
    spec_id: str
    spec_title: str
    spec_body: str
    approved: bool
    approved_by: str | None = None
    approval_token: str | None = None
    target_capabilities: list[str] = field(default_factory=list)
    max_repair_attempts: int = 2


@dataclass(frozen=True)
class StageResult:
    """Outcome of a single stage in the engineering loop."""

    stage: EngineeringStage
    success: bool
    summary: str
    attempt: int = 1
    artifacts: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EngineeringRunResult:
    """Final outcome of an autonomous engineering loop run."""

    request_id: str
    spec_id: str
    final_stage: EngineeringStage
    succeeded: bool
    repair_attempts_used: int
    stages: list[StageResult]
    verification_evidence: dict[str, Any] = field(default_factory=dict)


class EngineeringStageRunner(Protocol):
    """Protocol for executing each stage of the engineering loop."""

    def plan(self, request: EngineeringRequest) -> StageResult: ...

    def assemble(self, request: EngineeringRequest, plan_result: StageResult) -> StageResult: ...

    def test(
        self,
        request: EngineeringRequest,
        assembly_result: StageResult,
        attempt: int = 1,
    ) -> StageResult: ...

    def repair(
        self,
        request: EngineeringRequest,
        test_result: StageResult,
        attempt: int,
    ) -> StageResult: ...

    def verify(self, request: EngineeringRequest, test_result: StageResult) -> StageResult: ...


class DefaultEngineeringStageRunner:
    """Default deterministic stage runner for the autonomous engineering loop."""

    def plan(self, request: EngineeringRequest) -> StageResult:
        return StageResult(
            stage=EngineeringStage.PLANNING,
            success=True,
            summary=f"Planned implementation for spec {request.spec_id}",
            artifacts={
                "spec_id": request.spec_id,
                "capabilities": list(request.target_capabilities),
            },
        )

    def assemble(self, request: EngineeringRequest, plan_result: StageResult) -> StageResult:
        return StageResult(
            stage=EngineeringStage.ASSEMBLY,
            success=True,
            summary=f"Assembled components for spec {request.spec_id}",
            artifacts={"plan_summary": plan_result.summary},
        )

    def test(
        self,
        request: EngineeringRequest,
        assembly_result: StageResult,
        attempt: int = 1,
    ) -> StageResult:
        return StageResult(
            stage=EngineeringStage.TESTING,
            success=True,
            attempt=attempt,
            summary=f"Tests passed for spec {request.spec_id} on attempt {attempt}",
            artifacts={"passed": True, "attempt": attempt},
        )

    def repair(
        self,
        request: EngineeringRequest,
        test_result: StageResult,
        attempt: int,
    ) -> StageResult:
        return StageResult(
            stage=EngineeringStage.REPAIR,
            success=True,
            attempt=attempt,
            summary=f"Applied repair attempt {attempt} for spec {request.spec_id}",
            artifacts={"repaired_from": test_result.summary},
        )

    def verify(self, request: EngineeringRequest, test_result: StageResult) -> StageResult:
        return StageResult(
            stage=EngineeringStage.VERIFICATION,
            success=True,
            summary=f"Verified spec {request.spec_id}",
            artifacts={"verified": True, "test_attempt": test_result.attempt},
        )


def validate_engineering_request(request: EngineeringRequest) -> None:
    """Validate that an engineering request is well-formed and approved."""
    required_fields = {
        "request_id": request.request_id,
        "project_id": request.project_id,
        "spec_id": request.spec_id,
        "spec_title": request.spec_title,
        "spec_body": request.spec_body,
    }
    for name, value in required_fields.items():
        if not isinstance(value, str) or not value.strip():
            raise EngineeringValidationError(
                f"EngineeringRequest.{name} must be a non-empty string"
            )

    if request.max_repair_attempts < 0:
        raise EngineeringValidationError("EngineeringRequest.max_repair_attempts must be >= 0")

    if not request.approved:
        raise UnapprovedEngineeringRequestError(
            f"Engineering request {request.request_id} is not approved"
        )

    if not request.approved_by or not request.approved_by.strip():
        raise UnapprovedEngineeringRequestError(
            f"Engineering request {request.request_id} is missing approved_by"
        )

    if not request.approval_token or not request.approval_token.strip():
        raise UnapprovedEngineeringRequestError(
            f"Engineering request {request.request_id} is missing approval_token"
        )


class AutonomousEngineeringLoop:
    """Coordinates planning, assembly, testing, repair, and verification."""

    def __init__(self, runner: EngineeringStageRunner | None = None) -> None:
        self._runner: EngineeringStageRunner = runner or DefaultEngineeringStageRunner()

    def run(self, request: EngineeringRequest) -> EngineeringRunResult:
        """Execute the autonomous engineering loop for an approved, valid request."""
        validate_engineering_request(request)

        stages: list[StageResult] = []

        plan_result = self._runner.plan(request)
        stages.append(plan_result)
        if not plan_result.success:
            return EngineeringRunResult(
                request_id=request.request_id,
                spec_id=request.spec_id,
                final_stage=EngineeringStage.FAILED,
                succeeded=False,
                repair_attempts_used=0,
                stages=stages,
            )

        assembly_result = self._runner.assemble(request, plan_result)
        stages.append(assembly_result)
        if not assembly_result.success:
            return EngineeringRunResult(
                request_id=request.request_id,
                spec_id=request.spec_id,
                final_stage=EngineeringStage.FAILED,
                succeeded=False,
                repair_attempts_used=0,
                stages=stages,
            )

        repair_attempts_used = 0
        test_attempt = 1
        test_result = self._runner.test(request, assembly_result, attempt=test_attempt)
        stages.append(test_result)

        while not test_result.success and repair_attempts_used < request.max_repair_attempts:
            repair_attempts_used += 1
            repair_result = self._runner.repair(request, test_result, attempt=repair_attempts_used)
            stages.append(repair_result)
            if not repair_result.success:
                return EngineeringRunResult(
                    request_id=request.request_id,
                    spec_id=request.spec_id,
                    final_stage=EngineeringStage.FAILED,
                    succeeded=False,
                    repair_attempts_used=repair_attempts_used,
                    stages=stages,
                )

            test_attempt += 1
            test_result = self._runner.test(request, assembly_result, attempt=test_attempt)
            stages.append(test_result)

        if not test_result.success:
            return EngineeringRunResult(
                request_id=request.request_id,
                spec_id=request.spec_id,
                final_stage=EngineeringStage.FAILED,
                succeeded=False,
                repair_attempts_used=repair_attempts_used,
                stages=stages,
            )

        verify_result = self._runner.verify(request, test_result)
        stages.append(verify_result)
        if not verify_result.success:
            return EngineeringRunResult(
                request_id=request.request_id,
                spec_id=request.spec_id,
                final_stage=EngineeringStage.FAILED,
                succeeded=False,
                repair_attempts_used=repair_attempts_used,
                stages=stages,
            )

        return EngineeringRunResult(
            request_id=request.request_id,
            spec_id=request.spec_id,
            final_stage=EngineeringStage.COMPLETED,
            succeeded=True,
            repair_attempts_used=repair_attempts_used,
            stages=stages,
            verification_evidence=dict(verify_result.artifacts),
        )
