"""Unit tests for Discovery Network PR 0.5 governance, ethics, approval, and security controls."""

from __future__ import annotations

from pathlib import Path

from packages.discovery_contracts import (
    GOVERNANCE_CONTROL_REGISTRY,
    HIGH_AUTONOMY_ACTIONS,
    HUMAN_APPROVAL_REQUIRED_ACTIONS,
    AutonomyAction,
    ConnectorOperation,
    ConnectorPermissionPolicy,
    DataClassification,
    SandboxSecuritySpec,
    SocialResearchRequest,
    evaluate_human_approval,
    validate_sandbox_spec,
    validate_social_research_request,
)


def test_connector_permission_policy_enforces_classification_and_inference() -> None:
    policy = ConnectorPermissionPolicy(
        connector_id="public-literature-v1",
        allowed_classifications=[
            DataClassification.PUBLIC,
            DataClassification.PERSONAL_SENSITIVE,
        ],
        allow_ingest=True,
        allow_retain=True,
        allow_index=True,
        allow_export=False,
        allow_model_inference=True,
        retention_days=30,
    )

    allowed, reason = policy.check_action(
        DataClassification.PUBLIC, ConnectorOperation.MODEL_INFERENCE
    )
    assert allowed is True
    assert reason == "allowed"

    # Model inference on personal_sensitive is always prohibited
    allowed, reason = policy.check_action(
        DataClassification.PERSONAL_SENSITIVE, ConnectorOperation.MODEL_INFERENCE
    )
    assert allowed is False
    assert "prohibited" in reason

    # Unlisted classification is denied
    allowed, reason = policy.check_action(
        DataClassification.CONFIDENTIAL, ConnectorOperation.INGEST
    )
    assert allowed is False
    assert "not permitted" in reason

    # Export disabled by policy
    allowed, reason = policy.check_action(
        DataClassification.PUBLIC, ConnectorOperation.EXPORT
    )
    assert allowed is False


def test_human_approval_matrix_enforces_autonomy_and_hard_prohibition() -> None:
    for action in HIGH_AUTONOMY_ACTIONS:
        decision = evaluate_human_approval(action, has_explicit_approval=False)
        assert decision.allowed is True
        assert decision.requires_human_approval is False

    for action in HUMAN_APPROVAL_REQUIRED_ACTIONS:
        if action == AutonomyAction.HIGH_IMPACT_INDIVIDUAL_DECISION:
            # Always blocked autonomously even if flag passed
            decision = evaluate_human_approval(action, has_explicit_approval=True)
            assert decision.allowed is False
            assert decision.prohibited_autonomously is True
        else:
            denied = evaluate_human_approval(action, has_explicit_approval=False)
            assert denied.allowed is False
            assert denied.requires_human_approval is True

            approved = evaluate_human_approval(action, has_explicit_approval=True)
            assert approved.allowed is True
            assert approved.requires_human_approval is True


def test_social_research_ethics_validation() -> None:
    compliant = SocialResearchRequest(
        system="humanity_atlas",
        data_classification=DataClassification.PUBLIC,
        aggregation_group_size=25,
        missing_populations_documented=True,
    )
    assert validate_social_research_request(compliant) == []

    non_compliant = SocialResearchRequest(
        system="ghost",
        data_classification=DataClassification.PERSONAL_SENSITIVE,
        aggregation_group_size=2,
        attempt_deanonymization=True,
        individual_tracking=True,
        individual_tracking_authorized=False,
        rank_individuals_for_services=True,
        consent_documented=False,
        opt_out_available=False,
        missing_populations_documented=False,
    )
    violations = validate_social_research_request(non_compliant)
    assert len(violations) == 7


def test_sandbox_security_spec_validation() -> None:
    safe_spec = SandboxSecuritySpec(
        egress_allowlist=["api.enviorlab.app"],
    )
    assert validate_sandbox_spec(safe_spec) == []

    unsafe_spec = SandboxSecuritySpec(
        tenant_isolated=False,
        default_deny_egress=False,
        egress_allowlist=["*"],
        expose_host_shell=True,
        expose_docker_socket=True,
        secrets_in_prompts_or_logs=True,
        audit_logging_enabled=False,
    )
    violations = validate_sandbox_spec(unsafe_spec)
    assert len(violations) == 7


def test_governance_control_registry_maps_to_existing_spec_docs() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    assert len(GOVERNANCE_CONTROL_REGISTRY) >= 4
    for mapping in GOVERNANCE_CONTROL_REGISTRY:
        assert (repo_root / mapping.spec_doc).is_file(), f"Missing {mapping.spec_doc}"
        assert mapping.enforced_by
