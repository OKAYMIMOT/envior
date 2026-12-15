"""Unit tests for P1-04: Acceptance-criteria and evidence compiler."""

from __future__ import annotations

import pytest

from packages.common_models.evidence_compiler import (
    EvidenceCompilationError,
    EvidenceType,
    EvidenceWaiver,
    QualityGate,
    can_reach_implementation_ready,
    compile_requirement_to_criteria,
    compile_verification_plan,
    select_evidence_types,
    validate_assertion_non_trivial,
    validate_criterion_quality,
)
from packages.common_models.project_contract import (
    AcceptanceCriterion,
    ProblemStatement,
    ProjectContract,
    Requirement,
    RequirementKind,
    RequirementPriority,
    RequirementStatus,
)


def _sample_contract(
    requirements: list[Requirement],
    acceptance_criteria: list[AcceptanceCriterion] | None = None,
) -> ProjectContract:
    return ProjectContract(
        project_id="proj-p1-04",
        slug="evidence-compiler-test",
        name="Evidence Compiler Test Project",
        problem=ProblemStatement(
            summary="Compile requirements into verifiable evidence plans."
        ),
        requirements=requirements,
        acceptance_criteria=acceptance_criteria or [],
    )


@pytest.mark.parametrize(
    ("title", "description", "tags", "kind", "expected_type"),
    [
        (
            "Calculate invoice totals",
            "Compute subtotal and tax deterministically.",
            [],
            RequirementKind.FUNCTIONAL,
            EvidenceType.UNIT,
        ),
        (
            "Sync Stripe webhook events",
            "Persist webhook payload to PostgreSQL database via REST API.",
            ["api"],
            RequirementKind.FUNCTIONAL,
            EvidenceType.INTEGRATION,
        ),
        (
            "Render checkout dashboard modal",
            "User clicks submit button in frontend browser UI with WCAG support.",
            ["ui"],
            RequirementKind.FUNCTIONAL,
            EvidenceType.BROWSER,
        ),
        (
            "Enforce RBAC auth and PII encryption",
            "Reject unauthorized token requests and redact secrets.",
            ["security"],
            RequirementKind.NON_FUNCTIONAL,
            EvidenceType.SECURITY,
        ),
        (
            "Maintain p95 latency under 120ms",
            "Handle 500 RPS throughput under load benchmark SLO.",
            ["performance"],
            RequirementKind.NON_FUNCTIONAL,
            EvidenceType.PERFORMANCE,
        ),
        (
            "Run schema migration backfill",
            "Upgrade alembic tables with safe rollback downgrade.",
            ["migration"],
            RequirementKind.NON_FUNCTIONAL,
            EvidenceType.MIGRATION,
        ),
        (
            "Obtain legal review sign-off",
            "Require manual approval from governance board before launch.",
            ["governance"],
            RequirementKind.NON_FUNCTIONAL,
            EvidenceType.MANUAL_APPROVAL,
        ),
        (
            "Verify disaster recovery runbook",
            "Validate healthcheck monitoring alerts and backup restore.",
            ["ops"],
            RequirementKind.NON_FUNCTIONAL,
            EvidenceType.OPERATIONAL_PROOF,
        ),
    ],
)
def test_select_evidence_types_covers_all_eight_categories(
    title: str,
    description: str,
    tags: list[str],
    kind: RequirementKind,
    expected_type: EvidenceType,
) -> None:
    req = Requirement(
        id="req-ev-1",
        title=title,
        description=description,
        tags=tags,
        kind=kind,
    )
    selected = select_evidence_types(req)
    assert expected_type in selected


def test_validate_criterion_quality_rejects_circular_and_vague_statements() -> None:
    measurable, non_circular, issues = validate_criterion_quality(
        "Feature works as expected and returns success.",
        requirement_title="Feature",
    )
    assert not non_circular
    assert issues

    measurable_restate, non_circular_restate, _ = validate_criterion_quality(
        "User login flow",
        requirement_title="User login flow",
    )
    assert not non_circular_restate
    assert not measurable_restate

    measurable_ok, non_circular_ok, issues_ok = validate_criterion_quality(
        "When an unauthorized user calls /api/admin, verify HTTP 403 is returned and audit log records the attempt.",
        requirement_title="Admin access control",
    )
    assert measurable_ok
    assert non_circular_ok
    assert issues_ok == []


