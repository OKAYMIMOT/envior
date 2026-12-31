"""Unit tests for P1-01: Canonical project contract schema."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from packages.common_models import (
    CONTRACT_SCHEMA_VERSION,
    AcceptanceCriterion,
    AcceptanceStatus,
    ApprovalStatus,
    Assumption,
    AutonomyBoundary,
    AutonomyLevel,
    ContractValidationError,
    Contradiction,
    ContradictionSeverity,
    ContradictionStatus,
    DataEntity,
    DataSensitivity,
    DeferredItem,
    ExternalIntegration,
    OperationalConstraints,
    ProblemStatement,
    ProjectContract,
    Requirement,
    RequirementKind,
    RequirementPriority,
    RequirementStatus,
    SecurityAndCompliance,
    UnknownContractVersionError,
    UnknownItem,
    UserApproval,
    UserJourney,
    UserRole,
    detect_contradictions,
    export_contract_json_schema,
    is_supported_contract_version,
    migrate_project_record,
    validate_project_contract,
)


def _sample_contract() -> ProjectContract:
    return ProjectContract(
        slug="atlasdesk",
        name="AtlasDesk",
        owner_team="foundry-core",
        problem=ProblemStatement(
            summary="Automate customer support triage with auditable SLA routing.",
            desired_outcome="Reduce median first-response time by 40% with full audit trail.",
            target_domain="customer-operations",
            success_metrics=["median_frt_minutes <= 5", "audit_coverage == 100%"],
        ),
        users=[
            UserRole(
                id="role-agent", name="Support Agent", permissions=["tickets:read", "tickets:reply"]
            ),
            UserRole(id="role-admin", name="Ops Admin", permissions=["sla:manage"]),
        ],
        user_journeys=[
            UserJourney(
                id="journey-triage",
                role_id="role-agent",
                title="Triage incoming ticket",
                steps=["Open queue", "Inspect AI summary", "Approve or edit response"],
                expected_outcome="Ticket routed and answered within SLA.",
            )
        ],
        requirements=[
            Requirement(
                id="REQ-001",
                kind=RequirementKind.FUNCTIONAL,
                title="Ticket ingestion webhook",
                description="Accept inbound ticket payloads with HMAC verification.",
                priority=RequirementPriority.MUST,
                status=RequirementStatus.APPROVED,
            ),
            Requirement(
                id="REQ-002",
                kind=RequirementKind.NON_FUNCTIONAL,
                title="P95 triage latency under 500ms",
                priority=RequirementPriority.SHOULD,
                status=RequirementStatus.DRAFT,
            ),
        ],
        data_entities=[
            DataEntity(
                id="ent-ticket",
                name="SupportTicket",
                sensitivity=DataSensitivity.PII,
                owner="support-ops",
                retention_days=365,
                retention_policy="Purge PII after 365 days",
            )
        ],
        integrations=[
            ExternalIntegration(
                id="int-resend",
                name="Resend Email",
                provider="resend",
                kind="email",
                required=True,
                auth_method="api_key",
            )
        ],
        constraints=OperationalConstraints(
            preferred_stack=["python", "fastapi", "postgresql"],
            forbidden_stack=["php"],
            hosting_target="aws-ecs",
            budget_usd_monthly=250.0,
            latency_slo_ms=500,
            availability_slo_pct=99.9,
        ),
        security_compliance=SecurityAndCompliance(
            security_requirements=["HMAC webhook verification", "RBAC enforcement"],
            privacy_requirements=["Encrypt PII at rest", "Support GDPR deletion"],
            accessibility_standard="WCAG-2.1-AA",
            compliance_frameworks=["SOC2"],
        ),
        acceptance_criteria=[
            AcceptanceCriterion(
                id="AC-001",
                requirement_ids=["REQ-001"],
                description="Webhook rejects invalid HMAC signatures with 401.",
                required_evidence_types=["automated_test", "security_scan"],
                verification_method="pytest",
                status=AcceptanceStatus.NOT_RUN,
            )
        ],
        assumptions=[Assumption(id="ASM-001", statement="Inbound volume < 50k tickets/month.")],
        unknowns=[
            UnknownItem(
                id="UNK-001", question="Should EU data residency be enforced?", blocking=False
            )
        ],
        deferred_scope=[
            DeferredItem(id="DEF-001", title="Voice call transcription", target_phase="Phase 2")
        ],
        approvals=[
            UserApproval(
                id="APR-001",
                scope="contract_v1",
                approver="miles",
                status=ApprovalStatus.APPROVED,
                approved_at=datetime.now(UTC),
            )
        ],
        autonomy_boundary=AutonomyBoundary(
            level=AutonomyLevel.BOUNDED_AUTONOMOUS,
            require_approval_for=["production_deploy", "billable_resource"],
            max_budget_usd_per_run=25.0,
            allowed_actions=["run_tests", "open_pr"],
            forbidden_actions=["drop_database"],
        ),
    )


def test_contract_schema_versioning_and_json_schema_export() -> None:
    contract = _sample_contract()
    assert contract.schema_version == CONTRACT_SCHEMA_VERSION
    assert is_supported_contract_version(CONTRACT_SCHEMA_VERSION) is True
    assert is_supported_contract_version("9.9.9") is False

    schema = export_contract_json_schema()
    assert schema["title"] == "ProjectContract"
    assert "requirements" in schema["properties"]
    assert "autonomy_boundary" in schema["properties"]

    with pytest.raises(ValidationError, match="Unsupported contract schema_version"):
        ProjectContract.model_validate({**contract.model_dump(), "schema_version": "0.0.1"})


def test_migrate_legacy_project_record_preserves_all_information() -> None:
    created = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    legacy = {
        "id": "proj-legacy-123",
        "slug": "legacy-crm",
        "name": "Legacy CRM",
        "owner_team": "revops",
        "description": "Manage customer accounts and renewal alerts.",
        "created_at": created,
        "custom_billing_code": "CC-991",
        "legacy_tags": ["crm", "internal"],
    }
    migrated = migrate_project_record(legacy)
    assert migrated.schema_version == CONTRACT_SCHEMA_VERSION
    assert migrated.project_id == "proj-legacy-123"
    assert migrated.slug == "legacy-crm"
    assert migrated.name == "Legacy CRM"
    assert migrated.owner_team == "revops"
    assert migrated.problem.summary == "Manage customer accounts and renewal alerts."
    assert migrated.created_at == created
    assert migrated.legacy_metadata == {
        "custom_billing_code": "CC-991",
        "legacy_tags": ["crm", "internal"],
    }

    # Round-trip an already-versioned record.
    round_tripped = migrate_project_record(migrated.model_dump())
    assert round_tripped.project_id == migrated.project_id
    assert round_tripped.legacy_metadata == migrated.legacy_metadata

    with pytest.raises(UnknownContractVersionError):
        migrate_project_record(legacy, target_version="2.0.0")


def test_requirement_stable_ids_and_traceability_links() -> None:
    contract = _sample_contract()
    req = contract.link_requirement_trace(
        "REQ-001",
        design_decision_id="ADR-014",
        code_change_ref="PR#42:apps/control-plane/app/webhooks.py",
        test_ref="tests/unit/test_webhooks.py::test_hmac_rejection",
        evidence_id="ev-9001",
    )
    # Linking the same items again is idempotent (no duplicates).
    contract.link_requirement_trace("REQ-001", design_decision_id="ADR-014", evidence_id="ev-9001")

    assert req.links.design_decision_ids == ["ADR-014"]
    assert req.links.code_change_refs == ["PR#42:apps/control-plane/app/webhooks.py"]
    assert req.links.test_refs == ["tests/unit/test_webhooks.py::test_hmac_rejection"]
    assert req.links.evidence_ids == ["ev-9001"]

    with pytest.raises(KeyError):
        contract.link_requirement_trace("REQ-MISSING", evidence_id="ev-1")


def test_structural_invalidity_is_rejected() -> None:
    contract = _sample_contract()
    payload = contract.model_dump()

    # Duplicate requirement IDs rejected.
    dup_payload = {
        **payload,
        "requirements": [
            {"id": "REQ-1", "title": "First"},
            {"id": "REQ-1", "title": "Duplicate"},
        ],
        "acceptance_criteria": [],
    }
    with pytest.raises(ValidationError, match="Duplicate requirement IDs"):
        ProjectContract.model_validate(dup_payload)

    # Acceptance criterion referencing unknown requirement rejected.
    bad_ac_payload = {
        **payload,
        "acceptance_criteria": [
            {"id": "AC-BAD", "requirement_ids": ["REQ-DOES-NOT-EXIST"], "description": "Orphan AC"}
        ],
    }
    with pytest.raises(ValidationError, match="unknown requirement IDs"):
        ProjectContract.model_validate(bad_ac_payload)

    # User journey referencing unknown role rejected.
    bad_journey_payload = {
        **payload,
        "user_journeys": [{"id": "J-BAD", "role_id": "role-ghost", "title": "Ghost journey"}],
    }
    with pytest.raises(ValidationError, match="unknown role_id"):
        ProjectContract.model_validate(bad_journey_payload)


def test_contradictions_are_flagged_and_rejected_in_strict_mode() -> None:
    clean = _sample_contract()
    clean_report = validate_project_contract(clean, strict=True)
    assert clean_report.valid is True
    assert clean_report.errors == []

    # Introduce blocking contradictions: stack overlap, autonomy overlap, unverified claim.
    conflicting = _sample_contract()
    conflicting.constraints.forbidden_stack.append("FastAPI")
    conflicting.autonomy_boundary.forbidden_actions.append("run_tests")
    conflicting.requirements[0].status = RequirementStatus.VERIFIED  # No linked evidence yet
    conflicting.security_compliance.privacy_requirements = []  # PII entity without privacy controls

    found = detect_contradictions(conflicting)
    codes = {c.code for c in found}
    assert "STACK_CONFLICT" in codes
    assert "AUTONOMY_ACTION_CONFLICT" in codes
    assert "UNVERIFIED_CLAIM" in codes
    assert "SENSITIVE_DATA_WITHOUT_PRIVACY_CONTROLS" in codes

    report = validate_project_contract(conflicting, strict=False)
    assert report.valid is False
    assert len(report.errors) == 3
    assert len(report.warnings) == 1

    with pytest.raises(ContractValidationError):
        validate_project_contract(conflicting, strict=True)

    # Open blocking contradiction already recorded on the contract also fails strict mode.
    recorded = _sample_contract()
    recorded.contradictions.append(
        Contradiction(
            code="BUDGET_VS_HA",
            description="Multi-region active-active requested with $0 budget.",
            severity=ContradictionSeverity.BLOCKING,
            status=ContradictionStatus.OPEN,
        )
    )
    with pytest.raises(ContractValidationError, match="BUDGET_VS_HA"):
        validate_project_contract(recorded, strict=True)
