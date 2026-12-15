"""P10-04 — Product-Pattern Intelligence Engine.

Builds on ENVIOR's existing Blueprint and Product-Pattern Library (``PatternLibrary``)
and L3-verified capabilities to provide:
- Complete, reusable, verified domain patterns (workflows, schemas, UI, permissions,
  APIs, tests, and adaptation points) covering all 10 Roadmap Section 4.6 product domains.
- Hidden-assumption leakage detection and source-project sanitization so patterns can
  be adapted to a different project without importing hidden project assumptions.
- Intelligent pattern recommendation and compatibility scoring for target projects.
- Isolated cross-project adaptation with mandatory target-project verification.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from packages.common_models.pattern_library import (
    AdaptationPointSpec,
    ContractSpec,
    DomainEntitySpec,
    IntegrationPointSpec,
    PatternCategory,
    PatternFieldSpec,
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
from packages.common_models.product_pattern_intelligence import (
    L3_VERIFIED_CAPABILITIES,
    AdaptedVerificationChecklistItem,
    AdaptPatternRequest,
    ExtractPatternRequest,
    ExtractPatternResult,
    HiddenAssumptionFinding,
    HiddenAssumptionScanReport,
    LeakageCategory,
    LeakageSeverity,
    PatternAdaptationPlan,
    PatternCompletenessCheck,
    PatternIntelligenceEntry,
    PatternRecommendation,
    PatternRecommendationRequest,
    ProductPatternIntelligenceReport,
    VerifyAdaptationRequest,
)
from workers.foundry.pattern_library import PatternLibrary

_URL_RE = re.compile(r"https?://[A-Za-z0-9._:/?&=%-]+", re.IGNORECASE)
_INTERNAL_HOST_RE = re.compile(
    r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:internal|local|corp|lan)\b",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SECRET_RE = re.compile(
    r"(?:sk_(?:live|test)_[A-Za-z0-9]+|pk_(?:live|test)_[A-Za-z0-9]+|"
    r"ghp_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._-]{12,})"
)
_ENV_PATH_RE = re.compile(r"(?:[A-Za-z]:\\Users\\|/Users/|/home/[a-z0-9_-]+/|/var/app/)")
_HARDCODED_TENANT_RE = re.compile(
    r"\b(?:tenant|org)[-_](?:prod|staging|acme|corp|client)[-_a-z0-9]*\b",
    re.IGNORECASE,
)


class PatternIntelligenceError(Exception):
    """Base error for product-pattern intelligence operations."""


class PatternNotFoundError(PatternIntelligenceError):
    """Raised when a requested pattern or adaptation does not exist."""


class PatternConflictError(PatternIntelligenceError):
    """Raised when registering a duplicate pattern version."""


class PatternIsolationError(PatternIntelligenceError):
    """Raised when hidden project assumptions block pattern registration or adaptation."""


class PatternVerificationError(PatternIntelligenceError):
    """Raised when target-project verification violates isolation or provenance rules."""


def _build_extended_domain_patterns() -> list[ProductPattern]:
    """Build the 6 additional Roadmap Section 4.6 verified domain patterns.

    Combined with the 4 built-in patterns already seeded by ``PatternLibrary``
    (multi-tenant-onboarding, approval-workflows, inventory-resource-allocation,
    case-management), this provides all 10 verified product-pattern domains.
    """
    return [
        ProductPattern(
            pattern_id="audit-compliance-trails",
            name="Audit and Compliance Trails",
            version="1.0.0",
            category=PatternCategory.CUSTOM,
            summary=(
                "Append-only, tamper-evident audit logging with cryptographic hash chaining, "
                "retention policies, regulator export bundles, and role-scoped review."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="AuditEvent",
                    fields=[
                        PatternFieldSpec(name="event_id", field_type="uuid"),
                        PatternFieldSpec(name="tenant_id", field_type="str"),
                        PatternFieldSpec(name="actor_id", field_type="str"),
                        PatternFieldSpec(name="action", field_type="str"),
                        PatternFieldSpec(name="resource_ref", field_type="str"),
                        PatternFieldSpec(name="prev_hash", field_type="str"),
                        PatternFieldSpec(name="event_hash", field_type="str"),
                    ],
                    invariants=["Events are append-only and never mutated or hard-deleted"],
                ),
                DomainEntitySpec(
                    name="ComplianceExport",
                    fields=[
                        PatternFieldSpec(name="export_id", field_type="uuid"),
                        PatternFieldSpec(name="scope_filter", field_type="json"),
                        PatternFieldSpec(name="bundle_sha256", field_type="str"),
                        PatternFieldSpec(name="status", field_type="str"),
                    ],
                    relationships=["AuditEvent 1..* -> ComplianceExport"],
                ),
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Generate tamper-evident compliance export",
                    actor="compliance_auditor",
                    goal="Export a verified, hash-chained audit trail for a date window",
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="compliance_auditor",
                            action="Select tenant scope and date range",
                            expected_outcome="Export job created and chain integrity checked",
                            ui_view="AuditExplorerTable",
                        ),
                        UserJourneyStep(
                            step_number=2,
                            actor="compliance_auditor",
                            action="Download signed evidence bundle",
                            expected_outcome="Bundle checksum and chain verification report issued",
                            ui_view="ExportDetailDrawer",
                        ),
                    ],
                    success_criteria=["Hash chain verified with zero broken links"],
                )
            ],
            contracts=[
                ContractSpec(
                    name="AppendAuditEvent",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/audit/events",
                    request_schema={"action": "str", "resource_ref": "str", "metadata": "dict"},
                    response_schema={"event_id": "uuid", "event_hash": "str"},
                ),
                ContractSpec(
                    name="VerifyAuditChain",
                    kind="http_api",
                    method_or_topic="GET",
                    path_or_channel="/api/v1/audit/verify",
                    response_schema={"valid": "bool", "checked_events": "int"},
                ),
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="AuditExplorerTable",
                    view_type="table",
                    components=["FilterBar", "HashChainBadge", "ExportTriggerButton"],
                    accessibility_notes="Keyboard-navigable log rows with ARIA live status.",
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["auditor", "security_admin", "service_writer"],
                rules=[
                    PermissionRuleSpec(
                        role="service_writer",
                        resource="audit_event",
                        actions=["create"],
                        scope="tenant",
                    ),
                    PermissionRuleSpec(
                        role="auditor",
                        resource="audit_event",
                        actions=["read", "export", "verify"],
                        scope="tenant",
                    ),
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="ComplianceExportLifecycle",
                initial_state="requested",
                terminal_states=["delivered", "failed"],
                states=["requested", "verifying_chain", "packaged", "delivered", "failed"],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="requested",
                        to_state="verifying_chain",
                        trigger="start_verification",
                    ),
                    WorkflowTransitionSpec(
                        from_state="verifying_chain",
                        to_state="packaged",
                        trigger="chain_valid",
                    ),
                    WorkflowTransitionSpec(
                        from_state="packaged",
                        to_state="delivered",
                        trigger="mark_delivered",
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="StructuredAuditModels",
                    capability_id="instructor-data-models",
                    direction="outbound",
                    protocol="in-process",
                ),
                IntegrationPointSpec(
                    name="ComplianceFeatureFlags",
                    capability_id="unleash-client-python-container-blueprint",
                    direction="outbound",
                    protocol="http",
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="audit-chain-tamper-test",
                    kind="security",
                    description="Detects any modified or deleted audit record in hash chain",
                    command_or_ref="pytest tests/audit/test_hash_chain.py",
                ),
                TestEvidenceSpec(
                    test_id="audit-api-contract-test",
                    kind="contract",
                    description="Validates append and verify API contracts",
                    command_or_ref="pytest tests/audit/test_contracts.py",
                ),
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="retention_days",
                    description="Minimum retention window in days before cold archival",
                    param_type="int",
                    default_value=365,
                    impact_scope="compliance",
                ),
                AdaptationPointSpec(
                    key="compliance_framework",
                    description="Target compliance framework profile",
                    param_type="enum",
                    default_value="soc2",
                    allowed_values=["soc2", "hipaa", "iso27001", "gdpr"],
                    impact_scope="compliance",
                ),
            ],
            reused_capabilities=[
                "instructor-data-models",
                "unleash-client-python-container-blueprint",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-audit-clock-sync",
                    category="compliance",
                    statement="Target project uses UTC monotonic timestamps for audit ordering.",
                    severity="high",
                )
            ],
            tags=["audit", "compliance", "security", "soc2", "governance"],
        ),
        ProductPattern(
            pattern_id="subscription-billing-lifecycle",
            name="Subscription and Billing Lifecycle",
            version="1.0.0",
            category=PatternCategory.BILLING_SUBSCRIPTION,
            summary=(
                "Complete SaaS subscription lifecycle with plans, trials, seat metering, "
                "idempotent webhook processing, dunning notifications, and entitlement gating."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="Subscription",
                    fields=[
                        PatternFieldSpec(name="subscription_id", field_type="uuid"),
                        PatternFieldSpec(name="tenant_id", field_type="str"),
                        PatternFieldSpec(name="plan_code", field_type="str"),
                        PatternFieldSpec(name="status", field_type="str"),
                        PatternFieldSpec(name="seat_limit", field_type="int"),
                    ],
                    invariants=["Only one active primary subscription per tenant"],
                ),
                DomainEntitySpec(
                    name="InvoiceRecord",
                    fields=[
                        PatternFieldSpec(name="invoice_id", field_type="str"),
                        PatternFieldSpec(name="amount_minor_units", field_type="int"),
                        PatternFieldSpec(name="currency", field_type="str"),
                        PatternFieldSpec(name="paid", field_type="bool"),
                    ],
                ),
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Upgrade workspace subscription plan",
                    actor="billing_admin",
                    goal="Upgrade plan tier and immediately unlock gated entitlements",
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="billing_admin",
                            action="Select target plan and confirm payment method",
                            expected_outcome="Checkout session created and invoice finalized",
                            ui_view="PlanSelectionWizard",
                        ),
                        UserJourneyStep(
                            step_number=2,
                            actor="system",
                            action="Process verified payment webhook idempotently",
                            expected_outcome="Entitlements updated and receipt emailed",
                            ui_view="BillingDashboard",
                        ),
                    ],
                )
            ],
            contracts=[
                ContractSpec(
                    name="CreateCheckoutSession",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/billing/checkout",
                    request_schema={"plan_code": "str", "seats": "int"},
                    response_schema={"checkout_session_id": "str"},
                ),
                ContractSpec(
                    name="HandleBillingWebhook",
                    kind="webhook",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/billing/webhooks",
                    auth_required=False,
                ),
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="BillingDashboard",
                    view_type="dashboard",
                    components=["PlanComparisonGrid", "UsageMeter", "InvoiceHistoryTable"],
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["billing_admin", "tenant_member"],
                rules=[
                    PermissionRuleSpec(
                        role="billing_admin",
                        resource="subscription",
                        actions=["read", "update", "cancel"],
                        scope="tenant",
                    ),
                    PermissionRuleSpec(
                        role="tenant_member",
                        resource="entitlement",
                        actions=["read"],
                        scope="tenant",
                    ),
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="SubscriptionStateMachine",
                initial_state="trialing",
                terminal_states=["canceled"],
                states=["trialing", "active", "past_due", "canceled"],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="trialing",
                        to_state="active",
                        trigger="payment_succeeded",
                    ),
                    WorkflowTransitionSpec(
                        from_state="active",
                        to_state="past_due",
                        trigger="payment_failed",
                    ),
                    WorkflowTransitionSpec(
                        from_state="past_due",
                        to_state="canceled",
                        trigger="dunning_exhausted",
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="StripeBillingAPI",
                    capability_id="stripe-python-api-subsystem",
                    direction="bidirectional",
                    protocol="http",
                    secrets_required=["STRIPE_API_KEY", "STRIPE_WEBHOOK_SECRET"],
                ),
                IntegrationPointSpec(
                    name="BillingDunningEmail",
                    capability_id="resend-python-container-blueprint",
                    direction="outbound",
                    protocol="http",
                    secrets_required=["RESEND_API_KEY"],
                ),
                IntegrationPointSpec(
                    name="EntitlementFlags",
                    capability_id="unleash-client-python-container-blueprint",
                    direction="outbound",
                    protocol="http",
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="billing-webhook-idempotency",
                    kind="integration",
                    description="Duplicate billing webhooks do not double-charge or corrupt state",
                    command_or_ref="pytest tests/billing/test_webhook_idempotency.py",
                ),
                TestEvidenceSpec(
                    test_id="billing-entitlement-security",
                    kind="security",
                    description="Non-admin roles cannot mutate tenant billing plan",
                    command_or_ref="pytest tests/billing/test_rbac.py",
                ),
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="default_currency",
                    description="ISO-4217 billing currency code",
                    param_type="enum",
                    default_value="USD",
                    allowed_values=["USD", "EUR", "GBP", "CAD"],
                    impact_scope="billing",
                ),
                AdaptationPointSpec(
                    key="trial_days",
                    description="Free trial duration in days",
                    param_type="int",
                    default_value=14,
                    impact_scope="billing",
                ),
            ],
            reused_capabilities=[
                "stripe-python-api-subsystem",
                "resend-python-container-blueprint",
                "unleash-client-python-container-blueprint",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-billing-webhook-sig",
                    category="security",
                    statement="Target project verifies cryptographic webhook signatures before processing.",
                    severity="critical",
                )
            ],
            tags=["billing", "subscriptions", "saas", "stripe", "entitlements"],
        ),
        ProductPattern(
            pattern_id="ai-assisted-review",
            name="AI-Assisted Human-in-the-Loop Review",
            version="1.0.0",
            category=PatternCategory.AI_AGENT_ORCHESTRATION,
            summary=(
                "Structured AI triage and draft critique with schema-validated findings, "
                "confidence thresholds, escalation routing, and mandatory human sign-off."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="ReviewItem",
                    fields=[
                        PatternFieldSpec(name="review_id", field_type="uuid"),
                        PatternFieldSpec(name="artifact_ref", field_type="str"),
                        PatternFieldSpec(name="ai_confidence", field_type="float"),
                        PatternFieldSpec(name="human_decision", field_type="str"),
                    ],
                    invariants=["Low-confidence items cannot auto-approve"],
                )
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Review AI-triaged submission",
                    actor="domain_reviewer",
                    goal="Inspect structured AI findings and issue final human approval or rejection",
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="ai_assistant",
                            action="Extract structured findings with citations",
                            expected_outcome="Schema-validated ReviewItem queued",
                            ui_view="ReviewQueueKanban",
                        ),
                        UserJourneyStep(
                            step_number=2,
                            actor="domain_reviewer",
                            action="Confirm or override AI recommendation",
                            expected_outcome="Decision recorded with rationale and audit trail",
                            ui_view="SideBySideReviewDetail",
                        ),
                    ],
                )
            ],
            contracts=[
                ContractSpec(
                    name="SubmitForAIReview",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/reviews/triage",
                    request_schema={"artifact_ref": "str"},
                    response_schema={"review_id": "uuid", "findings": "list"},
                ),
                ContractSpec(
                    name="RecordHumanDecision",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/reviews/{review_id}/decision",
                    request_schema={"decision": "str", "rationale": "str"},
                    response_schema={"status": "str"},
                ),
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="SideBySideReviewDetail",
                    view_type="detail",
                    components=["CitationHighlighter", "ConfidenceMeter", "ApprovalBar"],
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["reviewer", "lead_reviewer", "ai_worker"],
                rules=[
                    PermissionRuleSpec(
                        role="ai_worker",
                        resource="review_draft",
                        actions=["create"],
                        scope="tenant",
                    ),
                    PermissionRuleSpec(
                        role="reviewer",
                        resource="review_decision",
                        actions=["read", "approve", "reject"],
                        scope="tenant",
                    ),
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="AIReviewWorkflow",
                initial_state="queued",
                terminal_states=["approved", "rejected"],
                states=["queued", "ai_triaged", "human_review", "approved", "rejected"],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="queued",
                        to_state="ai_triaged",
                        trigger="triage_completed",
                    ),
                    WorkflowTransitionSpec(
                        from_state="ai_triaged",
                        to_state="human_review",
                        trigger="assign_reviewer",
                    ),
                    WorkflowTransitionSpec(
                        from_state="human_review",
                        to_state="approved",
                        trigger="human_approve",
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="InstructorRuntime",
                    capability_id="instructor-container-blueprint",
                    direction="outbound",
                    protocol="http",
                ),
                IntegrationPointSpec(
                    name="InstructorModels",
                    capability_id="instructor-data-models",
                    direction="outbound",
                    protocol="in-process",
                ),
                IntegrationPointSpec(
                    name="InstructorAPI",
                    capability_id="instructor-api-subsystem",
                    direction="outbound",
                    protocol="http",
                ),
                IntegrationPointSpec(
                    name="SwarmEscalationModels",
                    capability_id="openai-swarm-data-models",
                    direction="outbound",
                    protocol="in-process",
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="ai-review-schema-validation",
                    kind="unit",
                    description="Rejects malformed LLM outputs before entering review queue",
                    command_or_ref="pytest tests/review/test_schema_validation.py",
                ),
                TestEvidenceSpec(
                    test_id="ai-review-human-gate",
                    kind="security",
                    description="AI worker role cannot finalize human_decision",
                    command_or_ref="pytest tests/review/test_human_gate.py",
                ),
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="min_confidence_threshold",
                    description="Minimum AI confidence (0-100) before fast-track suggestion",
                    param_type="int",
                    default_value=85,
                    impact_scope="security",
                ),
                AdaptationPointSpec(
                    key="require_dual_review",
                    description="Require two human reviewers for high-risk items",
                    param_type="bool",
                    default_value=False,
                    impact_scope="compliance",
                ),
            ],
            reused_capabilities=[
                "instructor-container-blueprint",
                "instructor-data-models",
                "instructor-api-subsystem",
                "openai-swarm-data-models",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-ai-human-finality",
                    category="security",
                    statement="Human sign-off remains mandatory for regulated decisions in target project.",
                    severity="high",
                )
            ],
            tags=["ai", "review", "human-in-the-loop", "triage", "llm"],
        ),
        ProductPattern(
            pattern_id="search-knowledge-retrieval",
            name="Search and Knowledge Retrieval",
            version="1.0.0",
            category=PatternCategory.CUSTOM,
            summary=(
                "Tenant-isolated hybrid semantic + keyword retrieval with document chunking, "
                "ACL filtering at query time, grounded citations, and relevance evaluation."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="KnowledgeDocument",
                    fields=[
                        PatternFieldSpec(name="doc_id", field_type="uuid"),
                        PatternFieldSpec(name="tenant_id", field_type="str"),
                        PatternFieldSpec(name="acl_groups", field_type="list[str]"),
                        PatternFieldSpec(name="content_hash", field_type="str"),
                    ],
                    invariants=["Every vector chunk carries tenant_id and acl_groups payload"],
                )
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Run ACL-filtered knowledge search",
                    actor="knowledge_worker",
                    goal="Retrieve grounded answers restricted to authorized tenant documents",
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="knowledge_worker",
                            action="Submit natural-language query",
                            expected_outcome="Hybrid search returns cited snippets within ACL scope",
                            ui_view="KnowledgeSearchView",
                        )
                    ],
                )
            ],
            contracts=[
                ContractSpec(
                    name="HybridKnowledgeSearch",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/knowledge/search",
                    request_schema={"query": "str", "top_k": "int"},
                    response_schema={"results": "list", "citations": "list"},
                )
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="KnowledgeSearchView",
                    view_type="dashboard",
                    components=["SearchInput", "FacetFilters", "CitedResultCards"],
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["reader", "indexer"],
                rules=[
                    PermissionRuleSpec(
                        role="reader",
                        resource="knowledge_document",
                        actions=["search", "read"],
                        scope="tenant",
                    ),
                    PermissionRuleSpec(
                        role="indexer",
                        resource="knowledge_document",
                        actions=["index", "delete"],
                        scope="tenant",
                    ),
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="DocumentIndexingWorkflow",
                initial_state="ingested",
                terminal_states=["indexed", "failed"],
                states=["ingested", "chunked", "embedded", "indexed", "failed"],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="ingested",
                        to_state="chunked",
                        trigger="chunk_document",
                    ),
                    WorkflowTransitionSpec(
                        from_state="chunked",
                        to_state="embedded",
                        trigger="embed_chunks",
                    ),
                    WorkflowTransitionSpec(
                        from_state="embedded",
                        to_state="indexed",
                        trigger="upsert_vectors",
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="QdrantVectorModels",
                    capability_id="qdrant-client-data-models",
                    direction="outbound",
                    protocol="http",
                ),
                IntegrationPointSpec(
                    name="StructuredQueryModels",
                    capability_id="instructor-data-models",
                    direction="outbound",
                    protocol="in-process",
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="search-acl-isolation-test",
                    kind="security",
                    description="Verifies cross-tenant and unauthorized ACL chunks are never returned",
                    command_or_ref="pytest tests/search/test_acl_isolation.py",
                )
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="chunk_size_tokens",
                    description="Target chunk size in tokens for document indexing",
                    param_type="int",
                    default_value=512,
                    impact_scope="configuration",
                ),
                AdaptationPointSpec(
                    key="hybrid_search_enabled",
                    description="Combine dense vector similarity with BM25 lexical scoring",
                    param_type="bool",
                    default_value=True,
                    impact_scope="configuration",
                ),
            ],
            reused_capabilities=[
                "qdrant-client-data-models",
                "instructor-data-models",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-search-acl-enforcement",
                    category="security",
                    statement="Target project enforces tenant_id + ACL filter inside vector query predicate.",
                    severity="critical",
                )
            ],
            tags=["search", "rag", "knowledge", "qdrant", "retrieval"],
        ),
        ProductPattern(
            pattern_id="scheduling-dispatch",
            name="Scheduling and Dispatch",
            version="1.0.0",
            category=PatternCategory.CUSTOM,
            summary=(
                "Capacity-aware appointment/job scheduling with conflict detection, "
                "automated dispatch assignment, SLA reminders, and reschedule auditability."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="DispatchJob",
                    fields=[
                        PatternFieldSpec(name="job_id", field_type="uuid"),
                        PatternFieldSpec(name="assignee_id", field_type="str"),
                        PatternFieldSpec(name="window_start_utc", field_type="datetime"),
                        PatternFieldSpec(name="window_end_utc", field_type="datetime"),
                        PatternFieldSpec(name="status", field_type="str"),
                    ],
                    invariants=["No overlapping active jobs for the same assignee"],
                )
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Schedule and dispatch a field job",
                    actor="dispatcher",
                    goal="Assign an available resource without double-booking and notify assignee",
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="dispatcher",
                            action="Select open time slot and qualified assignee",
                            expected_outcome="Conflict check passes and job is dispatched",
                            ui_view="DispatchBoard",
                        )
                    ],
                )
            ],
            contracts=[
                ContractSpec(
                    name="CreateDispatchJob",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/dispatch/jobs",
                    request_schema={"assignee_id": "str", "window_start_utc": "datetime"},
                    response_schema={"job_id": "uuid", "status": "str"},
                )
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="DispatchBoard",
                    view_type="kanban",
                    components=["AvailabilityTimeline", "ConflictBanner", "AssigneeDrawer"],
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["dispatcher", "assignee"],
                rules=[
                    PermissionRuleSpec(
                        role="dispatcher",
                        resource="dispatch_job",
                        actions=["create", "assign", "reschedule", "cancel"],
                        scope="tenant",
                    ),
                    PermissionRuleSpec(
                        role="assignee",
                        resource="dispatch_job",
                        actions=["read", "complete"],
                        scope="owner",
                    ),
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="DispatchJobWorkflow",
                initial_state="scheduled",
                terminal_states=["completed", "canceled"],
                states=["scheduled", "dispatched", "in_progress", "completed", "canceled"],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="scheduled",
                        to_state="dispatched",
                        trigger="notify_assignee",
                    ),
                    WorkflowTransitionSpec(
                        from_state="dispatched",
                        to_state="in_progress",
                        trigger="start_job",
                    ),
                    WorkflowTransitionSpec(
                        from_state="in_progress",
                        to_state="completed",
                        trigger="complete_job",
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="DispatchNotifications",
                    capability_id="resend-python-container-blueprint",
                    direction="outbound",
                    protocol="http",
                ),
                IntegrationPointSpec(
                    name="DispatchEscalationModels",
                    capability_id="openai-swarm-data-models",
                    direction="outbound",
                    protocol="in-process",
                ),
                IntegrationPointSpec(
                    name="AutoDispatchFlag",
                    capability_id="unleash-client-python-container-blueprint",
                    direction="outbound",
                    protocol="http",
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="dispatch-double-booking-prevention",
                    kind="unit",
                    description="Prevents overlapping slot assignments for the same assignee",
                    command_or_ref="pytest tests/dispatch/test_conflict_detection.py",
                )
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="default_timezone",
                    description="IANA timezone identifier for schedule rendering",
                    param_type="str",
                    default_value="UTC",
                    impact_scope="configuration",
                ),
                AdaptationPointSpec(
                    key="sla_reminder_minutes",
                    description="Minutes before start time to send dispatch reminder",
                    param_type="int",
                    default_value=30,
                    impact_scope="configuration",
                ),
            ],
            reused_capabilities=[
                "resend-python-container-blueprint",
                "openai-swarm-data-models",
                "unleash-client-python-container-blueprint",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-dispatch-utc-storage",
                    category="domain",
                    statement="Target project persists schedule timestamps in UTC and converts at UI boundary.",
                    severity="medium",
                )
            ],
            tags=["scheduling", "dispatch", "calendar", "logistics", "sla"],
        ),
        ProductPattern(
            pattern_id="offline-capable-workflows",
            name="Offline-Capable Sync Workflows",
            version="1.0.0",
            category=PatternCategory.CUSTOM,
            summary=(
                "Local-first mutation queue with idempotent sync tokens, optimistic UI state, "
                "deterministic conflict resolution, and reconnect reconciliation."
            ),
            domain_model=[
                DomainEntitySpec(
                    name="OfflineMutation",
                    fields=[
                        PatternFieldSpec(name="mutation_id", field_type="uuid"),
                        PatternFieldSpec(name="client_seq", field_type="int"),
                        PatternFieldSpec(name="entity_ref", field_type="str"),
                        PatternFieldSpec(name="base_version", field_type="int"),
                        PatternFieldSpec(name="sync_state", field_type="str"),
                    ],
                    invariants=["Sync replays are idempotent by mutation_id"],
                )
            ],
            user_journeys=[
                UserJourneySpec(
                    name="Capture edits offline and reconcile on reconnect",
                    actor="field_operator",
                    goal="Continue working without connectivity and safely sync changes later",
                    steps=[
                        UserJourneyStep(
                            step_number=1,
                            actor="field_operator",
                            action="Submit form while offline",
                            expected_outcome="Mutation queued locally with pending badge",
                            ui_view="OfflineFormView",
                        ),
                        UserJourneyStep(
                            step_number=2,
                            actor="system",
                            action="Replay queued mutations on reconnect",
                            expected_outcome="Server reconciles or flags conflict for resolution",
                            ui_view="SyncConflictDrawer",
                        ),
                    ],
                )
            ],
            contracts=[
                ContractSpec(
                    name="SyncMutationBatch",
                    kind="http_api",
                    method_or_topic="POST",
                    path_or_channel="/api/v1/sync/mutations",
                    request_schema={"mutations": "list"},
                    response_schema={"applied": "list", "conflicts": "list"},
                )
            ],
            ui_patterns=[
                UIPatternSpec(
                    name="OfflineFormView",
                    view_type="form",
                    components=["ConnectivityBadge", "PendingQueueCounter", "SyncConflictDrawer"],
                )
            ],
            permission_model=PermissionModelSpec(
                auth_strategy="oidc_jwt",
                tenant_isolation=True,
                roles=["field_operator", "sync_admin"],
                rules=[
                    PermissionRuleSpec(
                        role="field_operator",
                        resource="offline_mutation",
                        actions=["create", "sync", "resolve_conflict"],
                        scope="owner",
                    )
                ],
            ),
            workflow=WorkflowStateMachineSpec(
                name="OfflineSyncLifecycle",
                initial_state="queued_local",
                terminal_states=["synced", "discarded"],
                states=["queued_local", "syncing", "conflict", "synced", "discarded"],
                transitions=[
                    WorkflowTransitionSpec(
                        from_state="queued_local",
                        to_state="syncing",
                        trigger="network_restored",
                    ),
                    WorkflowTransitionSpec(
                        from_state="syncing",
                        to_state="synced",
                        trigger="server_accepted",
                    ),
                    WorkflowTransitionSpec(
                        from_state="syncing",
                        to_state="conflict",
                        trigger="version_mismatch",
                    ),
                ],
            ),
            integration_points=[
                IntegrationPointSpec(
                    name="SyncPayloadModels",
                    capability_id="instructor-data-models",
                    direction="outbound",
                    protocol="in-process",
                ),
                IntegrationPointSpec(
                    name="OfflineRolloutFlag",
                    capability_id="unleash-client-python-container-blueprint",
                    direction="outbound",
                    protocol="http",
                ),
            ],
            tests_and_evidence=[
                TestEvidenceSpec(
                    test_id="offline-sync-idempotency",
                    kind="integration",
                    description="Replaying the same mutation batch twice produces identical server state",
                    command_or_ref="pytest tests/sync/test_idempotent_replay.py",
                )
            ],
            adaptation_points=[
                AdaptationPointSpec(
                    key="conflict_strategy",
                    description="Deterministic conflict resolution policy",
                    param_type="enum",
                    default_value="manual_review",
                    allowed_values=["manual_review", "server_wins", "client_wins"],
                    impact_scope="domain",
                ),
                AdaptationPointSpec(
                    key="max_offline_queue_size",
                    description="Maximum pending mutations buffered locally per device",
                    param_type="int",
                    default_value=250,
                    impact_scope="configuration",
                ),
            ],
            reused_capabilities=[
                "instructor-data-models",
                "unleash-client-python-container-blueprint",
            ],
            assumptions=[
                ProjectAssumption(
                    assumption_id="asm-offline-token-expiry",
                    category="security",
                    statement="Target project refreshes auth tokens safely before replaying offline queues.",
                    severity="high",
                )
            ],
            tags=["offline", "sync", "local-first", "mobile", "resilience"],
        ),
    ]


def evaluate_pattern_completeness(pattern: ProductPattern) -> PatternCompletenessCheck:
    """Verify that a pattern covers workflows, schemas, UI, permissions, APIs, and tests."""
    has_workflows = bool(pattern.workflow and pattern.workflow.states and pattern.workflow.transitions)
    has_schemas = bool(pattern.domain_model)
    has_ui = bool(pattern.ui_patterns)
    has_permissions = bool(
        pattern.permission_model
        and pattern.permission_model.roles
        and pattern.permission_model.rules
    )
    has_apis = bool(pattern.contracts)
    has_tests = bool(pattern.tests_and_evidence)
    has_adaptation_points = bool(pattern.adaptation_points)
    uses_l3 = any(cap in L3_VERIFIED_CAPABILITIES for cap in pattern.reused_capabilities)

    missing: list[str] = []
    checks = {
        "workflows": has_workflows,
        "schemas": has_schemas,
        "ui": has_ui,
        "permissions": has_permissions,
        "apis": has_apis,
        "tests": has_tests,
        "adaptation_points": has_adaptation_points,
    }
    for name, ok in checks.items():
        if not ok:
            missing.append(name)

    return PatternCompletenessCheck(
        has_workflows=has_workflows,
        has_schemas=has_schemas,
        has_ui=has_ui,
        has_permissions=has_permissions,
        has_apis=has_apis,
        has_tests=has_tests,
        has_adaptation_points=has_adaptation_points,
        uses_l3_capabilities=uses_l3,
        complete=len(missing) == 0,
        missing_dimensions=missing,
    )


def _walk_strings(obj: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Recursively collect (field_path, string_value) pairs from nested dicts/lists."""
    results: list[tuple[str, str]] = []
    if isinstance(obj, str):
        results.append((prefix, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in {"evidence_hash", "created_at", "updated_at", "verified_at"}:
                continue
            path = f"{prefix}.{k}" if prefix else str(k)
            results.extend(_walk_strings(v, path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            results.extend(_walk_strings(item, f"{prefix}[{idx}]"))
    return results


def scan_hidden_assumptions(
    pattern: ProductPattern,
    *,
    source_project_terms: list[str] | None = None,
    parameters: dict[str, Any] | None = None,
) -> HiddenAssumptionScanReport:
    """Scan a pattern (and optional adaptation parameters) for hidden project assumptions.

    Detects hardcoded source-project identifiers, URLs/internal domains, secrets/local
    filesystem paths, hardcoded tenant IDs, and undeclared integration dependencies.
    """
    terms = [t.strip() for t in (source_project_terms or []) if t and t.strip()]
    findings: list[HiddenAssumptionFinding] = []
    recommended_params: set[str] = set()

    payload = pattern.model_dump(mode="json")
    strings_to_scan = _walk_strings(payload)
    if parameters:
        strings_to_scan.extend(_walk_strings(parameters, "parameters"))

    for field_path, text in strings_to_scan:
        if not text:
            continue

        # 1. Source project identifiers / brand names
        for term in terms:
            if len(term) < 3:
                continue
            if re.search(re.escape(term), text, re.IGNORECASE):
                findings.append(
                    HiddenAssumptionFinding(
                        category=LeakageCategory.PROJECT_IDENTIFIER,
                        severity=LeakageSeverity.HIGH,
                        field_path=field_path,
                        matched_value=term,
                        explanation=(
                            f"Field '{field_path}' references source-project identifier '{term}'."
                        ),
                        remediation=(
                            "Replace hardcoded project reference with a parameterized adaptation point."
                        ),
                        blocking=True,
                    )
                )
                recommended_params.add("project_slug")

        # 2. Hardcoded URLs / internal hosts / emails
        for url_match in _URL_RE.findall(text):
            findings.append(
                HiddenAssumptionFinding(
                    category=LeakageCategory.HARDCODED_URL_OR_DOMAIN,
                    severity=LeakageSeverity.HIGH,
                    field_path=field_path,
                    matched_value=url_match,
                    explanation=f"Hardcoded URL '{url_match}' found in '{field_path}'.",
                    remediation="Parameterize service endpoints via an adaptation point or env config.",
                    blocking=True,
                )
            )
            recommended_params.add("service_base_url")

        for host_match in _INTERNAL_HOST_RE.findall(text):
            findings.append(
                HiddenAssumptionFinding(
                    category=LeakageCategory.HARDCODED_URL_OR_DOMAIN,
                    severity=LeakageSeverity.HIGH,
                    field_path=field_path,
                    matched_value=host_match,
                    explanation=f"Internal hostname '{host_match}' found in '{field_path}'.",
                    remediation="Remove internal network hostnames from reusable patterns.",
                    blocking=True,
                )
            )
            recommended_params.add("service_base_url")

        for email_match in _EMAIL_RE.findall(text):
            findings.append(
                HiddenAssumptionFinding(
                    category=LeakageCategory.HARDCODED_URL_OR_DOMAIN,
                    severity=LeakageSeverity.MEDIUM,
                    field_path=field_path,
                    matched_value=email_match,
                    explanation=f"Hardcoded email address '{email_match}' found in '{field_path}'.",
                    remediation="Expose sender/support email as an adaptation point.",
                    blocking=True,
                )
            )
            recommended_params.add("notification_sender_email")

        # 3. Hardcoded secrets or local filesystem paths
        for secret_match in _SECRET_RE.findall(text):
            findings.append(
                HiddenAssumptionFinding(
                    category=LeakageCategory.HARDCODED_SECRET_OR_ENV,
                    severity=LeakageSeverity.CRITICAL,
                    field_path=field_path,
                    matched_value=secret_match[:12] + "...",
                    explanation=f"Potential hardcoded credential detected in '{field_path}'.",
                    remediation="Move secret reference to IntegrationPointSpec.secrets_required.",
                    blocking=True,
                )
            )

        for path_match in _ENV_PATH_RE.findall(text):
            findings.append(
                HiddenAssumptionFinding(
                    category=LeakageCategory.HARDCODED_SECRET_OR_ENV,
                    severity=LeakageSeverity.HIGH,
                    field_path=field_path,
                    matched_value=path_match,
                    explanation=f"Host-specific filesystem path '{path_match}' found in '{field_path}'.",
                    remediation="Use relative or workspace-configured paths only.",
                    blocking=True,
                )
            )

        # 4. Hardcoded tenant identifiers
        for tenant_match in _HARDCODED_TENANT_RE.findall(text):
            findings.append(
                HiddenAssumptionFinding(
                    category=LeakageCategory.TENANT_ASSUMPTION,
                    severity=LeakageSeverity.HIGH,
                    field_path=field_path,
                    matched_value=tenant_match,
                    explanation=f"Hardcoded tenant identifier '{tenant_match}' found in '{field_path}'.",
                    remediation="Derive tenant_id dynamically from authenticated request context.",
                    blocking=True,
                )
            )

    # 5. Undeclared integration capability dependencies
    declared_caps = set(pattern.reused_capabilities)
    for idx, integration in enumerate(pattern.integration_points):
        if integration.capability_id not in declared_caps:
            findings.append(
                HiddenAssumptionFinding(
                    category=LeakageCategory.UNDECLARED_DEPENDENCY,
                    severity=LeakageSeverity.MEDIUM,
                    field_path=f"integration_points[{idx}].capability_id",
                    matched_value=integration.capability_id,
                    explanation=(
                        f"Integration '{integration.name}' uses capability "
                        f"'{integration.capability_id}' not declared in reused_capabilities."
                    ),
                    remediation="Add capability_id to pattern.reused_capabilities for provenance tracking.",
                    blocking=False,
                )
            )

    blocking_count = sum(1 for f in findings if f.blocking)
    warning_count = len(findings) - blocking_count
    clean = len(findings) == 0
    return HiddenAssumptionScanReport(
        pattern_id=pattern.pattern_id,
        pattern_version=pattern.version,
        source_project_terms_checked=terms,
        clean=clean,
        sanitized_ready=blocking_count == 0,
        blocking_count=blocking_count,
        warning_count=warning_count,
        findings=findings,
        recommended_adaptation_points=sorted(recommended_params),
    )


def _sanitize_nested(obj: Any, terms: list[str]) -> tuple[Any, int]:
    """Replace source-project terms, hardcoded URLs, and emails with neutral placeholders."""
    replacements = 0
    if isinstance(obj, str):
        updated = obj
        for term in terms:
            if len(term) >= 3 and re.search(re.escape(term), updated, re.IGNORECASE):
                updated, count = re.subn(
                    re.escape(term), "{project_slug}", updated, flags=re.IGNORECASE
                )
                replacements += count
        updated, url_count = _URL_RE.subn("{service_base_url}", updated)
        replacements += url_count
        updated, email_count = _EMAIL_RE.subn("{notification_sender_email}", updated)
        replacements += email_count
        return updated, replacements
    if isinstance(obj, dict):
        new_dict: dict[str, Any] = {}
        for k, v in obj.items():
            if k in {"evidence_hash", "created_at", "updated_at", "verified_at"}:
                new_dict[k] = v
                continue
            sanitized_v, count = _sanitize_nested(v, terms)
            new_dict[k] = sanitized_v
            replacements += count
        return new_dict, replacements
    if isinstance(obj, list):
        new_list: list[Any] = []
        for item in obj:
            sanitized_item, count = _sanitize_nested(item, terms)
            new_list.append(sanitized_item)
            replacements += count
        return new_list, replacements
    return obj, 0


class ProductPatternIntelligenceEngine:
    """Product-pattern intelligence engine layered on top of ENVIOR's PatternLibrary."""

    def __init__(
        self,
        *,
        library: PatternLibrary | None = None,
        seed_extended_patterns: bool = True,
    ) -> None:
        self.library = library if library is not None else PatternLibrary(seed_defaults=True)
        self._source_provenance: dict[str, list[str]] = {}
        self._adaptations: dict[str, PatternAdaptationPlan] = {}
        self._confidence_scores: dict[str, float] = {}

        if seed_extended_patterns:
            existing_ids = {p.pattern_id for p in self.library.list_patterns()}
            for pattern in _build_extended_domain_patterns():
                if pattern.pattern_id not in existing_ids:
                    self.library.register_pattern(pattern)

        for pattern in self.library.list_patterns():
            self._confidence_scores.setdefault(pattern.pattern_id, 0.80)

    def list_patterns(
        self,
        *,
        category: PatternCategory | str | None = None,
        tag: str | None = None,
        capability_id: str | None = None,
    ) -> list[ProductPattern]:
        """List registered domain patterns via the underlying PatternLibrary."""
        return self.library.list_patterns(
            category=category,
            tag=tag,
            capability_id=capability_id,
            latest_only=True,
        )

    def get_pattern(self, pattern_id: str, version: str | None = None) -> ProductPattern:
        """Retrieve a pattern by ID and optional semantic version."""
        try:
            return self.library.get_pattern(pattern_id, version=version)
        except KeyError as exc:
            raise PatternNotFoundError(str(exc)) from exc

    def scan_pattern(
        self,
        pattern_id: str,
        *,
        version: str | None = None,
        source_project_terms: list[str] | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> HiddenAssumptionScanReport:
        """Run hidden-assumption leakage scan on a registered pattern."""
        pattern = self.get_pattern(pattern_id, version=version)
        combined_terms = sorted(
            set(self._source_provenance.get(pattern_id, [])) | set(source_project_terms or [])
        )
        return scan_hidden_assumptions(
            pattern,
            source_project_terms=combined_terms,
            parameters=parameters,
        )

    def extract_pattern_from_project(
        self,
        request: ExtractPatternRequest,
    ) -> ExtractPatternResult:
        """Extract, sanitize, validate, and register a reusable domain pattern from a project."""
        forbidden_terms = sorted(
            {
                t.strip()
                for t in [
                    request.source_project_id,
                    request.source_project_name,
                    *request.source_forbidden_terms,
                ]
                if t and t.strip()
            }
        )

        # Ensure all integration capabilities are declared in reused_capabilities
        reused_caps = list(
            dict.fromkeys(
                [
                    *request.reused_capabilities,
                    *(ip.capability_id for ip in request.integration_points),
                ]
            )
        )

        raw_pattern = ProductPattern(
            pattern_id=request.pattern_id,
            name=request.name,
            version=request.version,
            category=request.category,
            summary=request.summary,
            domain_model=request.domain_model,
            user_journeys=request.user_journeys,
            contracts=request.contracts,
            ui_patterns=request.ui_patterns,
            permission_model=request.permission_model,
            workflow=request.workflow,
            integration_points=request.integration_points,
            tests_and_evidence=request.tests_and_evidence,
            adaptation_points=request.adaptation_points,
            reused_capabilities=reused_caps,
            assumptions=request.assumptions,
            tags=request.tags,
        )

        sanitized_replacements = 0
        candidate = raw_pattern
        if request.auto_sanitize:
            raw_dict = raw_pattern.model_dump(mode="python")
            # Preserve pattern_id and version verbatim; sanitize the remaining fields
            sanitized_dict, sanitized_replacements = _sanitize_nested(raw_dict, forbidden_terms)
            sanitized_dict["pattern_id"] = raw_pattern.pattern_id
            sanitized_dict["version"] = raw_pattern.version
            candidate = ProductPattern.model_validate(sanitized_dict)

            # Ensure recommended adaptation points exist when placeholders were introduced
            existing_keys = {ap.key for ap in candidate.adaptation_points}
            if sanitized_replacements > 0 and "project_slug" not in existing_keys:
                candidate.adaptation_points.append(
                    AdaptationPointSpec(
                        key="project_slug",
                        description="Target project identifier replacing source-project references",
                        param_type="str",
                        default_value="target-project",
                        impact_scope="configuration",
                    )
                )

        completeness = evaluate_pattern_completeness(candidate)
        leakage_scan = scan_hidden_assumptions(candidate, source_project_terms=forbidden_terms)

        if not leakage_scan.sanitized_ready:
            raise PatternIsolationError(
                f"Pattern '{candidate.pattern_id}' failed hidden-assumption leakage gate with "
                f"{leakage_scan.blocking_count} blocking finding(s)."
            )

        try:
            stored = self.library.register_pattern(candidate)
        except ValueError as exc:
            raise PatternConflictError(str(exc)) from exc

        self._source_provenance[stored.pattern_id] = forbidden_terms
        self._confidence_scores[stored.pattern_id] = 0.80 if completeness.complete else 0.65

        return ExtractPatternResult(
            pattern=stored,
            completeness=completeness,
            leakage_scan=leakage_scan,
            sanitized_replacements=sanitized_replacements,
            registered=True,
        )

    def recommend_patterns(
        self,
        request: PatternRecommendationRequest,
    ) -> list[PatternRecommendation]:
        """Recommend and rank verified domain patterns for a target project profile."""
        kw_tokens = {k.strip().lower() for k in request.domain_keywords if k.strip()}
        wf_tokens = {w.strip().lower() for w in request.required_workflows if w.strip()}
        ent_tokens = {e.strip().lower() for e in request.required_entities if e.strip()}
        comp_tokens = {c.strip().lower() for c in request.compliance_tags if c.strip()}
        cap_tokens = {c.strip().lower() for c in request.preferred_capabilities if c.strip()}

        recommendations: list[PatternRecommendation] = []
        for pattern in self.library.list_patterns(latest_only=True):
            searchable_text = " ".join(
                [
                    pattern.pattern_id,
                    pattern.name,
                    pattern.summary,
                    pattern.category.value,
                    " ".join(pattern.tags),
                    pattern.workflow.name,
                    " ".join(pattern.workflow.states),
                    " ".join(e.name for e in pattern.domain_model),
                ]
            ).lower()

            matched_signals: list[str] = []
            score = 0.0
            total_weight = 0.0

            if kw_tokens:
                total_weight += 0.35
                hits = [
                    k
                    for k in sorted(kw_tokens)
                    if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", searchable_text)
                ]
                score += 0.35 * (len(hits) / len(kw_tokens))
                matched_signals.extend(f"keyword:{h}" for h in hits)

            if wf_tokens:
                total_weight += 0.20
                wf_text = (
                    pattern.workflow.name + " " + " ".join(pattern.workflow.states)
                ).lower()
                hits = [w for w in sorted(wf_tokens) if w in wf_text or w in searchable_text]
                score += 0.20 * (len(hits) / len(wf_tokens))
                matched_signals.extend(f"workflow:{h}" for h in hits)

            if ent_tokens:
                total_weight += 0.15
                ent_text = " ".join(e.name for e in pattern.domain_model).lower()
                hits = [e for e in sorted(ent_tokens) if e in ent_text or e in searchable_text]
                score += 0.15 * (len(hits) / len(ent_tokens))
                matched_signals.extend(f"entity:{h}" for h in hits)

            if comp_tokens:
                total_weight += 0.15
                hits = [c for c in sorted(comp_tokens) if c in searchable_text]
                score += 0.15 * (len(hits) / len(comp_tokens))
                matched_signals.extend(f"compliance:{h}" for h in hits)

            if cap_tokens:
                total_weight += 0.15
                pat_caps = {c.lower() for c in pattern.reused_capabilities}
                hits = [c for c in sorted(cap_tokens) if c in pat_caps]
                score += 0.15 * (len(hits) / len(cap_tokens))
                matched_signals.extend(f"capability:{h}" for h in hits)

            relevance = round(score / total_weight, 4) if total_weight > 0 else 0.5
            reused_l3 = [c for c in pattern.reused_capabilities if c in L3_VERIFIED_CAPABILITIES]
            gaps: list[str] = []
            if not reused_l3:
                gaps.append("No L3-verified ENVIOR capability bound")
            if comp_tokens and not any(s.startswith("compliance:") for s in matched_signals):
                gaps.append("Requested compliance tags require explicit project verification")

            recommendations.append(
                PatternRecommendation(
                    pattern_id=pattern.pattern_id,
                    pattern_name=pattern.name,
                    version=pattern.version,
                    category=pattern.category,
                    relevance_score=relevance,
                    confidence_score=round(
                        self._confidence_scores.get(pattern.pattern_id, 0.80), 4
                    ),
                    matched_signals=matched_signals,
                    reused_l3_capabilities=reused_l3,
                    required_adaptation_keys=[ap.key for ap in pattern.adaptation_points],
                    compatibility_gaps=gaps,
                )
            )

        recommendations.sort(
            key=lambda r: (r.relevance_score, r.confidence_score, r.pattern_id),
            reverse=True,
        )
        return recommendations[: request.top_k]

    def adapt_pattern_to_project(
        self,
        pattern_id: str,
        request: AdaptPatternRequest,
    ) -> PatternAdaptationPlan:
        """Adapt a verified pattern to a different target project with zero hidden leakage.

        Always starts unverified (``production_ready=False``) and requires mandatory
        target-project verification before production readiness.
        """
        pattern = self.get_pattern(pattern_id, version=request.version)
        blocked_terms = sorted(
            set(self._source_provenance.get(pattern_id, []))
            | set(request.source_project_terms_to_block)
        )
        # Never block the target project's own ID/name when checking for source-project leakage
        target_terms_lower = {
            request.target_project_id.strip().lower(),
            request.target_project_name.strip().lower(),
        }
        effective_blocked_terms = [
            t for t in blocked_terms if t.strip().lower() not in target_terms_lower
        ]

        leakage_scan = scan_hidden_assumptions(
            pattern,
            source_project_terms=effective_blocked_terms,
            parameters=request.parameters,
        )
        if request.strict_isolation and not leakage_scan.sanitized_ready:
            raise PatternIsolationError(
                f"Cannot adapt pattern '{pattern_id}' to '{request.target_project_id}': "
                f"{leakage_scan.blocking_count} hidden project assumption(s) detected."
            )

        try:
            instantiation = self.library.instantiate_pattern(
                pattern_id=pattern.pattern_id,
                project_id=request.target_project_id,
                project_name=request.target_project_name,
                parameters=request.parameters,
                version=pattern.version,
                project_context=request.target_context,
                synthesize_blueprint=request.synthesize_blueprint,
            )
        except ValueError as exc:
            raise PatternIntelligenceError(str(exc)) from exc

        checklist = [
            AdaptedVerificationChecklistItem(
                check_id=t.test_id,
                kind=t.kind,
                description=t.description,
                mandatory=True,
                satisfied=False,
            )
            for t in pattern.tests_and_evidence
        ]
        # Guarantee at least one security check in the target project checklist
        if not any(item.kind == "security" for item in checklist):
            checklist.append(
                AdaptedVerificationChecklistItem(
                    check_id=f"{pattern.pattern_id}-target-security-check",
                    kind="security",
                    description="Verify tenant isolation and permission rules in target project.",
                    mandatory=True,
                    satisfied=False,
                )
            )

        plan = PatternAdaptationPlan(
            instantiation_id=instantiation.instantiation_id,
            pattern_id=pattern.pattern_id,
            pattern_version=pattern.version,
            target_project_id=instantiation.project_id,
            target_project_name=instantiation.project_name,
            resolved_parameters=instantiation.parameters,
            reused_l3_capabilities=[
                c for c in pattern.reused_capabilities if c in L3_VERIFIED_CAPABILITIES
            ],
            adapted_entities=[e.name for e in pattern.domain_model],
            adapted_workflows=[pattern.workflow.name],
            adapted_ui_views=[u.name for u in pattern.ui_patterns],
            adapted_api_paths=[c.path_or_channel for c in pattern.contracts],
            adapted_roles=list(pattern.permission_model.roles),
            leakage_scan=leakage_scan,
            assumptions_to_verify=instantiation.resolved_assumptions,
            verification_checklist=checklist,
            mandatory_verification_required=True,
            verification_status=instantiation.verification_status,
            production_ready=False,
            readiness_blockers=list(instantiation.readiness_blockers),
            blueprint_id=instantiation.blueprint_id,
        )
        self._adaptations[plan.adaptation_id] = plan
        return plan.model_copy(deep=True)

    def get_adaptation(self, adaptation_id: str) -> PatternAdaptationPlan:
        """Retrieve a recorded cross-project pattern adaptation plan."""
        plan = self._adaptations.get(adaptation_id)
        if plan is None:
            raise PatternNotFoundError(f"Pattern adaptation {adaptation_id!r} not found.")
        return plan.model_copy(deep=True)

    def verify_adapted_pattern(
        self,
        adaptation_id: str,
        request: VerifyAdaptationRequest,
    ) -> PatternAdaptationPlan:
        """Verify an adapted pattern using mandatory target-project-specific evidence."""
        plan = self._adaptations.get(adaptation_id)
        if plan is None:
            raise PatternNotFoundError(f"Pattern adaptation {adaptation_id!r} not found.")

        if request.target_project_id.strip() != plan.target_project_id:
            raise PatternVerificationError(
                f"Verification target_project_id {request.target_project_id!r} does not match "
                f"adaptation target project {plan.target_project_id!r}."
            )

        if (
            request.evidence_project_id is not None
            and request.evidence_project_id.strip() != plan.target_project_id
        ):
            raise PatternVerificationError(
                f"Cross-project evidence rejected: evidence from project "
                f"{request.evidence_project_id!r} cannot verify target project "
                f"{plan.target_project_id!r}; project-specific verification is mandatory."
            )

        try:
            instantiation = self.library.record_project_verification(
                instantiation_id=plan.instantiation_id,
                evidence=request.evidence,
                verified_assumptions=request.verified_assumptions,
            )
        except ValueError as exc:
            raise PatternVerificationError(str(exc)) from exc

        # Evaluate checklist coverage (each required kind must have a passing test with evidence hash)
        passing_kinds = {
            e.kind for e in request.evidence if e.passed and bool(e.evidence_hash.strip())
        }
        passing_ids = {
            e.test_id for e in request.evidence if e.passed and bool(e.evidence_hash.strip())
        }
        checklist_blockers: list[str] = []
        for item in plan.verification_checklist:
            item.satisfied = (item.check_id in passing_ids) or (item.kind in passing_kinds)
            if item.mandatory and not item.satisfied:
                checklist_blockers.append(
                    f"Missing passing project-specific '{item.kind}' verification evidence for "
                    f"checklist item '{item.check_id}'."
                )

        combined_blockers = list(dict.fromkeys([*instantiation.readiness_blockers, *checklist_blockers]))
        plan.readiness_blockers = combined_blockers

        if instantiation.verification_status == VerificationStatus.FAILED:
            plan.verification_status = VerificationStatus.FAILED
            plan.production_ready = False
            plan.verified_at = None
            current = self._confidence_scores.get(plan.pattern_id, 0.80)
            self._confidence_scores[plan.pattern_id] = round(max(0.30, current - 0.05), 4)
        elif not combined_blockers and instantiation.production_ready:
            plan.verification_status = VerificationStatus.PROJECT_VERIFIED
            plan.production_ready = True
            plan.verified_at = datetime.now(UTC)
            current = self._confidence_scores.get(plan.pattern_id, 0.80)
            self._confidence_scores[plan.pattern_id] = round(min(0.99, current + 0.03), 4)
        else:
            plan.verification_status = VerificationStatus.UNVERIFIED
            plan.production_ready = False
            plan.verified_at = None

        return plan.model_copy(deep=True)

    def get_intelligence_report(self) -> ProductPatternIntelligenceReport:
        """Compute aggregate intelligence metrics across all verified domain patterns."""
        patterns = self.library.list_patterns(latest_only=True)
        entries: list[PatternIntelligenceEntry] = []
        all_l3: set[str] = set()
        all_target_projects: set[str] = set()

        for pattern in patterns:
            completeness = evaluate_pattern_completeness(pattern)
            scan = self.scan_pattern(pattern.pattern_id, version=pattern.version)
            matching = [
                a for a in self._adaptations.values() if a.pattern_id == pattern.pattern_id
            ]
            target_projects = {a.target_project_id for a in matching}
            all_target_projects.update(target_projects)

            l3_caps = sorted(
                c for c in pattern.reused_capabilities if c in L3_VERIFIED_CAPABILITIES
            )
            all_l3.update(l3_caps)

            entries.append(
                PatternIntelligenceEntry(
                    pattern_id=pattern.pattern_id,
                    name=pattern.name,
                    latest_version=pattern.version,
                    category=pattern.category,
                    completeness_ok=completeness.complete,
                    leakage_clean=scan.sanitized_ready,
                    l3_capabilities=l3_caps,
                    total_adaptations=len(matching),
                    distinct_target_projects=len(target_projects),
                    verified_adaptations=sum(
                        1
                        for a in matching
                        if a.verification_status == VerificationStatus.PROJECT_VERIFIED
                    ),
                    failed_adaptations=sum(
                        1 for a in matching if a.verification_status == VerificationStatus.FAILED
                    ),
                    confidence_score=round(
                        self._confidence_scores.get(pattern.pattern_id, 0.80), 4
                    ),
                )
            )

        return ProductPatternIntelligenceReport(
            total_patterns=len(entries),
            complete_patterns=sum(1 for e in entries if e.completeness_ok),
            leakage_clean_patterns=sum(1 for e in entries if e.leakage_clean),
            total_adaptations=len(self._adaptations),
            verified_adaptations=sum(
                1
                for a in self._adaptations.values()
                if a.verification_status == VerificationStatus.PROJECT_VERIFIED
            ),
            distinct_target_projects=len(all_target_projects),
            l3_capabilities_reused=sorted(all_l3),
            entries=entries,
        )


_DEFAULT_ENGINE = ProductPatternIntelligenceEngine()


def get_product_pattern_intelligence_engine() -> ProductPatternIntelligenceEngine:
    """Return the active in-process ProductPatternIntelligenceEngine."""
    return _DEFAULT_ENGINE


def reset_product_pattern_intelligence_engine() -> ProductPatternIntelligenceEngine:
    """Reset the in-process ProductPatternIntelligenceEngine (used in tests)."""
    global _DEFAULT_ENGINE
    _DEFAULT_ENGINE = ProductPatternIntelligenceEngine()
    return _DEFAULT_ENGINE
