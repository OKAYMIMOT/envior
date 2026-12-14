"""Unit tests for PR 12.1 — Requirements analysis."""

from __future__ import annotations

from packages.discovery_contracts.models import (
    EngineeringRequest as DiscoveryEngineeringRequest,
)
from packages.discovery_contracts.models import (
    EngineeringRequestStatus,
)
from packages.envior_integration.request_contract import (
    BudgetLimit,
    DataClassification,
)
from packages.envior_integration.request_contract import (
    EngineeringRequest as IntegrationEngineeringRequest,
)
from packages.envior_integration.requirements_analysis import (
    ConstraintKind,
    RequirementPriority,
    RequirementsAnalyzer,
)


def _make_integration_request(**overrides) -> IntegrationEngineeringRequest:
    defaults = dict(
        request_id="req-12-1",
        problem="Build a deterministic requirements parser for engineering requests.",
        requirements=["Parse request into structured requirements within 500 ms"],
        constraints=["Must not exceed $5.00 USD per run"],
        acceptance_criteria=["100% of unit tests pass"],
        data_classification=DataClassification.INTERNAL,
        allowed_tools=["pytest"],
        budget=BudgetLimit(max_cost_usd=5.0, max_duration_seconds=120),
        requester_id="user-1",
    )
    defaults.update(overrides)
    return IntegrationEngineeringRequest(**defaults)


def test_analyze_approved_integration_request_succeeds() -> None:
    analyzer = RequirementsAnalyzer()
    result = analyzer.analyze(_make_integration_request())

    assert result.approved is True
    assert result.is_ready_for_implementation is True
    assert len(result.requirements) == 1
    assert result.requirements[0].req_id == "REQ-1"
    assert result.requirements[0].measurable is True
    assert result.requirements[0].priority == RequirementPriority.MUST
    # Explicit constraint + implicit BudgetLimit constraint
    assert len(result.constraints) == 2
    assert result.constraints[0].kind == ConstraintKind.BUDGET
    assert result.ambiguities == []
    assert result.conflicts == []


def test_analyze_rejects_unapproved_integration_request() -> None:
    analyzer = RequirementsAnalyzer()
    req = _make_integration_request(allowed_tools=["host_shell"])
    result = analyzer.analyze(req)

    assert result.approved is False
    assert result.is_ready_for_implementation is False
    assert result.rejection_reasons


def test_analyze_surfaces_ambiguities_before_implementation() -> None:
    analyzer = RequirementsAnalyzer()
    req = _make_integration_request(
        requirements=["System should be fast and scalable"],
        acceptance_criteria=["Response is user-friendly and robust"],
    )
    result = analyzer.analyze(req)

    assert result.approved is True
    assert result.has_blocking_issues is True
    assert result.is_ready_for_implementation is False
    assert len(result.ambiguities) == 2
    assert result.ambiguities[0].location == "REQ-1"
    assert result.ambiguities[1].location == "AC-1"


def test_analyze_surfaces_conflicts_before_implementation() -> None:
    analyzer = RequirementsAnalyzer()
    req = _make_integration_request(
        requirements=["Call external API for enrichment", "Store PII records"],
        constraints=["Must run in offline mode only"],
        data_classification=DataClassification.PUBLIC,
    )
    result = analyzer.analyze(req)

    assert result.approved is True
    assert result.has_blocking_issues is True
    assert result.is_ready_for_implementation is False
    assert len(result.conflicts) == 2


def test_analyze_discovery_request_submitted_vs_draft() -> None:
    analyzer = RequirementsAnalyzer()

    draft_req = DiscoveryEngineeringRequest(
        opportunity_id="opp-1",
        title="Requirements parser",
        specification="Extract structured requirements within 200 ms",
        acceptance_criteria=["All 5 test cases pass"],
        status=EngineeringRequestStatus.DRAFT,
    )
    draft_result = analyzer.analyze(draft_req)
    assert draft_result.approved is False
    assert draft_result.is_ready_for_implementation is False

    submitted_req = DiscoveryEngineeringRequest(
        opportunity_id="opp-1",
        title="Requirements parser",
        specification="Extract structured requirements within 200 ms; Must not exceed 100 MB memory",
        acceptance_criteria=["All 5 test cases pass"],
        status=EngineeringRequestStatus.SUBMITTED,
    )
    submitted_result = analyzer.analyze(submitted_req)
    assert submitted_result.approved is True
    assert submitted_result.is_ready_for_implementation is True
    assert len(submitted_result.requirements) == 1
    assert len(submitted_result.constraints) == 1