def test_validate_assertion_non_trivial_rejects_generic_success_checks() -> None:
    assert not validate_assertion_non_trivial("assert result is True")
    assert not validate_assertion_non_trivial("assert response.ok")
    assert not validate_assertion_non_trivial("Function returns success")
    assert not validate_assertion_non_trivial("Call does not raise")

    assert validate_assertion_non_trivial(
        "Assert HTTP 403 response body contains error_code='FORBIDDEN' and zero secrets."
    )


def test_compile_requirement_produces_observable_criteria_and_non_trivial_assertions() -> None:
    req = Requirement(
        id="req-auth-01",
        title="Enforce RBAC on project deletion",
        description="Only workspace owners may delete projects via API.",
        priority=RequirementPriority.MUST,
        tags=["security", "api"],
    )
    compiled = compile_requirement_to_criteria(req)

    assert compiled.requirement_id == "req-auth-01"
    assert compiled.is_measurable
    assert compiled.is_non_circular
    assert EvidenceType.SECURITY in compiled.evidence_types
    assert EvidenceType.INTEGRATION in compiled.evidence_types
    assert QualityGate.GATE_SECURITY_SCAN in compiled.quality_gates
    assert QualityGate.GATE_INTEGRATION_TESTS in compiled.quality_gates
    assert len(compiled.test_ids) == len(compiled.assertions)
    assert all(validate_assertion_non_trivial(a.observable_assertion) for a in compiled.assertions)
    assert all(a.requirement_id == "req-auth-01" for a in compiled.assertions)


def test_mandatory_requirement_cannot_reach_implementation_ready_without_evidence_or_waiver() -> None:
    req_must = Requirement(
        id="req-must-01",
        title="Persist audit events",
        priority=RequirementPriority.MUST,
    )
    contract = _sample_contract(requirements=[req_must], acceptance_criteria=[])

    ready, reasons = can_reach_implementation_ready(contract, auto_compile_missing=False)
    assert not ready
    assert any("req-must-01" in r for r in reasons)

    with pytest.raises(EvidenceCompilationError):
        compile_verification_plan(contract, strict=True, auto_compile_missing=False)

    # Explicit waiver unblocks implementation-ready status
    waiver = EvidenceWaiver(
        requirement_id="req-must-01",
        reason="Deferred to external compliance audit in phase 2.",
        approved_by="principal-engineer",
    )
    ready_with_waiver, reasons_with_waiver = can_reach_implementation_ready(
        contract, waivers=[waiver], auto_compile_missing=False
    )
    assert ready_with_waiver
    assert reasons_with_waiver == []


def test_detect_untested_requirements_flags_circular_criteria() -> None:
    req = Requirement(
        id="req-circ-01",
        title="Export billing CSV",
        priority=RequirementPriority.MUST,
    )
    bad_ac = AcceptanceCriterion(
        id="ac-bad-1",
        requirement_ids=["req-circ-01"],
        description="Export billing CSV works as expected.",
    )
    contract = _sample_contract(requirements=[req], acceptance_criteria=[bad_ac])

    plan = compile_verification_plan(contract, auto_compile_missing=False)
    assert not plan.implementation_ready
    assert len(plan.untested_requirements) == 1
    assert plan.untested_requirements[0].requirement_id == "req-circ-01"
    assert plan.untested_requirements[0].blocking is True


def test_verifier_payload_preserves_stable_requirement_ids_and_gate_bindings() -> None:
    req1 = Requirement(
        id="req-stable-001",
        title="Render project status dashboard",
        priority=RequirementPriority.MUST,
        tags=["ui"],
    )
    req2 = Requirement(
        id="req-stable-002",
        title="Deferred analytics export",
        priority=RequirementPriority.SHOULD,
        status=RequirementStatus.DEFERRED,
    )
    contract = _sample_contract(requirements=[req1, req2])

    plan = compile_verification_plan(contract, auto_compile_missing=True)
    assert plan.implementation_ready
    assert "req-stable-001" in plan.requirement_index
    assert "req-stable-002" not in plan.requirement_index

    payload = plan.to_verifier_payload()
    assert payload["contract_id"] == contract.contract_id
    assert payload["implementation_ready"] is True
    assert "req-stable-001" in payload["requirements"]
    req_entry = payload["requirements"]["req-stable-001"]
    assert req_entry["requirement_id"] == "req-stable-001"
    assert QualityGate.GATE_E2E_BROWSER.value in req_entry["quality_gates"]
    assert len(req_entry["test_ids"]) >= 1
    assert req_entry["waived"] is False
