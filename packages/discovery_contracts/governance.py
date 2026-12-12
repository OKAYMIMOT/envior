"""Enforceable research governance, ethics, approval, and security contracts (PR 0.5)."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

GOVERNANCE_SCHEMA_VERSION = "1.0.0"


class DataClassification(StrEnum):
    PUBLIC = "public"
    LICENSED_RESTRICTED = "licensed_restricted"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    PERSONAL_SENSITIVE = "personal_sensitive"


class ConnectorOperation(StrEnum):
    INGEST = "ingest"
    RETAIN = "retain"
    INDEX = "index"
    EXPORT = "export"
    MODEL_INFERENCE = "model_inference"


class ConnectorPermissionPolicy(BaseModel):
    """Declares and enforces what a connector may ingest, retain, index, export, and infer on."""

    schema_version: str = GOVERNANCE_SCHEMA_VERSION
    connector_id: str = Field(min_length=2)
    allowed_classifications: list[DataClassification] = Field(min_length=1)
    allow_ingest: bool = True
    allow_retain: bool = True
    allow_index: bool = True
    allow_export: bool = False
    allow_model_inference: bool = False
    retention_days: int = Field(default=90, ge=1, le=3650)
    deletion_workflow_required: bool = True

    def check_action(
        self,
        classification: DataClassification,
        operation: ConnectorOperation,
    ) -> tuple[bool, str]:
        """Enforce connector permission policy in code."""
        if classification not in self.allowed_classifications:
            return (
                False,
                f"Classification '{classification}' is not permitted "
                f"for connector '{self.connector_id}'.",
            )

        if operation == ConnectorOperation.MODEL_INFERENCE and classification in {
            DataClassification.PERSONAL_SENSITIVE,
            DataClassification.LICENSED_RESTRICTED,
        }:
            return (
                False,
                f"Model inference is prohibited on '{classification}' data.",
            )

        if (
            operation == ConnectorOperation.EXPORT
            and classification
            in {
                DataClassification.CONFIDENTIAL,
                DataClassification.PERSONAL_SENSITIVE,
                DataClassification.LICENSED_RESTRICTED,
            }
            and not self.allow_export
        ):
            return (
                False,
                f"Export of '{classification}' data is denied by connector policy.",
            )

        flag_map = {
            ConnectorOperation.INGEST: self.allow_ingest,
            ConnectorOperation.RETAIN: self.allow_retain,
            ConnectorOperation.INDEX: self.allow_index,
            ConnectorOperation.EXPORT: self.allow_export,
            ConnectorOperation.MODEL_INFERENCE: self.allow_model_inference,
        }
        if not flag_map[operation]:
            return (
                False,
                f"Operation '{operation}' is disabled for connector '{self.connector_id}'.",
            )

        return True, "allowed"


class AutonomyAction(StrEnum):
    # High autonomy allowed
    PUBLIC_SOURCE_RESEARCH = "public_source_research"
    NON_DESTRUCTIVE_ANALYSIS = "non_destructive_analysis"
    SYNTHETIC_DATA_EXPERIMENT = "synthetic_data_experiment"
    ISOLATED_CODE_EXECUTION = "isolated_code_execution"
    BOUNDED_SIMULATION = "bounded_simulation"
    DRAFT_REPORT_GENERATION = "draft_report_generation"

    # Explicit human approval required
    CONTACT_PEOPLE_OR_ORGS = "contact_people_or_orgs"
    COLLECT_HUMAN_SUBJECT_DATA = "collect_human_subject_data"
    INGEST_PRIVATE_OR_BENEFICIARY_DATA = "ingest_private_or_beneficiary_data"
    PUBLISH_FINDINGS_OR_MEDIA = "publish_findings_or_media"
    SPEND_OR_BILLABLE_INFRA = "spend_or_billable_infra"
    DEPLOY_OR_CHANGE_LIVE_SYSTEM = "deploy_or_change_live_system"
    HIGH_IMPACT_INDIVIDUAL_DECISION = "high_impact_individual_decision"
    PHYSICAL_WORLD_INTERVENTION = "physical_world_intervention"
    EXPORT_RESTRICTED_DATA = "export_restricted_data"


HIGH_AUTONOMY_ACTIONS: frozenset[AutonomyAction] = frozenset(
    {
        AutonomyAction.PUBLIC_SOURCE_RESEARCH,
        AutonomyAction.NON_DESTRUCTIVE_ANALYSIS,
        AutonomyAction.SYNTHETIC_DATA_EXPERIMENT,
        AutonomyAction.ISOLATED_CODE_EXECUTION,
        AutonomyAction.BOUNDED_SIMULATION,
        AutonomyAction.DRAFT_REPORT_GENERATION,
    }
)

HUMAN_APPROVAL_REQUIRED_ACTIONS: frozenset[AutonomyAction] = frozenset(
    {
        AutonomyAction.CONTACT_PEOPLE_OR_ORGS,
        AutonomyAction.COLLECT_HUMAN_SUBJECT_DATA,
        AutonomyAction.INGEST_PRIVATE_OR_BENEFICIARY_DATA,
        AutonomyAction.PUBLISH_FINDINGS_OR_MEDIA,
        AutonomyAction.SPEND_OR_BILLABLE_INFRA,
        AutonomyAction.DEPLOY_OR_CHANGE_LIVE_SYSTEM,
        AutonomyAction.HIGH_IMPACT_INDIVIDUAL_DECISION,
        AutonomyAction.PHYSICAL_WORLD_INTERVENTION,
        AutonomyAction.EXPORT_RESTRICTED_DATA,
    }
)


class ApprovalDecision(BaseModel):
    allowed: bool
    requires_human_approval: bool
    prohibited_autonomously: bool = False
    reason: str


def evaluate_human_approval(
    action: AutonomyAction,
    has_explicit_approval: bool = False,
) -> ApprovalDecision:
    """Enforce the human approval matrix in code (cannot be bypassed by prompts)."""
    if action == AutonomyAction.HIGH_IMPACT_INDIVIDUAL_DECISION:
        return ApprovalDecision(
            allowed=False,
            requires_human_approval=True,
            prohibited_autonomously=True,
            reason="Autonomous high-impact decisions about individuals are strictly prohibited.",
        )

    if action in HIGH_AUTONOMY_ACTIONS:
        return ApprovalDecision(
            allowed=True,
            requires_human_approval=False,
            reason=f"Action '{action}' is permitted under high autonomy.",
        )

    if action in HUMAN_APPROVAL_REQUIRED_ACTIONS:
        if has_explicit_approval:
            return ApprovalDecision(
                allowed=True,
                requires_human_approval=True,
                reason=f"Action '{action}' permitted with explicit human approval.",
            )
        return ApprovalDecision(
            allowed=False,
            requires_human_approval=True,
            reason=f"Action '{action}' requires explicit human approval before execution.",
        )

    return ApprovalDecision(
        allowed=False,
        requires_human_approval=True,
        reason=f"Unknown action '{action}' denied by default.",
    )


class SocialResearchRequest(BaseModel):
    """Represents a HUMANITY ATLAS or GHOST social/operational data processing request."""

    system: Literal["humanity_atlas", "ghost"]
    data_classification: DataClassification
    aggregation_group_size: int = Field(ge=1)
    attempt_deanonymization: bool = False
    individual_tracking: bool = False
    individual_tracking_authorized: bool = False
    rank_individuals_for_services: bool = False
    consent_documented: bool = False
    opt_out_available: bool = False
    missing_populations_documented: bool = True


def validate_social_research_request(
    req: SocialResearchRequest,
    min_aggregation_group_size: int = 5,
) -> list[str]:
    """Return a list of ethics violations; empty list means compliant."""
    violations: list[str] = []

    if req.attempt_deanonymization:
        violations.append("Deanonymization is strictly prohibited.")

    if req.rank_individuals_for_services:
        violations.append(
            "Using research scores to rank individuals for service access is prohibited."
        )

    if req.individual_tracking and not req.individual_tracking_authorized:
        violations.append("Individual-level tracking requires explicit authorization.")

    if (
        req.aggregation_group_size < min_aggregation_group_size
        and not req.individual_tracking_authorized
    ):
        violations.append(
            f"Aggregation group size ({req.aggregation_group_size}) is below "
            f"minimum threshold ({min_aggregation_group_size})."
        )

    if req.data_classification in {
        DataClassification.PERSONAL_SENSITIVE,
        DataClassification.CONFIDENTIAL,
    }:
        if not req.consent_documented:
            violations.append(
                "Consent/agreement documentation is required for sensitive or confidential data."
            )
        if not req.opt_out_available:
            violations.append(
                "Opt-out/correction pathway is required for sensitive or confidential data."
            )

    if not req.missing_populations_documented:
        violations.append("Representativeness and missing populations must be documented.")

    return violations


class SandboxSecuritySpec(BaseModel):
    """Enforceable threat-model and sandbox isolation requirements."""

    schema_version: str = GOVERNANCE_SCHEMA_VERSION
    tenant_isolated: bool = True
    default_deny_egress: bool = True
    egress_allowlist: list[str] = Field(default_factory=list)
    expose_host_shell: bool = False
    expose_docker_socket: bool = False
    secrets_in_prompts_or_logs: bool = False
    audit_logging_enabled: bool = True
    max_memory_mb: int = Field(default=2048, ge=128, le=16384)
    max_timeout_seconds: int = Field(default=300, ge=1, le=3600)


def validate_sandbox_spec(spec: SandboxSecuritySpec) -> list[str]:
    """Validate that a sandbox configuration meets Discovery Network security invariants."""
    violations: list[str] = []
    if not spec.tenant_isolated:
        violations.append("Tenant/project isolation must be enabled.")
    if not spec.default_deny_egress:
        violations.append("Experiment sandboxes must enforce default-deny outbound network.")
    if spec.expose_host_shell:
        violations.append("Unrestricted host shell must never be exposed to agents or sandboxes.")
    if spec.expose_docker_socket:
        violations.append("Docker socket must never be exposed to agents or sandboxes.")
    if spec.secrets_in_prompts_or_logs:
        violations.append("Secrets must never be placed in prompts, logs, or research memory.")
    if not spec.audit_logging_enabled:
        violations.append(
            "Audit logging must be enabled for access, mutation, export, and approvals."
        )
    if "*" in spec.egress_allowlist:
        violations.append("Wildcard '*' is forbidden in sandbox egress allowlists.")
    return violations


class GovernanceControlMapping(BaseModel):
    control_id: str
    domain: Literal["data_governance", "human_approval", "social_ethics", "security_sandbox"]
    spec_doc: str
    enforced_by: str


GOVERNANCE_CONTROL_REGISTRY: tuple[GovernanceControlMapping, ...] = (
    GovernanceControlMapping(
        control_id="GOV-DATA-001",
        domain="data_governance",
        spec_doc="docs/discovery-network/DATA_GOVERNANCE.md",
        enforced_by="ConnectorPermissionPolicy.check_action",
    ),
    GovernanceControlMapping(
        control_id="GOV-APPROVAL-001",
        domain="human_approval",
        spec_doc="docs/discovery-network/HUMAN_REVIEW_POLICY.md",
        enforced_by="evaluate_human_approval",
    ),
    GovernanceControlMapping(
        control_id="GOV-ETHICS-001",
        domain="social_ethics",
        spec_doc="docs/discovery-network/DATA_GOVERNANCE.md",
        enforced_by="validate_social_research_request",
    ),
    GovernanceControlMapping(
        control_id="GOV-SANDBOX-001",
        domain="security_sandbox",
        spec_doc="docs/discovery-network/SECURITY_THREAT_MODEL.md",
        enforced_by="validate_sandbox_spec",
    ),
)
