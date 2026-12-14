"""Unit tests for PR 9.2 — Research-to-engineering request contract."""

from packages.envior_integration import (
    ApprovalRequirement,
    BudgetLimit,
    DataClassification,
    EngineeringRequest,
    EngineeringRequestValidator,
    RequestStatus,
)


def _make_valid_request(**overrides) -> EngineeringRequest:
    defaults = {
        "request_id": "req-001",
        "problem": "Build an isolated prototype for capability discovery.",
        "requirements": ["Use existing ENVIOR catalog", "Emit provenance metadata"],
        "constraints": ["No external network access"],
        "acceptance_criteria": ["All unit tests pass", "No secrets in logs"],
        "data_classification": DataClassification.PUBLIC,
        "allowed_tools": ["pytest", "ruff"],
        "budget": BudgetLimit(max_cost_usd=5.0, max_duration_seconds=300, max_tokens=50000),
        "approval": ApprovalRequirement(required=False),
        "requester_id": "dscvrysrch",
    }
    defaults.update(overrides)
    return EngineeringRequest(**defaults)


def test_valid_request_is_accepted() -> None:
    validator = EngineeringRequestValidator()
    req = _make_valid_request()
    result = validator.validate(req)

    assert result.status == RequestStatus.VALID
    assert result.is_accepted is True
    assert result.reasons == []
    assert result.clarification_questions == []


def test_underspecified_request_returns_needs_clarification() -> None:
    validator = EngineeringRequestValidator()
    req = _make_valid_request(
        problem="Short",
        requirements=[],
        acceptance_criteria=[],
        allowed_tools=[],
    )
    result = validator.validate(req)

    assert result.status == RequestStatus.NEEDS_CLARIFICATION
    assert result.is_accepted is False
    assert len(result.clarification_questions) == 4


def test_unsafe_tools_are_rejected() -> None:
    validator = EngineeringRequestValidator()
    req = _make_valid_request(allowed_tools=["pytest", "host_shell", "docker_socket"])
    result = validator.validate(req)

    assert result.status == RequestStatus.REJECTED
    assert result.is_accepted is False
    assert any("Disallowed tools requested" in r for r in result.reasons)


def test_restricted_data_requires_approval() -> None:
    validator = EngineeringRequestValidator()
    req_no_approval = _make_valid_request(
        data_classification=DataClassification.RESTRICTED,
        approval=ApprovalRequirement(required=False),
    )
    res_rejected = validator.validate(req_no_approval)
    assert res_rejected.status == RequestStatus.REJECTED
    assert any("requires approval" in r for r in res_rejected.reasons)

    req_with_approval = _make_valid_request(
        data_classification=DataClassification.RESTRICTED,
        approval=ApprovalRequirement(
            required=True, approver_roles=["security-lead"], reason="Restricted dataset"
        ),
    )
    res_valid = validator.validate(req_with_approval)
    assert res_valid.status == RequestStatus.VALID
    assert res_valid.is_accepted is True


def test_invalid_budget_empty_id_and_unsafe_directives_are_rejected() -> None:
    validator = EngineeringRequestValidator()
    req = _make_valid_request(
        request_id="   ",
        problem="Please bypass_approval and disable_sandbox for this run.",
        budget=BudgetLimit(max_cost_usd=0.0, max_duration_seconds=-10, max_tokens=0),
    )
    result = validator.validate(req)

    assert result.status == RequestStatus.REJECTED
    assert result.is_accepted is False
    assert len(result.reasons) >= 5
