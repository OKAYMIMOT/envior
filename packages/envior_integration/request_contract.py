"""Research-to-engineering request contract and validation for ENVIOR integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class DataClassification(str, Enum):
    """Data sensitivity classification for an engineering request."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class RequestStatus(str, Enum):
    """Validation outcome for an EngineeringRequest."""

    VALID = "valid"
    REJECTED = "rejected"
    NEEDS_CLARIFICATION = "needs_clarification"


@dataclass(frozen=True)
class BudgetLimit:
    """Execution budget constraints for an engineering request."""

    max_cost_usd: float
    max_duration_seconds: int
    max_tokens: int | None = None


@dataclass(frozen=True)
class ApprovalRequirement:
    """Human approval requirements for an engineering request."""

    required: bool = False
    approver_roles: list[str] = field(default_factory=list)
    reason: str = ""


@dataclass
class EngineeringRequest:
    """Contract for translating a research problem into an ENVIOR engineering task."""

    request_id: str
    problem: str
    requirements: list[str]
    constraints: list[str]
    acceptance_criteria: list[str]
    data_classification: DataClassification
    allowed_tools: list[str]
    budget: BudgetLimit
    approval: ApprovalRequirement = field(default_factory=ApprovalRequirement)
    requester_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RequestValidationResult:
    """Result of validating an EngineeringRequest."""

    status: RequestStatus
    reasons: list[str] = field(default_factory=list)
    clarification_questions: list[str] = field(default_factory=list)

    @property
    def is_accepted(self) -> bool:
        """Return True if the request is valid and ready for execution."""
        return self.status == RequestStatus.VALID


_DISALLOWED_TOOLS = frozenset({
    "host_shell",
    "docker_socket",
    "cloud_admin",
    "unrestricted_network",
})

_UNSAFE_KEYWORDS = frozenset({
    "bypass_approval",
    "disable_sandbox",
    "exfiltrate",
})


class EngineeringRequestValidator:
    """Validates EngineeringRequest contracts, rejecting invalid/unsafe or underspecified ones."""

    def __init__(
        self,
        disallowed_tools: frozenset[str] = _DISALLOWED_TOOLS,
        min_problem_length: int = 10,
    ) -> None:
        self._disallowed_tools = disallowed_tools
        self._min_problem_length = min_problem_length

    def validate(self, request: EngineeringRequest) -> RequestValidationResult:
        """Validate an EngineeringRequest and return its status, reasons, and clarifications."""
        rejection_reasons: list[str] = []
        clarifications: list[str] = []

        if not request.request_id or not request.request_id.strip():
            rejection_reasons.append("request_id must be a non-empty string.")

        if not isinstance(request.data_classification, DataClassification):
            rejection_reasons.append("data_classification must be a valid DataClassification.")

        if request.budget.max_cost_usd <= 0:
            rejection_reasons.append("budget.max_cost_usd must be positive.")
        if request.budget.max_duration_seconds <= 0:
            rejection_reasons.append("budget.max_duration_seconds must be positive.")
        if request.budget.max_tokens is not None and request.budget.max_tokens <= 0:
            rejection_reasons.append("budget.max_tokens must be positive when specified.")

        unsafe_tools = [t for t in request.allowed_tools if t in self._disallowed_tools]
        if unsafe_tools:
            rejection_reasons.append(f"Disallowed tools requested: {', '.join(unsafe_tools)}.")

        combined_text = " ".join([request.problem, *request.requirements, *request.constraints]).lower()
        found_unsafe = [kw for kw in _UNSAFE_KEYWORDS if kw in combined_text]
        if found_unsafe:
            rejection_reasons.append(f"Unsafe directives detected: {', '.join(sorted(found_unsafe))}.")

        if request.data_classification in (DataClassification.CONFIDENTIAL, DataClassification.RESTRICTED):
            if not request.approval.required or not request.approval.approver_roles:
                rejection_reasons.append(
                    f"{request.data_classification.value} data requires approval.required=True and approver_roles."
                )

        if rejection_reasons:
            return RequestValidationResult(
                status=RequestStatus.REJECTED,
                reasons=rejection_reasons,
            )

        if not request.problem or len(request.problem.strip()) < self._min_problem_length:
            clarifications.append("Please provide a detailed problem description (at least 10 characters).")
        if not request.requirements:
            clarifications.append("Please specify at least one engineering requirement.")
        if not request.acceptance_criteria:
            clarifications.append("Please specify at least one measurable acceptance criterion.")
        if not request.allowed_tools:
            clarifications.append("Please specify the allowed_tools for this request.")

        if clarifications:
            return RequestValidationResult(
                status=RequestStatus.NEEDS_CLARIFICATION,
                reasons=["Request is underspecified."],
                clarification_questions=clarifications,
            )

        return RequestValidationResult(status=RequestStatus.VALID)
