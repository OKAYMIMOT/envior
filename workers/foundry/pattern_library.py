"""Blueprint and Product-Pattern Library engine (P3-08).

Stores reusable, versioned, parameterized complete product patterns—not only
isolated code fragments—tracks cross-project reuse, surfaces project-specific
assumptions, and enforces project-specific verification before production use.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any

from packages.common_models.pattern_library import (
    AdaptationPointSpec,
    ContractSpec,
    DomainEntitySpec,
    IntegrationPointSpec,
    LibraryReuseSummary,
    PatternCategory,
    PatternFieldSpec,
    PatternInstantiation,
    PatternReuseMetrics,
    PermissionModelSpec,
    PermissionRuleSpec,
    ProductPattern,
    ProjectAssumption,
    TestEvidenceSpec,
    UIPatternSpec,
    UserJourneySpec,
    UserJourneyStep,
    VerificationStatus,
    WorkflowStateMachineSpec,
    WorkflowTransitionSpec,
)
from workers.foundry.application_blueprint import (
    ApplicationBlueprint,
    build_application_blueprint,
)

L3_VERIFIED_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


def _semver_key(version: str) -> tuple[int, int, int]:
    major, minor, patch = version.split(".")
    return (int(major), int(minor), int(patch))


def _validate_param_value(spec: AdaptationPointSpec, value: Any) -> None:
    """Validate a parameter value against its AdaptationPointSpec."""
    if value is None:
        if spec.required:
            raise ValueError(f"Required adaptation parameter {spec.key!r} cannot be None.")
        return

    if spec.param_type == "str" and not isinstance(value, str):
        raise ValueError(f"Parameter {spec.key!r} expects str, got {type(value).__name__}.")
    if spec.param_type == "int" and (isinstance(value, bool) or not isinstance(value, int)):
        raise ValueError(f"Parameter {spec.key!r} expects int, got {type(value).__name__}.")
    if spec.param_type == "bool" and not isinstance(value, bool):
        raise ValueError(f"Parameter {spec.key!r} expects bool, got {type(value).__name__}.")
    if spec.param_type == "list" and not isinstance(value, list):
        raise ValueError(f"Parameter {spec.key!r} expects list, got {type(value).__name__}.")
    if spec.param_type == "enum" and spec.allowed_values and value not in spec.allowed_values:
        raise ValueError(
            f"Parameter {spec.key!r} must be one of {spec.allowed_values}, got {value!r}."
        )
    if spec.allowed_values and value not in spec.allowed_values:
        raise ValueError(
            f"Parameter {spec.key!r} must be one of {spec.allowed_values}, got {value!r}."
        )


def identify_project_assumptions(
    pattern: ProductPattern,
    parameters: dict[str, Any],
    project_context: dict[str, Any] | None = None,
) -> list[ProjectAssumption]:
    """Combine pattern assumptions with auto-detected project-specific assumptions."""
    context = project_context or {}
    assumptions: list[ProjectAssumption] = [
        assumption.model_copy(deep=True) for assumption in pattern.assumptions
    ]
    existing_ids = {a.assumption_id for a in assumptions}

    def _add(assumption: ProjectAssumption) -> None:
        if assumption.assumption_id not in existing_ids:
            assumptions.append(assumption)
            existing_ids.add(assumption.assumption_id)

    # Detect non-default adaptation overrides that alter security, billing, or isolation behavior.
    for spec in pattern.adaptation_points:
        if spec.key in parameters and parameters[spec.key] != spec.default_value:
            severity = (
                "high"
                if spec.impact_scope in {"security", "isolation", "billing", "compliance"}
                else "medium"
            )
            _add(
                ProjectAssumption(
                    assumption_id=f"asm-override-{spec.key}",
                    category=(
                        "security" if spec.impact_scope in {"security", "isolation"} else "domain"
                    ),
                    statement=(
                        f"Project overrode adaptation point '{spec.key}' from "
                        f"{spec.default_value!r} to {parameters[spec.key]!r}; verify "
                        f"downstream contracts and tests in target project."
                    ),
                    severity=severity,
                    must_verify_in_project=True,
                    detected_from=f"parameter_override:{spec.key}",
                )
            )

    # Detect compliance requirements from project context.
    compliance = context.get("compliance_frameworks") or []
    if compliance:
        frameworks = ", ".join(str(c) for c in compliance)
        _add(
            ProjectAssumption(
                assumption_id="asm-ctx-compliance",
                category="compliance",
                statement=(
                    f"Target project requires compliance with {frameworks}; pattern default "
                    f"audit logging, retention, and PII handling must be validated."
                ),
                severity="critical",
                must_verify_in_project=True,
                detected_from="project_context:compliance_frameworks",
            )
        )

    # Detect auth provider mismatch against pattern default auth strategy.
    auth_provider = context.get("auth_provider")
    if auth_provider and str(auth_provider) != pattern.permission_model.auth_strategy:
        _add(
            ProjectAssumption(
                assumption_id="asm-ctx-auth-provider",
                category="security",
                statement=(
                    f"Pattern assumes auth strategy '{pattern.permission_model.auth_strategy}', "
                    f"but project uses '{auth_provider}'; map claims and roles explicitly."
                ),
                severity="high",
                must_verify_in_project=True,
                detected_from="project_context:auth_provider",
            )
        )

    # Detect scale assumptions when expected volume is high.
    expected_tenants = context.get("expected_tenants")
    if isinstance(expected_tenants, int) and expected_tenants > 1000:
        _add(
            ProjectAssumption(
                assumption_id="asm-ctx-scale-tenants",
                category="scale",
                statement=(
                    f"Project expects {expected_tenants} tenants; validate indexing, "
                    f"connection pooling, and rate-limiting assumptions under load."
                ),
                severity="high",
                must_verify_in_project=True,
                detected_from="project_context:expected_tenants",
            )
        )

    return assumptions


def evaluate_readiness_blockers(instantiation: PatternInstantiation) -> list[str]:
    """Compute remaining blockers preventing production readiness for an instantiation."""
    blockers: list[str] = []

    if not instantiation.project_verification_evidence:
        blockers.append(
            "No project-specific verification test evidence recorded; "
            "patterns are never production-ready without project-specific verification."
        )
    else:
        failed = [t.test_id for t in instantiation.project_verification_evidence if not t.passed]
        if failed:
            blockers.append(f"Project verification tests failed: {', '.join(failed)}.")
        unhashed = [
            t.test_id
            for t in instantiation.project_verification_evidence
            if t.passed and not t.evidence_hash.strip()
        ]
        if unhashed:
            blockers.append(
                f"Passing verification tests missing evidence_hash: {', '.join(unhashed)}."
            )

    verified_set = set(instantiation.verified_assumptions)
    unverified_required = [
        a.assumption_id
        for a in instantiation.resolved_assumptions
        if a.must_verify_in_project and a.assumption_id not in verified_set
    ]
    if unverified_required:
        blockers.append(
            f"Unverified project-specific assumptions: {', '.join(unverified_required)}."
        )

    return blockers


def _build_builtin_patterns() -> list[ProductPattern]:
    """Create the initial catalog of reusable complete product patterns."""
    return [
        ProductPattern(
            pattern_id="multi-tenant-onboarding",
            name="Multi-Tenant Onboarding",
            version="1.0.0",
            category=PatternCategory.MULTI_TENANT_ONBOARDING,
            summary=(
                "End-to-end workspace provisioning, invitation flows, billing setup, "
                "and feature-flag rollout for multi-tenant SaaS products."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="Tenant",
                    fields=[
                        PatternFieldSpec(name="id", field_type="uuid"),
                        PatternFieldSpec(name="slug", field_type="str"),
                        PatternFieldSpec(name="plan_tier", field_type="str"),
                        PatternFieldSpec(name="status", field_type="str"),
                    ],
                    relationships=["has_many:Membership", "has_one:BillingAccount"],
                    invariants=["slug must be globally unique", "active tenant requires owner"],
                ),
                DomainEntitySpec(
                    name="Membership",
                    fields=[
                        PatternFieldSpec(name="id", field_type="uuid"),
                        PatternFieldSpec(name="tenant_id", field_type="uuid"),
                        PatternFieldSpec(name="user_id", field_type="uuid"),
                        PatternFieldSpec(name="role", field_type="str"),
                    ],
                    relationships=["belongs_to:Tenant"],
                    invariants=["(tenant_id, user_id) must be unique"],
                ),
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Workspace Signup and Team Invite",
                    actor="tenant_owner",
                    goal="Create isolated tenant workspace, connect billing, and invite members",
                    preconditions=["User has verified email identity"],
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="tenant_owner",
                            action="Submit workspace name, slug, and plan selection",
                            expected_outcome="Tenant provisioned in pending_billing state",
                            ui_view="OnboardingWizardStep1",
                        ),
                        UserJourneyStep(
                            step_number=2,
                            actor="tenant_owner",
                            action="Complete billing subscription or start trial",
                            expected_outcome="Tenant transitions to active state",
                            ui_view="BillingSetupView",
                        ),
                        UserJourneyStep(
                            step_number=3,
                            actor="tenant_owner",
                            action="Send email invitations to teammates",
                            expected_outcome="Signed invite links dispatched via Resend",
                            ui_view="TeamInviteModal",
                        ),
                    ],
                    success_criteria=[
                        "Tenant data isolated by tenant_id",
                        "Owner and invited member can authenticate into workspace",
                    ],
                )
            ],
            contracts=[
                ContractSpec(
                    name="CreateTenant",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/tenants",
                    request_schema={"name": "str", "slug": "str", "plan_tier": "str"},
                    response_schema={"tenant_id": "uuid", "status": "str"},
                ),
                ContractSpec(
                    name="TenantActivatedEvent",
                    kind="event",
                    method_or_topic="tenant.activated",
                    path_or_channel="events.onboarding",
                    response_schema={"tenant_id": "uuid", "plan_tier": "str"},
                ),
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="Multi-Step Onboarding Wizard",
                    view_type="wizard",
                    components=[
                        "StepperHeader",
                        "SlugAvailabilityInput",
                        "PlanSelector",
                        "InviteList",
                    ],
                    accessibility_notes="Keyboard-navigable steps with ARIA live validation errors",
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["tenant_owner", "tenant_admin", "member"],
                rules=[
                    PermissionRuleSpec(
                        role="tenant_owner",
                        resource="tenant",
                        actions=["read", "update", "delete", "manage_billing", "invite"],
                        scope="tenant",
                    ),
                    PermissionRuleSpec(
                        role="member",
                        resource="tenant",
                        actions=["read"],
                        scope="tenant",
                    ),
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="TenantOnboardingLifecycle",
                initial_state="draft",
                terminal_states=["active", "suspended"],
                states=["draft", "pending_billing", "active", "suspended"],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="draft",
                        to_state="pending_billing",
                        trigger="provision_workspace",
                        allowed_roles=["tenant_owner"],
                    ),
                    WorkflowTransitionSpec(
                        from_state="pending_billing",
                        to_state="active",
                        trigger="confirm_subscription",
                        allowed_roles=["tenant_owner", "system"],
                        side_effects=["emit:tenant.activated", "enable_default_flags"],
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="Transactional Email Invites",
                    capability_id="resend-python-container-blueprint",
                    direction="outbound",
                    protocol="https",
                    secrets_required=["RESEND_API_KEY"],
                    fallback_strategy="Queue invitation for retry",
                ),
                IntegrationPointSpec(
                    name="Subscription Billing",
                    capability_id="stripe-python-api-subsystem",
                    direction="bidirectional",
                    protocol="https",
                    secrets_required=["STRIPE_API_KEY", "STRIPE_WEBHOOK_SECRET"],
                    fallback_strategy="Allow trial mode with manual reconciliation",
                ),
                IntegrationPointSpec(
                    name="Tenant Feature Flags",
                    capability_id="unleash-client-python-container-blueprint",
                    direction="outbound",
                    protocol="https",
                    required=False,
                    secrets_required=["UNLEASH_API_TOKEN"],
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="pattern-mto-isolation",
                    kind="security",
                    description="Cross-tenant read/write isolation check",
                    command_or_ref="pytest tests/integration/test_tenant_isolation.py",
                    passed=True,
                    evidence_hash="sha256:pattern-baseline-mto-001",
                )
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="isolation_mode",
                    description="Database tenant isolation strategy",
                    param_type="enum",
                    default_value="row_level_security",
                    allowed_values=["row_level_security", "schema_per_tenant", "db_per_tenant"],
                    impact_scope="isolation",
                ),
                AdaptationPointSpec(
                    key="trial_days",
                    description="Free trial duration before billing enforcement",
                    param_type="int",
                    default_value=14,
                    impact_scope="billing",
                ),
                AdaptationPointSpec(
                    key="require_sso",
                    description="Require enterprise SSO for tenant members",
                    param_type="bool",
                    default_value=False,
                    impact_scope="security",
                ),
            ],
            reused_capabilities=[
                "resend-python-container-blueprint",
                "stripe-python-api-subsystem",
                "unleash-client-python-container-blueprint",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-mto-single-currency",
                    category="domain",
                    statement="Pattern defaults to USD single-currency subscription billing.",
                    severity="medium",
                    must_verify_in_project=True,
                ),
                ProjectAssumption(
                    assumption_id="asm-mto-rls-db",
                    category="security",
                    statement="Row-level security assumes PostgreSQL session tenant context.",
                    severity="high",
                    must_verify_in_project=True,
                ),
            ],
            tags=["saas", "multi-tenant", "onboarding", "billing"],
        ),
        ProductPattern(
            pattern_id="approval-workflows",
            name="Approval Workflows",
            version="1.0.0",
            category=PatternCategory.APPROVAL_WORKFLOW,
            summary=(
                "Configurable multi-stage human-in-the-loop approval pipeline with "
                "policy evaluation, audit trail, escalation, and notifications."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="ApprovalRequest",
                    fields=[
                        PatternFieldSpec(name="id", field_type="uuid"),
                        PatternFieldSpec(name="subject_type", field_type="str"),
                        PatternFieldSpec(name="requester_id", field_type="uuid"),
                        PatternFieldSpec(name="state", field_type="str"),
                    ],
                    relationships=["has_many:ApprovalDecision"],
                    invariants=["requester cannot self-approve when segregation_of_duties=true"],
                ),
                DomainEntitySpec(
                    name="ApprovalDecision",
                    fields=[
                        PatternFieldSpec(name="id", field_type="uuid"),
                        PatternFieldSpec(name="request_id", field_type="uuid"),
                        PatternFieldSpec(name="approver_id", field_type="uuid"),
                        PatternFieldSpec(name="decision", field_type="str"),
                    ],
                    relationships=["belongs_to:ApprovalRequest"],
                    invariants=["decision records are append-only"],
                ),
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Submit and Review Approval Request",
                    actor="approver",
                    goal="Review structured request summary and record auditable decision",
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="requester",
                            action="Submit change request with rationale",
                            expected_outcome="Request enters pending_review and notifies approvers",
                            ui_view="ApprovalSubmissionForm",
                        ),
                        UserJourneyStep(
                            step_number=2,
                            actor="approver",
                            action="Inspect diff/risk summary and approve or reject",
                            expected_outcome="Immutable decision recorded and state updated",
                            ui_view="ApprovalInboxDetail",
                        ),
                    ],
                    success_criteria=["Audit trail records actor, timestamp, and rationale"],
                )
            ],
            contracts=[
                ContractSpec(
                    name="SubmitApprovalDecision",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/approvals/{request_id}/decisions",
                    request_schema={"decision": "str", "comment": "str"},
                    response_schema={"request_id": "uuid", "state": "str"},
                ),
                ContractSpec(
                    name="ApprovalCompletedEvent",
                    kind="event",
                    method_or_topic="approval.completed",
                    path_or_channel="events.approvals",
                    response_schema={"request_id": "uuid", "outcome": "str"},
                ),
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="Approval Queue and Decision Drawer",
                    view_type="table",
                    components=[
                        "FilterableQueueTable",
                        "RiskBadge",
                        "DecisionDrawer",
                        "AuditTimeline",
                    ],
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["requester", "approver", "auditor"],
                rules=[
                    PermissionRuleSpec(
                        role="approver",
                        resource="approval_request",
                        actions=["read", "approve", "reject"],
                        scope="tenant",
                        conditions=["actor_id != request.requester_id"],
                    ),
                    PermissionRuleSpec(
                        role="auditor",
                        resource="approval_request",
                        actions=["read", "export_audit"],
                        scope="tenant",
                    ),
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="ApprovalStateMachine",
                initial_state="draft",
                terminal_states=["approved", "rejected", "cancelled"],
                states=[
                    "draft",
                    "pending_review",
                    "escalated",
                    "approved",
                    "rejected",
                    "cancelled",
                ],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="draft",
                        to_state="pending_review",
                        trigger="submit",
                        allowed_roles=["requester"],
                    ),
                    WorkflowTransitionSpec(
                        from_state="pending_review",
                        to_state="approved",
                        trigger="approve",
                        guard_condition="quorum_met",
                        allowed_roles=["approver"],
                    ),
                    WorkflowTransitionSpec(
                        from_state="pending_review",
                        to_state="rejected",
                        trigger="reject",
                        allowed_roles=["approver"],
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="Structured Risk Summarizer",
                    capability_id="instructor-api-subsystem",
                    direction="outbound",
                    protocol="https",
                    required=False,
                ),
                IntegrationPointSpec(
                    name="Decision Schema Validation",
                    capability_id="instructor-data-models",
                    direction="outbound",
                    protocol="in_process",
                ),
                IntegrationPointSpec(
                    name="Approval Notifications",
                    capability_id="resend-python-container-blueprint",
                    direction="outbound",
                    protocol="https",
                    secrets_required=["RESEND_API_KEY"],
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="pattern-apv-sod",
                    kind="security",
                    description="Segregation of duties prevents self-approval",
                    command_or_ref="pytest tests/unit/test_approval_sod.py",
                    passed=True,
                    evidence_hash="sha256:pattern-baseline-apv-001",
                )
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="required_approvals",
                    description="Minimum distinct approvers required for quorum",
                    param_type="int",
                    default_value=1,
                    impact_scope="security",
                ),
                AdaptationPointSpec(
                    key="segregation_of_duties",
                    description="Prevent requester from approving their own request",
                    param_type="bool",
                    default_value=True,
                    impact_scope="security",
                ),
                AdaptationPointSpec(
                    key="sla_hours",
                    description="Hours before automatic escalation",
                    param_type="int",
                    default_value=24,
                    impact_scope="configuration",
                ),
            ],
            reused_capabilities=[
                "instructor-api-subsystem",
                "instructor-data-models",
                "resend-python-container-blueprint",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-apv-sequential-stages",
                    category="domain",
                    statement="Default state machine models single-tier quorum approval.",
                    severity="medium",
                    must_verify_in_project=True,
                ),
            ],
            tags=["workflow", "governance", "approvals", "audit"],
        ),
        ProductPattern(
            pattern_id="inventory-resource-allocation",
            name="Inventory and Resource Allocation",
            version="1.0.0",
            category=PatternCategory.INVENTORY_ALLOCATION,
            summary=(
                "Optimistic-locked resource reservation, allocation, release, and "
                "semantic availability matching across finite pools."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="ResourcePool",
                    fields=[
                        PatternFieldSpec(name="id", field_type="uuid"),
                        PatternFieldSpec(name="sku_or_kind", field_type="str"),
                        PatternFieldSpec(name="total_capacity", field_type="int"),
                        PatternFieldSpec(name="available_capacity", field_type="int"),
                    ],
                    invariants=["0 <= available_capacity <= total_capacity"],
                ),
                DomainEntitySpec(
                    name="Reservation",
                    fields=[
                        PatternFieldSpec(name="id", field_type="uuid"),
                        PatternFieldSpec(name="pool_id", field_type="uuid"),
                        PatternFieldSpec(name="quantity", field_type="int"),
                        PatternFieldSpec(name="expires_at", field_type="datetime"),
                    ],
                    relationships=["belongs_to:ResourcePool"],
                    invariants=["quantity > 0"],
                ),
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Reserve and Commit Resource Capacity",
                    actor="operations_planner",
                    goal="Hold capacity without overselling and commit upon confirmation",
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="operations_planner",
                            action="Search available pools and place time-bounded reservation",
                            expected_outcome="Capacity decremented atomically with TTL",
                            ui_view="ResourceAllocationBoard",
                        ),
                        UserJourneyStep(
                            step_number=2,
                            actor="operations_planner",
                            action="Commit reservation to active allocation",
                            expected_outcome="Reservation transitions to committed",
                            ui_view="ReservationDetailPanel",
                        ),
                    ],
                    success_criteria=["Concurrent reservations never exceed total_capacity"],
                )
            ],
            contracts=[
                ContractSpec(
                    name="CreateReservation",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/allocations/reservations",
                    request_schema={"pool_id": "uuid", "quantity": "int", "ttl_seconds": "int"},
                    response_schema={"reservation_id": "uuid", "status": "str"},
                )
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="Capacity Dashboard and Allocation Grid",
                    view_type="dashboard",
                    components=["UtilizationMeter", "PoolTable", "ReservationDrawer"],
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["operations_planner", "viewer", "admin"],
                rules=[
                    PermissionRuleSpec(
                        role="operations_planner",
                        resource="reservation",
                        actions=["read", "create", "commit", "release"],
                        scope="tenant",
                    )
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="ReservationLifecycle",
                initial_state="reserved",
                terminal_states=["committed", "released", "expired"],
                states=["reserved", "committed", "released", "expired"],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="reserved",
                        to_state="committed",
                        trigger="commit",
                        allowed_roles=["operations_planner", "admin"],
                    ),
                    WorkflowTransitionSpec(
                        from_state="reserved",
                        to_state="released",
                        trigger="release",
                        allowed_roles=["operations_planner", "admin"],
                    ),
                    WorkflowTransitionSpec(
                        from_state="reserved",
                        to_state="expired",
                        trigger="ttl_elapsed",
                        allowed_roles=["system"],
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="Semantic Resource Matching",
                    capability_id="qdrant-client-data-models",
                    direction="outbound",
                    protocol="grpc",
                    required=False,
                ),
                IntegrationPointSpec(
                    name="Allocation Policy Rollout",
                    capability_id="unleash-client-python-container-blueprint",
                    direction="outbound",
                    protocol="https",
                    required=False,
                ),
                IntegrationPointSpec(
                    name="Structured Demand Extraction",
                    capability_id="instructor-container-blueprint",
                    direction="outbound",
                    protocol="https",
                    required=False,
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="pattern-inv-concurrency",
                    kind="integration",
                    description="Concurrent reservation requests cannot oversell pool",
                    command_or_ref="pytest tests/integration/test_allocation_concurrency.py",
                    passed=True,
                    evidence_hash="sha256:pattern-baseline-inv-001",
                )
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="allow_backorder",
                    description="Allow allocations when available_capacity reaches zero",
                    param_type="bool",
                    default_value=False,
                    impact_scope="domain",
                ),
                AdaptationPointSpec(
                    key="reservation_ttl_seconds",
                    description="Default reservation hold timeout in seconds",
                    param_type="int",
                    default_value=900,
                    impact_scope="configuration",
                ),
            ],
            reused_capabilities=[
                "qdrant-client-data-models",
                "unleash-client-python-container-blueprint",
                "instructor-container-blueprint",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-inv-integer-units",
                    category="domain",
                    statement="Capacity is modeled in discrete integer units, not fractional quantities.",
                    severity="medium",
                    must_verify_in_project=True,
                ),
            ],
            tags=["inventory", "allocation", "operations", "concurrency"],
        ),
        ProductPattern(
            pattern_id="case-management",
            name="Case Management",
            version="1.0.0",
            category=PatternCategory.CASE_MANAGEMENT,
            summary=(
                "Intake, triage, assignment, evidence collection, SLA tracking, and "
                "resolution lifecycle for support, compliance, or operations cases."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="CaseRecord",
                    fields=[
                        PatternFieldSpec(name="id", field_type="uuid"),
                        PatternFieldSpec(name="title", field_type="str"),
                        PatternFieldSpec(name="priority", field_type="str"),
                        PatternFieldSpec(name="status", field_type="str"),
                        PatternFieldSpec(name="assignee_id", field_type="uuid", required=False),
                    ],
                    relationships=["has_many:CaseNote", "has_many:CaseAttachment"],
                    invariants=["resolved case requires resolution_summary"],
                )
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Triage and Resolve Case",
                    actor="case_worker",
                    goal="Classify incoming case, gather evidence, and close with resolution",
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="intake_agent",
                            action="Log incoming case with priority and initial evidence",
                            expected_outcome="Case created in open state and queued for triage",
                            ui_view="CaseIntakeForm",
                        ),
                        UserJourneyStep(
                            step_number=2,
                            actor="case_worker",
                            action="Claim case, link similar historical cases, and record resolution",
                            expected_outcome="Case transitions to resolved and notifies reporter",
                            ui_view="CaseDetailWorkspace",
                        ),
                    ],
                    success_criteria=["SLA timer tracked and resolution summary persisted"],
                )
            ],
            contracts=[
                ContractSpec(
                    name="CreateCase",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/cases",
                    request_schema={"title": "str", "priority": "str", "description": "str"},
                    response_schema={"case_id": "uuid", "status": "str"},
                ),
                ContractSpec(
                    name="CaseResolvedEvent",
                    kind="event",
                    method_or_topic="case.resolved",
                    path_or_channel="events.cases",
                    response_schema={"case_id": "uuid", "resolution_code": "str"},
                ),
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="Case Triage Board and Evidence Workspace",
                    view_type="kanban",
                    components=["PriorityColumnBoard", "SlaCountdownChip", "EvidenceTimeline"],
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["reporter", "case_worker", "supervisor"],
                rules=[
                    PermissionRuleSpec(
                        role="case_worker",
                        resource="case",
                        actions=["read", "claim", "comment", "resolve"],
                        scope="tenant",
                    ),
                    PermissionRuleSpec(
                        role="supervisor",
                        resource="case",
                        actions=["read", "assign", "reopen", "close"],
                        scope="tenant",
                    ),
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="CaseLifecycle",
                initial_state="open",
                terminal_states=["closed"],
                states=["open", "triaged", "in_progress", "resolved", "closed"],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="open",
                        to_state="triaged",
                        trigger="triage",
                        allowed_roles=["case_worker", "supervisor"],
                    ),
                    WorkflowTransitionSpec(
                        from_state="triaged",
                        to_state="in_progress",
                        trigger="claim",
                        allowed_roles=["case_worker"],
                    ),
                    WorkflowTransitionSpec(
                        from_state="in_progress",
                        to_state="resolved",
                        trigger="resolve",
                        guard_condition="resolution_summary_present",
                        allowed_roles=["case_worker", "supervisor"],
                    ),
                    WorkflowTransitionSpec(
                        from_state="resolved",
                        to_state="closed",
                        trigger="close",
                        allowed_roles=["supervisor"],
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="Multi-Agent Triage Handoff",
                    capability_id="openai-swarm-data-models",
                    direction="outbound",
                    protocol="in_process",
                    required=False,
                ),
                IntegrationPointSpec(
                    name="Similar Case Retrieval",
                    capability_id="qdrant-client-data-models",
                    direction="outbound",
                    protocol="grpc",
                    required=False,
                ),
                IntegrationPointSpec(
                    name="Structured Case Extraction",
                    capability_id="instructor-data-models",
                    direction="outbound",
                    protocol="in_process",
                    required=False,
                ),
                IntegrationPointSpec(
                    name="Case Update Emails",
                    capability_id="resend-python-container-blueprint",
                    direction="outbound",
                    protocol="https",
                    secrets_required=["RESEND_API_KEY"],
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="pattern-case-transitions",
                    kind="unit",
                    description="Case state machine enforces resolution summary before resolve",
                    command_or_ref="pytest tests/unit/test_case_lifecycle.py",
                    passed=True,
                    evidence_hash="sha256:pattern-baseline-case-001",
                )
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="default_sla_hours",
                    description="Target SLA hours for standard priority cases",
                    param_type="int",
                    default_value=48,
                    impact_scope="configuration",
                ),
                AdaptationPointSpec(
                    key="enable_pii_redaction",
                    description="Automatically redact PII fields in case exports",
                    param_type="bool",
                    default_value=True,
                    impact_scope="compliance",
                ),
            ],
            reused_capabilities=[
                "openai-swarm-data-models",
                "qdrant-client-data-models",
                "instructor-data-models",
                "resend-python-container-blueprint",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-case-retention",
                    category="compliance",
                    statement="Case evidence retention period must match project legal policy.",
                    severity="high",
                    must_verify_in_project=True,
                ),
            ],
            tags=["cases", "triage", "support", "sla"],
        ),
    ]


class PatternLibrary:
    """Versioned, parameterized blueprint and product-pattern library."""

    def __init__(self, *, seed_defaults: bool = True) -> None:
        self._patterns: dict[str, dict[str, ProductPattern]] = {}
        self._instantiations: dict[str, PatternInstantiation] = {}
        self._blueprints: dict[str, ApplicationBlueprint] = {}
        if seed_defaults:
            for pattern in _build_builtin_patterns():
                self.register_pattern(pattern)

    def register_pattern(self, pattern: ProductPattern) -> ProductPattern:
        """Register a new pattern or a new immutable semver version of an existing pattern."""
        versions = self._patterns.setdefault(pattern.pattern_id, {})
        if pattern.version in versions:
            raise ValueError(
                f"Pattern {pattern.pattern_id!r} version {pattern.version!r} already exists; "
                "bump semantic version instead of mutating published versions."
            )
        stored = pattern.model_copy(deep=True)
        versions[stored.version] = stored
        return stored

    def list_versions(self, pattern_id: str) -> list[str]:
        """Return all registered semantic versions for a pattern sorted ascending."""
        versions = self._patterns.get(pattern_id)
        if not versions:
            raise KeyError(f"Pattern {pattern_id!r} not found.")
        return sorted(versions.keys(), key=_semver_key)

    def get_pattern(self, pattern_id: str, version: str | None = None) -> ProductPattern:
        """Retrieve a specific version or the latest version of a pattern."""
        versions = self._patterns.get(pattern_id)
        if not versions:
            raise KeyError(f"Pattern {pattern_id!r} not found.")
        target_version = version or self.list_versions(pattern_id)[-1]
        if target_version not in versions:
            raise KeyError(f"Pattern {pattern_id!r} version {target_version!r} not found.")
        return versions[target_version].model_copy(deep=True)

    def list_patterns(
        self,
        *,
        category: PatternCategory | str | None = None,
        tag: str | None = None,
        capability_id: str | None = None,
        latest_only: bool = True,
    ) -> list[ProductPattern]:
        """Query registered patterns by category, tag, or reused capability."""
        results: list[ProductPattern] = []
        for pattern_id in sorted(self._patterns.keys()):
            versions = self.list_versions(pattern_id)
            selected = [versions[-1]] if latest_only else versions
            for ver in selected:
                pat = self._patterns[pattern_id][ver]
                if category is not None and pat.category != PatternCategory(category):
                    continue
                if tag is not None and tag not in pat.tags:
                    continue
                if capability_id is not None and capability_id not in pat.reused_capabilities:
                    continue
                results.append(pat.model_copy(deep=True))
        return results

    def instantiate_pattern(
        self,
        *,
        pattern_id: str,
        project_id: str,
        project_name: str,
        parameters: dict[str, Any] | None = None,
        version: str | None = None,
        project_context: dict[str, Any] | None = None,
        synthesize_blueprint: bool = False,
    ) -> PatternInstantiation:
        """Instantiate a parameterized pattern for a target project.

        Instantiations are ALWAYS created as unverified and not production-ready.
        """
        pattern = self.get_pattern(pattern_id, version=version)
        provided = dict(parameters or {})

        spec_by_key = {spec.key: spec for spec in pattern.adaptation_points}
        unknown_keys = sorted(set(provided.keys()) - set(spec_by_key.keys()))
        if unknown_keys:
            raise ValueError(
                f"Unknown adaptation parameter(s) for {pattern.pattern_id}: {', '.join(unknown_keys)}"
            )

        resolved_params: dict[str, Any] = {}
        for spec in pattern.adaptation_points:
            if spec.key in provided:
                val = provided[spec.key]
            elif spec.default_value is not None:
                val = spec.default_value
            elif spec.required:
                raise ValueError(
                    f"Missing required adaptation parameter {spec.key!r} for {pattern.pattern_id}."
                )
            else:
                val = None
            _validate_param_value(spec, val)
            resolved_params[spec.key] = val

        assumptions = identify_project_assumptions(
            pattern=pattern,
            parameters=resolved_params,
            project_context=project_context,
        )

        blueprint_id: str | None = None
        if synthesize_blueprint:
            blueprint = build_application_blueprint(
                app_name=project_name,
                requirements={
                    "requirement_id": f"req-{project_id}-{pattern.pattern_id}",
                    "entities": [e.name for e in pattern.domain_model],
                },
                architecture={
                    "architecture_id": f"arch-{pattern.pattern_id}-v{pattern.version}",
                    "runtime": {"language": "python", "framework": "fastapi"},
                },
                approved=True,
                reused_capabilities=list(pattern.reused_capabilities),
            )
            self._blueprints[blueprint.blueprint_id] = blueprint
            blueprint_id = blueprint.blueprint_id

        instantiation = PatternInstantiation(
            pattern_id=pattern.pattern_id,
            pattern_version=pattern.version,
            project_id=project_id.strip(),
            project_name=project_name.strip(),
            parameters=resolved_params,
            resolved_assumptions=assumptions,
            verification_status=VerificationStatus.UNVERIFIED,
            production_ready=False,
            blueprint_id=blueprint_id,
        )
        instantiation.readiness_blockers = evaluate_readiness_blockers(instantiation)
        self._instantiations[instantiation.instantiation_id] = instantiation
        return instantiation.model_copy(deep=True)

    def get_instantiation(self, instantiation_id: str) -> PatternInstantiation:
        """Retrieve a recorded pattern instantiation."""
        inst = self._instantiations.get(instantiation_id)
        if inst is None:
            raise KeyError(f"Pattern instantiation {instantiation_id!r} not found.")
        return inst.model_copy(deep=True)

    def get_blueprint(self, blueprint_id: str) -> ApplicationBlueprint:
        """Retrieve a synthesized ApplicationBlueprint linked to an instantiation."""
        bp = self._blueprints.get(blueprint_id)
        if bp is None:
            raise KeyError(f"Blueprint {blueprint_id!r} not found.")
        return bp.model_copy(deep=True)

    def record_project_verification(
        self,
        *,
        instantiation_id: str,
        evidence: list[TestEvidenceSpec],
        verified_assumptions: list[str] | None = None,
    ) -> PatternInstantiation:
        """Record project-specific test evidence and verified assumptions.

        Sets production_ready=True ONLY when all project tests pass with evidence
        hashes and all required project-specific assumptions are verified.
        """
        inst = self._instantiations.get(instantiation_id)
        if inst is None:
            raise KeyError(f"Pattern instantiation {instantiation_id!r} not found.")

        known_assumption_ids = {a.assumption_id for a in inst.resolved_assumptions}
        for asm_id in verified_assumptions or []:
            if asm_id not in known_assumption_ids:
                raise ValueError(
                    f"Unknown assumption_id {asm_id!r} for instantiation {instantiation_id!r}."
                )

        inst.project_verification_evidence = [e.model_copy(deep=True) for e in evidence]
        merged_verified = sorted(set(inst.verified_assumptions) | set(verified_assumptions or []))
        inst.verified_assumptions = merged_verified

        blockers = evaluate_readiness_blockers(inst)
        inst.readiness_blockers = blockers

        if any(not e.passed for e in inst.project_verification_evidence):
            inst.verification_status = VerificationStatus.FAILED
            inst.production_ready = False
            inst.verified_at = None
        elif not blockers:
            inst.verification_status = VerificationStatus.PROJECT_VERIFIED
            inst.production_ready = True
            inst.verified_at = datetime.now(UTC)
        else:
            inst.verification_status = VerificationStatus.UNVERIFIED
            inst.production_ready = False
            inst.verified_at = None

        return inst.model_copy(deep=True)

    def measure_pattern_reuse(self, pattern_id: str) -> PatternReuseMetrics:
        """Measure reuse of a pattern across distinct projects and versions."""
        latest = self.get_pattern(pattern_id)
        matching = [inst for inst in self._instantiations.values() if inst.pattern_id == pattern_id]
        project_ids = sorted({inst.project_id for inst in matching})
        versions_used = sorted({inst.pattern_version for inst in matching}, key=_semver_key)

        verified = sum(
            1
            for inst in matching
            if inst.verification_status == VerificationStatus.PROJECT_VERIFIED
        )
        failed = sum(
            1 for inst in matching if inst.verification_status == VerificationStatus.FAILED
        )
        unverified = len(matching) - verified - failed

        override_counts: Counter[str] = Counter()
        for inst in matching:
            pat = self.get_pattern(inst.pattern_id, version=inst.pattern_version)
            defaults = {spec.key: spec.default_value for spec in pat.adaptation_points}
            for key, value in inst.parameters.items():
                if key in defaults and value != defaults[key]:
                    override_counts[key] += 1

        verification_rate = round(verified / len(matching), 4) if matching else 0.0
        return PatternReuseMetrics(
            pattern_id=pattern_id,
            pattern_name=latest.name,
            latest_version=latest.version,
            versions_used=versions_used,
            total_instantiations=len(matching),
            distinct_projects=len(project_ids),
            project_ids=project_ids,
            verified_instantiations=verified,
            unverified_instantiations=unverified,
            failed_instantiations=failed,
            verification_rate=verification_rate,
            common_parameter_overrides=dict(override_counts),
        )

    def get_library_reuse_summary(self) -> LibraryReuseSummary:
        """Compute cross-project reuse metrics across all registered patterns."""
        per_pattern = [self.measure_pattern_reuse(pid) for pid in sorted(self._patterns.keys())]
        all_projects = {inst.project_id for inst in self._instantiations.values()}
        total_versions = sum(len(versions) for versions in self._patterns.values())
        verified_total = sum(m.verified_instantiations for m in per_pattern)
        return LibraryReuseSummary(
            total_patterns=len(self._patterns),
            total_versions=total_versions,
            total_instantiations=len(self._instantiations),
            distinct_projects=len(all_projects),
            verified_instantiations=verified_total,
            patterns=per_pattern,
        )


_DEFAULT_LIBRARY = PatternLibrary(seed_defaults=True)


def get_default_pattern_library() -> PatternLibrary:
    """Return the process-wide default PatternLibrary instance."""
    return _DEFAULT_LIBRARY


def reset_default_pattern_library() -> PatternLibrary:
    """Reset the process-wide default PatternLibrary (used in tests)."""
    global _DEFAULT_LIBRARY
    _DEFAULT_LIBRARY = PatternLibrary(seed_defaults=True)
    return _DEFAULT_LIBRARY
