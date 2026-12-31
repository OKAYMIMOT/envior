"""UI-09 — Interactive Architecture Blueprint service, overlays, diffing, export, and HTML renderer.

Reuses ENVIOR's 8 L3-verified capabilities from ``packages.foundry_ui.architecture_sandbox``
and ``ComponentDataFlowDiagram`` from ``packages.common_models.architecture_options`` so
the Blueprint workspace never duplicates capability metadata or architecture graphs.
"""

from __future__ import annotations

import copy
import html
import json
from datetime import UTC, datetime
from typing import Any

from packages.common_models.architecture_options import ComponentDataFlowDiagram
from packages.common_models.ux_blueprint import (
    UNKNOWN_VALUE,
    BlueprintChangeEntry,
    BlueprintDependencyHighlight,
    BlueprintDiff,
    BlueprintDocument,
    BlueprintEdge,
    BlueprintExportFormat,
    BlueprintExportResult,
    BlueprintNode,
    BlueprintNodeType,
    BlueprintOverlayAnnotation,
    BlueprintOverlayKind,
    BlueprintOverlayReport,
    BlueprintSourceType,
    BlueprintSubsystemSummary,
    BlueprintTableRow,
    BlueprintVerificationState,
    EdgeDirection,
)
from packages.foundry_ui.architecture_sandbox import L3_VERIFIED_CAPABILITIES

# Canonical pinned commits/versions for the 8 L3-verified ENVIOR capabilities.
L3_CAPABILITY_PROVENANCE: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "pinned_version_or_commit": "instructor@1.7.0#a9f3c1e",
        "source_reference": "catalog/instructor/Dockerfile",
    },
    "instructor-data-models": {
        "pinned_version_or_commit": "instructor@1.7.0#a9f3c1e",
        "source_reference": "catalog/instructor/models/schemas.py",
    },
    "instructor-api-subsystem": {
        "pinned_version_or_commit": "instructor@1.7.0#a9f3c1e",
        "source_reference": "catalog/instructor/api/routes.py",
    },
    "resend-python-container-blueprint": {
        "pinned_version_or_commit": "resend-python@2.5.1#7b4d92a",
        "source_reference": "catalog/resend-python/worker.py",
    },
    "openai-swarm-data-models": {
        "pinned_version_or_commit": "openai-swarm@0.1.0#c4e821f",
        "source_reference": "catalog/openai-swarm/models/agent_models.py",
    },
    "qdrant-client-data-models": {
        "pinned_version_or_commit": "qdrant-client@1.12.1#51a0bc9",
        "source_reference": "catalog/qdrant-client/models/vector_models.py",
    },
    "unleash-client-python-container-blueprint": {
        "pinned_version_or_commit": "unleash-client-python@5.12.0#3d88e2b",
        "source_reference": "catalog/unleash-client-python/flags.py",
    },
    "stripe-python-api-subsystem": {
        "pinned_version_or_commit": "stripe-python@11.3.0#9f21d04",
        "source_reference": "catalog/stripe-python/api/billing.py",
    },
}

_SUBSYSTEM_LABELS: dict[str, str] = {
    "experience": "Experience & Clients",
    "security": "Auth & Secrets Boundaries",
    "application": "Backend & AI Services",
    "data": "Data Stores & Schemas",
    "integrations": "Events & External Integrations",
    "runtime": "Runtime, Flags & Observability",
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _compute_subsystems(
    nodes: list[BlueprintNode],
    collapsed_subsystems: list[str],
) -> list[BlueprintSubsystemSummary]:
    grouped: dict[str, list[str]] = {}
    for node in nodes:
        grouped.setdefault(node.subsystem, []).append(node.id)
    collapsed_set = set(collapsed_subsystems)
    return [
        BlueprintSubsystemSummary(
            subsystem_id=sub_id,
            label=_SUBSYSTEM_LABELS.get(sub_id, sub_id.replace("_", " ").title()),
            node_ids=node_ids,
            node_count=len(node_ids),
            collapsed=sub_id in collapsed_set,
        )
        for sub_id, node_ids in sorted(grouped.items())
    ]


def _default_nodes_and_edges(project_id: str) -> tuple[list[BlueprintNode], list[BlueprintEdge]]:
    """Build a canonical Project Blueprint reusing all 8 L3-verified ENVIOR capabilities."""
    ts = _utcnow()

    def _prov(cap_id: str) -> tuple[str, str]:
        meta = L3_CAPABILITY_PROVENANCE[cap_id]
        return meta["source_reference"], meta["pinned_version_or_commit"]

    inst_api_ref, inst_api_pin = _prov("instructor-api-subsystem")
    inst_dm_ref, inst_dm_pin = _prov("instructor-data-models")
    inst_ctr_ref, inst_ctr_pin = _prov("instructor-container-blueprint")
    resend_ref, resend_pin = _prov("resend-python-container-blueprint")
    swarm_ref, swarm_pin = _prov("openai-swarm-data-models")
    qdrant_ref, qdrant_pin = _prov("qdrant-client-data-models")
    unleash_ref, unleash_pin = _prov("unleash-client-python-container-blueprint")
    stripe_ref, stripe_pin = _prov("stripe-python-api-subsystem")

    nodes = [
        BlueprintNode(
            id="ui-workspace",
            type=BlueprintNodeType.FRONTEND_SURFACE,
            name="Workspace Web Surface",
            subsystem="experience",
            description="Interactive client UI for Guided, Builder, and Expert modes.",
            responsibility="Render project views, graph/table blueprint, and contextual inspector.",
            interfaces=["HTTPS /ui/blueprint", "REST /api/v1/ux/blueprint"],
            dependencies=["auth-rbac-boundary", "api-instructor-service"],
            data_ownership="Client view state only (no authoritative persistence)",
            security_classification="public-client",
            source_type=BlueprintSourceType.GENERATED,
            source_reference="apps/dashboard/src/components/BlueprintView.tsx",
            pinned_version_or_commit=UNKNOWN_VALUE,
            requirements=["REQ-UI-09-01", "REQ-UI-09-02"],
            tests=["tests/unit/test_ui09_blueprint.py"],
            maturity="L2",
            verification_state=BlueprintVerificationState.NOT_RUN,
            risks=["Client state drift if API revision polling lags"],
            alternatives=["Server-rendered HTML fallback (/ui/blueprint/{project_id})"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary=f"Seeded frontend surface for {project_id}",
                )
            ],
        ),
        BlueprintNode(
            id="auth-rbac-boundary",
            type=BlueprintNodeType.AUTH_BOUNDARY,
            name="Auth & RBAC Boundary",
            subsystem="security",
            description="Server-enforced authentication and role-based permission boundary.",
            responsibility="Validate bearer tokens and enforce server-side RBAC permissions.",
            interfaces=["Middleware require_permission()", "JWT/Session Verification"],
            dependencies=["secrets-vault-boundary"],
            data_ownership="Identity claims and permission policy evaluation",
            security_classification="restricted-auth",
            source_type=BlueprintSourceType.GENERATED,
            source_reference="apps/control-plane/app/auth.py",
            pinned_version_or_commit=UNKNOWN_VALUE,
            requirements=["REQ-SEC-01"],
            tests=["tests/unit/test_rbac_enforcement.py"],
            maturity="L3",
            verification_state=BlueprintVerificationState.PASS,
            risks=["Misconfigured dev auth mode in production"],
            alternatives=["External OIDC gateway"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Established server-enforced auth boundary",
                )
            ],
        ),
        BlueprintNode(
            id="secrets-vault-boundary",
            type=BlueprintNodeType.SECRETS_BOUNDARY,
            name="Secrets & Sensitive Data Boundary",
            subsystem="security",
            description="Isolated secret management and redaction boundary.",
            responsibility="Store API keys, redact secrets from logs/telemetry, enforce KMS policy.",
            interfaces=["Env/Vault Secret Provider", "Redaction Filter"],
            dependencies=[],
            data_ownership="API credentials, webhook signing secrets, encryption keys",
            security_classification="confidential-secrets",
            source_type=BlueprintSourceType.GENERATED,
            source_reference="packages/common_models/identity_access.py",
            pinned_version_or_commit=UNKNOWN_VALUE,
            requirements=["REQ-SEC-02"],
            tests=[],
            maturity="L2",
            verification_state=BlueprintVerificationState.NOT_RUN,
            risks=["Unverified secret rotation cadence"],
            alternatives=["AWS Secrets Manager sidecar"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Registered secrets boundary",
                )
            ],
        ),
        BlueprintNode(
            id="api-instructor-service",
            type=BlueprintNodeType.BACKEND_SERVICE,
            name=L3_VERIFIED_CAPABILITIES["instructor-api-subsystem"]["name"],
            subsystem="application",
            description="Structured LLM extraction and API orchestration subsystem.",
            responsibility="Expose typed API endpoints backed by schema-validated extraction.",
            interfaces=["api.extraction", "api.structured_llm"],
            dependencies=[
                "data-instructor-models",
                "ai-swarm-orchestrator",
                "runtime-unleash-flags",
            ],
            data_ownership="Extraction request/response envelopes",
            security_classification="internal-confidential",
            source_type=BlueprintSourceType.REUSED,
            source_reference=inst_api_ref,
            pinned_version_or_commit=inst_api_pin,
            requirements=["REQ-API-01", "REQ-UI-09-01"],
            tests=["catalog/instructor/tests/test_api_subsystem.py"],
            maturity="L3",
            verification_state=BlueprintVerificationState.PASS,
            risks=[],
            alternatives=["Custom FastAPI extraction controller"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Reused L3 capability instructor-api-subsystem",
                )
            ],
        ),
        BlueprintNode(
            id="ai-swarm-orchestrator",
            type=BlueprintNodeType.AI_MODEL_PROVIDER,
            name=L3_VERIFIED_CAPABILITIES["openai-swarm-data-models"]["name"],
            subsystem="application",
            description="Typed multi-agent handoff and context data contracts.",
            responsibility="Standardize agent tool interfaces, handoff payloads, and context schemas.",
            interfaces=["agent.handoff_schema", "agent.context_models"],
            dependencies=["data-qdrant-vectors", "secrets-vault-boundary"],
            data_ownership="Agent session context and handoff state",
            security_classification="internal-ai",
            source_type=BlueprintSourceType.REUSED,
            source_reference=swarm_ref,
            pinned_version_or_commit=swarm_pin,
            requirements=["REQ-AI-01"],
            tests=["catalog/openai-swarm/tests/test_agent_models.py"],
            maturity="L3",
            verification_state=BlueprintVerificationState.PASS,
            risks=["Upstream model latency variance"],
            alternatives=["Direct single-agent prompt runner"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Reused L3 capability openai-swarm-data-models",
                )
            ],
        ),
        BlueprintNode(
            id="data-instructor-models",
            type=BlueprintNodeType.DATA_STORE,
            name=L3_VERIFIED_CAPABILITIES["instructor-data-models"]["name"],
            subsystem="data",
            description="Canonical Pydantic data schemas and validation rules.",
            responsibility="Validate domain entities, migrations, and structured model outputs.",
            interfaces=["schema.validation", "structured.output"],
            dependencies=[],
            data_ownership="Canonical project and structured extraction schemas",
            security_classification="internal-data",
            source_type=BlueprintSourceType.REUSED,
            source_reference=inst_dm_ref,
            pinned_version_or_commit=inst_dm_pin,
            requirements=["REQ-DATA-01"],
            tests=["catalog/instructor/tests/test_schemas.py"],
            maturity="L3",
            verification_state=BlueprintVerificationState.PASS,
            risks=[],
            alternatives=["Hand-written dataclass validators"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Reused L3 capability instructor-data-models",
                )
            ],
        ),
        BlueprintNode(
            id="data-qdrant-vectors",
            type=BlueprintNodeType.DATA_STORE,
            name=L3_VERIFIED_CAPABILITIES["qdrant-client-data-models"]["name"],
            subsystem="data",
            description="Vector collection schemas and semantic search models.",
            responsibility="Store and query vector embeddings with strict tenant payload filtering.",
            interfaces=["vector.schema", "vector.search_models"],
            dependencies=[],
            data_ownership="Semantic index embeddings and retrieval payloads",
            security_classification="internal-data",
            source_type=BlueprintSourceType.REUSED,
            source_reference=qdrant_ref,
            pinned_version_or_commit=qdrant_pin,
            requirements=["REQ-DATA-02"],
            tests=["catalog/qdrant-client/tests/test_vector_models.py"],
            maturity="L3",
            verification_state=BlueprintVerificationState.PASS,
            risks=["Embedding model drift across re-indexing runs"],
            alternatives=["pgvector SQL extension"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Reused L3 capability qdrant-client-data-models",
                )
            ],
        ),
        BlueprintNode(
            id="event-resend-worker",
            type=BlueprintNodeType.API_EVENT_FLOW,
            name=L3_VERIFIED_CAPABILITIES["resend-python-container-blueprint"]["name"],
            subsystem="integrations",
            description="Asynchronous transactional email event worker container.",
            responsibility="Consume notification events and deliver transactional emails.",
            interfaces=["container.email_worker", "email.delivery"],
            dependencies=["secrets-vault-boundary"],
            data_ownership="Outbound notification delivery receipts",
            security_classification="pii-outbound",
            source_type=BlueprintSourceType.REUSED,
            source_reference=resend_ref,
            pinned_version_or_commit=resend_pin,
            requirements=["REQ-INT-01"],
            tests=["catalog/resend-python/tests/test_worker.py"],
            maturity="L3",
            verification_state=BlueprintVerificationState.PASS,
            risks=["Provider rate limits during notification bursts"],
            alternatives=["AWS SES queue worker"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Reused L3 capability resend-python-container-blueprint",
                )
            ],
        ),
        BlueprintNode(
            id="ext-stripe-billing",
            type=BlueprintNodeType.EXTERNAL_INTEGRATION,
            name=L3_VERIFIED_CAPABILITIES["stripe-python-api-subsystem"]["name"],
            subsystem="integrations",
            description="External billing API and webhook verification integration.",
            responsibility="Manage subscriptions, invoices, and verified Stripe webhooks.",
            interfaces=["billing.api", "billing.webhooks"],
            dependencies=["secrets-vault-boundary"],
            data_ownership="Billing customer IDs and webhook event audit log",
            security_classification="pci-sensitive",
            source_type=BlueprintSourceType.REUSED,
            source_reference=stripe_ref,
            pinned_version_or_commit=stripe_pin,
            requirements=["REQ-BILL-01"],
            tests=["catalog/stripe-python/tests/test_billing.py"],
            maturity="L3",
            verification_state=BlueprintVerificationState.PASS,
            risks=["Webhook replay if signing secret check is bypassed"],
            alternatives=["Manual invoice export"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Reused L3 capability stripe-python-api-subsystem",
                )
            ],
        ),
        BlueprintNode(
            id="runtime-instructor-container",
            type=BlueprintNodeType.RUNTIME_DEPLOYMENT,
            name=L3_VERIFIED_CAPABILITIES["instructor-container-blueprint"]["name"],
            subsystem="runtime",
            description="Hardened container runtime blueprint for backend workloads.",
            responsibility="Package non-root container image, health checks, and compose wiring.",
            interfaces=["container.runtime", "llm.structured_runtime"],
            dependencies=["api-instructor-service"],
            data_ownership="Immutable container runtime configuration",
            security_classification="infra-runtime",
            source_type=BlueprintSourceType.REUSED,
            source_reference=inst_ctr_ref,
            pinned_version_or_commit=inst_ctr_pin,
            requirements=["REQ-OPS-01"],
            tests=["catalog/instructor/tests/test_container.py"],
            maturity="L3",
            verification_state=BlueprintVerificationState.PASS,
            risks=[],
            alternatives=["Serverless Lambda container"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Reused L3 capability instructor-container-blueprint",
                )
            ],
        ),
        BlueprintNode(
            id="runtime-unleash-flags",
            type=BlueprintNodeType.RUNTIME_DEPLOYMENT,
            name=L3_VERIFIED_CAPABILITIES["unleash-client-python-container-blueprint"]["name"],
            subsystem="runtime",
            description="Feature flag container blueprint for safe incremental rollouts.",
            responsibility="Evaluate reversible feature toggles for UI and backend migrations.",
            interfaces=["feature.flags", "container.feature_toggle"],
            dependencies=[],
            data_ownership="Feature flag evaluation state and rollout policies",
            security_classification="internal-config",
            source_type=BlueprintSourceType.REUSED,
            source_reference=unleash_ref,
            pinned_version_or_commit=unleash_pin,
            requirements=["REQ-OPS-02"],
            tests=["catalog/unleash-client-python/tests/test_flags.py"],
            maturity="L3",
            verification_state=BlueprintVerificationState.PASS,
            risks=[],
            alternatives=["Static environment variable flags"],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Reused L3 capability unleash-client-python-container-blueprint",
                )
            ],
        ),
        BlueprintNode(
            id="obs-verification-pipeline",
            type=BlueprintNodeType.OBSERVABILITY_TEST,
            name="Observability & Verification Pipeline",
            subsystem="runtime",
            description="Independent test runner, trace collector, and gate evidence verifier.",
            responsibility="Execute pytest/browser/security gates and record immutable evidence.",
            interfaces=["REST /api/v1/verification-center", "OTLP Traces"],
            dependencies=["api-instructor-service", "runtime-instructor-container"],
            data_ownership="Verification gate verdicts, logs, and telemetry spans",
            security_classification="internal-audit",
            source_type=BlueprintSourceType.GENERATED,
            source_reference="packages/foundry_ui/verification_center.py",
            pinned_version_or_commit=UNKNOWN_VALUE,
            requirements=["REQ-VER-01"],
            tests=["tests/unit/test_ui09_blueprint.py"],
            maturity="L2",
            verification_state=BlueprintVerificationState.NOT_RUN,
            risks=["Incomplete end-to-end browser coverage until UI-23"],
            alternatives=[],
            change_history=[
                BlueprintChangeEntry(
                    revision=1,
                    timestamp=ts,
                    actor="envior-blueprint",
                    summary="Registered observability and verification pipeline",
                )
            ],
        ),
    ]

    edges = [
        BlueprintEdge(
            id="edge-ui-auth",
            source_id="ui-workspace",
            target_id="auth-rbac-boundary",
            relationship_type="authenticates_via",
            direction=EdgeDirection.BIDIRECTIONAL,
            protocol_or_contract="HTTPS/TLS 1.3 + Bearer Token",
            data_classification="auth-credentials",
            failure_behavior="fail_closed_401",
            verification_state=BlueprintVerificationState.PASS,
        ),
        BlueprintEdge(
            id="edge-ui-api",
            source_id="ui-workspace",
            target_id="api-instructor-service",
            relationship_type="invokes_api",
            direction=EdgeDirection.BIDIRECTIONAL,
            protocol_or_contract="REST JSON /api/v1",
            data_classification="internal-confidential",
            failure_behavior="retry_backoff_with_error_banner",
            verification_state=BlueprintVerificationState.NOT_RUN,
        ),
        BlueprintEdge(
            id="edge-auth-secrets",
            source_id="auth-rbac-boundary",
            target_id="secrets-vault-boundary",
            relationship_type="reads_signing_key",
            direction=EdgeDirection.UNIDIRECTIONAL,
            protocol_or_contract="Internal Secret Provider API",
            data_classification="confidential-secrets",
            failure_behavior="fail_closed_503",
            verification_state=BlueprintVerificationState.NOT_RUN,
        ),
        BlueprintEdge(
            id="edge-api-models",
            source_id="api-instructor-service",
            target_id="data-instructor-models",
            relationship_type="validates_with",
            direction=EdgeDirection.UNIDIRECTIONAL,
            protocol_or_contract="Pydantic v2 Schema Contract",
            data_classification="internal-data",
            failure_behavior="reject_422_validation_error",
            verification_state=BlueprintVerificationState.PASS,
        ),
        BlueprintEdge(
            id="edge-api-swarm",
            source_id="api-instructor-service",
            target_id="ai-swarm-orchestrator",
            relationship_type="dispatches_agent_task",
            direction=EdgeDirection.BIDIRECTIONAL,
            protocol_or_contract="Swarm Handoff Contract",
            data_classification="internal-ai",
            failure_behavior="fallback_and_record_blocker",
            verification_state=BlueprintVerificationState.PASS,
        ),
        BlueprintEdge(
            id="edge-api-flags",
            source_id="api-instructor-service",
            target_id="runtime-unleash-flags",
            relationship_type="evaluates_toggle",
            direction=EdgeDirection.UNIDIRECTIONAL,
            protocol_or_contract="Unleash HTTP Polling / Local Cache",
            data_classification="internal-config",
            failure_behavior="safe_default_off",
            verification_state=BlueprintVerificationState.PASS,
        ),
        BlueprintEdge(
            id="edge-swarm-qdrant",
            source_id="ai-swarm-orchestrator",
            target_id="data-qdrant-vectors",
            relationship_type="queries_embeddings",
            direction=EdgeDirection.BIDIRECTIONAL,
            protocol_or_contract="gRPC / Qdrant REST",
            data_classification="internal-data",
            failure_behavior="degrade_without_vector_context",
            verification_state=BlueprintVerificationState.PASS,
        ),
        BlueprintEdge(
            id="edge-api-resend",
            source_id="api-instructor-service",
            target_id="event-resend-worker",
            relationship_type="publishes_notification_event",
            direction=EdgeDirection.UNIDIRECTIONAL,
            protocol_or_contract="Async Event Queue / JSON",
            data_classification="pii-outbound",
            failure_behavior="dead_letter_queue_retry",
            verification_state=BlueprintVerificationState.PASS,
        ),
        BlueprintEdge(
            id="edge-api-stripe",
            source_id="api-instructor-service",
            target_id="ext-stripe-billing",
            relationship_type="syncs_billing",
            direction=EdgeDirection.BIDIRECTIONAL,
            protocol_or_contract="HTTPS Stripe REST + Signed Webhooks",
            data_classification="pci-sensitive",
            failure_behavior="idempotent_retry_with_audit",
            verification_state=BlueprintVerificationState.PASS,
        ),
        BlueprintEdge(
            id="edge-stripe-secrets",
            source_id="ext-stripe-billing",
            target_id="secrets-vault-boundary",
            relationship_type="verifies_webhook_secret",
            direction=EdgeDirection.UNIDIRECTIONAL,
            protocol_or_contract="Internal Secret Provider API",
            data_classification="confidential-secrets",
            failure_behavior="reject_unsigned_webhook_400",
            verification_state=BlueprintVerificationState.NOT_RUN,
        ),
        BlueprintEdge(
            id="edge-container-api",
            source_id="runtime-instructor-container",
            target_id="api-instructor-service",
            relationship_type="hosts_runtime",
            direction=EdgeDirection.UNIDIRECTIONAL,
            protocol_or_contract="OCI Container / ASGI",
            data_classification="infra-runtime",
            failure_behavior="healthcheck_restart",
            verification_state=BlueprintVerificationState.PASS,
        ),
        BlueprintEdge(
            id="edge-obs-api",
            source_id="obs-verification-pipeline",
            target_id="api-instructor-service",
            relationship_type="verifies_and_traces",
            direction=EdgeDirection.UNIDIRECTIONAL,
            protocol_or_contract="Pytest + OTLP",
            data_classification="internal-audit",
            failure_behavior="block_release_gate",
            verification_state=BlueprintVerificationState.NOT_RUN,
        ),
    ]
    return nodes, edges


class BlueprintWorkspaceService:
    """In-memory versioned Project Blueprint service for UI-09."""

    def __init__(self) -> None:
        self._blueprints: dict[str, BlueprintDocument] = {}
        self._revisions: dict[str, dict[int, BlueprintDocument]] = {}

    def list_l3_capabilities(self) -> dict[str, dict[str, Any]]:
        """Return the 8 L3-verified ENVIOR capabilities reused by Blueprint."""
        result: dict[str, dict[str, Any]] = {}
        for cap_id, meta in L3_VERIFIED_CAPABILITIES.items():
            enriched = dict(meta)
            enriched.update(L3_CAPABILITY_PROVENANCE.get(cap_id, {}))
            result[cap_id] = enriched
        return result

    def _save_revision(self, doc: BlueprintDocument) -> BlueprintDocument:
        doc.subsystems = _compute_subsystems(doc.nodes, doc.collapsed_subsystems)
        doc.updated_at = _utcnow()
        reused_caps = sorted(
            {
                cap_id
                for cap_id in L3_VERIFIED_CAPABILITIES
                if any(
                    n.source_type == BlueprintSourceType.REUSED
                    and (
                        cap_id in n.source_reference
                        or L3_VERIFIED_CAPABILITIES[cap_id]["name"] == n.name
                    )
                    for n in doc.nodes
                )
            }
        )
        doc.l3_capabilities_reused = reused_caps
        snapshot = copy.deepcopy(doc)
        self._blueprints[doc.project_id] = snapshot
        self._revisions.setdefault(doc.project_id, {})[doc.revision] = copy.deepcopy(snapshot)
        return copy.deepcopy(snapshot)

    def get_or_create_blueprint(
        self,
        project_id: str,
        project_name: str | None = None,
    ) -> BlueprintDocument:
        """Retrieve an existing project Blueprint or seed a canonical L3-backed Blueprint."""
        if project_id in self._blueprints:
            return copy.deepcopy(self._blueprints[project_id])
        nodes, edges = _default_nodes_and_edges(project_id)
        doc = BlueprintDocument(
            project_id=project_id,
            project_name=project_name or f"Project {project_id}",
            revision=1,
            nodes=nodes,
            edges=edges,
            revision_notes="Initial canonical Blueprint seeded with 8 L3-verified ENVIOR capabilities.",
        )
        return self._save_revision(doc)

    def create_blueprint(
        self,
        project_id: str,
        project_name: str,
        nodes: list[BlueprintNode] | None = None,
        edges: list[BlueprintEdge] | None = None,
        revision_notes: str = "Created Blueprint revision",
    ) -> BlueprintDocument:
        """Create or replace a project's Blueprint as a new revision."""
        if nodes is None and edges is None:
            seed_nodes, seed_edges = _default_nodes_and_edges(project_id)
        else:
            seed_nodes = list(nodes or [])
            seed_edges = list(edges or [])
        next_rev = (
            (self._blueprints[project_id].revision + 1) if project_id in self._blueprints else 1
        )
        doc = BlueprintDocument(
            project_id=project_id,
            project_name=project_name,
            revision=next_rev,
            nodes=seed_nodes,
            edges=seed_edges,
            revision_notes=revision_notes,
        )
        return self._save_revision(doc)

    def import_from_sandbox_diagram(
        self,
        project_id: str,
        project_name: str,
        diagram: ComponentDataFlowDiagram,
    ) -> BlueprintDocument:
        """Bridge an existing P6-05 ComponentDataFlowDiagram into a typed UI-09 Blueprint."""
        type_map: dict[str, BlueprintNodeType] = {
            "ui": BlueprintNodeType.FRONTEND_SURFACE,
            "frontend": BlueprintNodeType.FRONTEND_SURFACE,
            "api": BlueprintNodeType.BACKEND_SERVICE,
            "service": BlueprintNodeType.BACKEND_SERVICE,
            "database": BlueprintNodeType.DATA_STORE,
            "store": BlueprintNodeType.DATA_STORE,
            "queue": BlueprintNodeType.API_EVENT_FLOW,
            "worker": BlueprintNodeType.API_EVENT_FLOW,
            "external": BlueprintNodeType.EXTERNAL_INTEGRATION,
            "ai": BlueprintNodeType.AI_MODEL_PROVIDER,
            "auth": BlueprintNodeType.AUTH_BOUNDARY,
        }
        bp_nodes: list[BlueprintNode] = []
        for comp in diagram.nodes:
            node_type = type_map.get(comp.node_type.lower(), BlueprintNodeType.BACKEND_SERVICE)
            cap_id = comp.capability_name or ""
            is_reused = cap_id in L3_VERIFIED_CAPABILITIES
            prov = L3_CAPABILITY_PROVENANCE.get(cap_id, {})
            bp_nodes.append(
                BlueprintNode(
                    id=comp.id,
                    type=node_type,
                    name=comp.name,
                    subsystem=comp.trust_zone or "core",
                    description=UNKNOWN_VALUE,
                    responsibility=UNKNOWN_VALUE,
                    security_classification=comp.trust_zone or UNKNOWN_VALUE,
                    source_type=(
                        BlueprintSourceType.REUSED if is_reused else BlueprintSourceType.GENERATED
                    ),
                    source_reference=prov.get("source_reference", UNKNOWN_VALUE),
                    pinned_version_or_commit=prov.get("pinned_version_or_commit", UNKNOWN_VALUE),
                    maturity="L3" if is_reused else (comp.maturity or UNKNOWN_VALUE),
                    verification_state=BlueprintVerificationState.NOT_RUN,
                )
            )
        bp_edges = [
            BlueprintEdge(
                id=f"edge-{idx}-{edge.source}-{edge.target}",
                source_id=edge.source,
                target_id=edge.target,
                relationship_type=edge.relation,
                direction=EdgeDirection.UNIDIRECTIONAL,
                protocol_or_contract=edge.protocol or UNKNOWN_VALUE,
                data_classification=edge.data_classification or UNKNOWN_VALUE,
                failure_behavior=UNKNOWN_VALUE,
                verification_state=BlueprintVerificationState.NOT_RUN,
            )
            for idx, edge in enumerate(diagram.edges, start=1)
        ]
        return self.create_blueprint(
            project_id=project_id,
            project_name=project_name,
            nodes=bp_nodes,
            edges=bp_edges,
            revision_notes="Imported from Architecture Sandbox diagram.",
        )

    def list_blueprints(self) -> list[BlueprintDocument]:
        """Return all active Blueprint documents."""
        return [copy.deepcopy(doc) for doc in self._blueprints.values()]

    def get_revision(self, project_id: str, revision: int) -> BlueprintDocument:
        """Retrieve a specific historical revision of a project's Blueprint."""
        revs = self._revisions.get(project_id)
        if not revs or revision not in revs:
            raise KeyError(f"Blueprint '{project_id}' revision {revision} not found.")
        return copy.deepcopy(revs[revision])

    def list_revisions(self, project_id: str) -> list[dict[str, Any]]:
        """List available revision metadata for a project."""
        if project_id not in self._revisions:
            self.get_or_create_blueprint(project_id)
        return [
            {
                "revision": rev,
                "updated_at": doc.updated_at.isoformat(),
                "node_count": len(doc.nodes),
                "edge_count": len(doc.edges),
                "revision_notes": doc.revision_notes,
            }
            for rev, doc in sorted(self._revisions[project_id].items())
        ]

    def upsert_node(
        self,
        project_id: str,
        node: BlueprintNode,
        *,
        actor: str = "user",
        summary: str = "Updated Blueprint node",
    ) -> BlueprintDocument:
        """Add or update a Blueprint node and advance the revision counter."""
        current = self.get_or_create_blueprint(project_id)
        next_rev = current.revision + 1
        updated_node = copy.deepcopy(node)
        updated_node.change_history.append(
            BlueprintChangeEntry(revision=next_rev, actor=actor, summary=summary)
        )
        nodes = [n for n in current.nodes if n.id != updated_node.id]
        nodes.append(updated_node)
        current.nodes = nodes
        current.revision = next_rev
        current.revision_notes = summary
        return self._save_revision(current)

    def remove_node(
        self,
        project_id: str,
        node_id: str,
        *,
        actor: str = "user",
        summary: str = "Removed Blueprint node",
    ) -> BlueprintDocument:
        """Remove a Blueprint node and its incident edges as a new revision."""
        current = self.get_or_create_blueprint(project_id)
        if not any(n.id == node_id for n in current.nodes):
            raise KeyError(f"Blueprint node '{node_id}' not found in '{project_id}'.")
        current.nodes = [n for n in current.nodes if n.id != node_id]
        current.edges = [
            e for e in current.edges if e.source_id != node_id and e.target_id != node_id
        ]
        current.revision += 1
        current.revision_notes = f"{summary}: {node_id} (by {actor})"
        return self._save_revision(current)

    def upsert_edge(
        self,
        project_id: str,
        edge: BlueprintEdge,
        *,
        actor: str = "user",
        summary: str = "Updated Blueprint edge",
    ) -> BlueprintDocument:
        """Add or update a Blueprint edge after verifying both endpoints exist."""
        current = self.get_or_create_blueprint(project_id)
        node_ids = {n.id for n in current.nodes}
        if edge.source_id not in node_ids or edge.target_id not in node_ids:
            raise ValueError(
                f"Edge '{edge.id}' references unknown node(s): "
                f"source={edge.source_id}, target={edge.target_id}."
            )
        edges = [e for e in current.edges if e.id != edge.id]
        edges.append(copy.deepcopy(edge))
        current.edges = edges
        current.revision += 1
        current.revision_notes = f"{summary}: {edge.id} (by {actor})"
        return self._save_revision(current)

    def toggle_subsystem(
        self,
        project_id: str,
        subsystem_id: str,
        collapsed: bool,
    ) -> BlueprintDocument:
        """Expand or collapse a subsystem group without discarding node data."""
        current = self.get_or_create_blueprint(project_id)
        known_subsystems = {n.subsystem for n in current.nodes}
        if subsystem_id not in known_subsystems:
            raise KeyError(f"Subsystem '{subsystem_id}' not found in '{project_id}'.")
        collapsed_set = set(current.collapsed_subsystems)
        if collapsed:
            collapsed_set.add(subsystem_id)
        else:
            collapsed_set.discard(subsystem_id)
        current.collapsed_subsystems = sorted(collapsed_set)
        return self._save_revision(current)

    def filter_blueprint(
        self,
        project_id: str,
        *,
        query: str | None = None,
        node_type: BlueprintNodeType | None = None,
        subsystem: str | None = None,
        source_type: BlueprintSourceType | None = None,
        verification_state: BlueprintVerificationState | None = None,
    ) -> BlueprintDocument:
        """Return a filtered view of the Blueprint preserving valid connecting edges."""
        doc = self.get_or_create_blueprint(project_id)
        q = (query or "").strip().lower()
        filtered_nodes: list[BlueprintNode] = []
        for node in doc.nodes:
            if node_type is not None and node.type != node_type:
                continue
            if subsystem and node.subsystem != subsystem:
                continue
            if source_type is not None and node.source_type != source_type:
                continue
            if verification_state is not None and node.verification_state != verification_state:
                continue
            if q:
                haystack = " ".join(
                    [
                        node.id,
                        node.name,
                        node.description,
                        node.responsibility,
                        node.subsystem,
                        node.source_reference,
                        *node.interfaces,
                        *node.requirements,
                    ]
                ).lower()
                if q not in haystack:
                    continue
            filtered_nodes.append(node)
        visible_ids = {n.id for n in filtered_nodes}
        filtered_edges = [
            e for e in doc.edges if e.source_id in visible_ids and e.target_id in visible_ids
        ]
        doc.nodes = filtered_nodes
        doc.edges = filtered_edges
        doc.subsystems = _compute_subsystems(filtered_nodes, doc.collapsed_subsystems)
        return doc

    def get_dependency_highlight(
        self,
        project_id: str,
        node_id: str,
    ) -> BlueprintDependencyHighlight:
        """Compute upstream and downstream dependencies for a selected node."""
        doc = self.get_or_create_blueprint(project_id)
        if not any(n.id == node_id for n in doc.nodes):
            raise KeyError(f"Blueprint node '{node_id}' not found in '{project_id}'.")
        upstream: set[str] = set()
        downstream: set[str] = set()
        connecting_edges: list[str] = []
        for edge in doc.edges:
            if edge.source_id == node_id:
                downstream.add(edge.target_id)
                connecting_edges.append(edge.id)
            elif edge.target_id == node_id:
                upstream.add(edge.source_id)
                connecting_edges.append(edge.id)
        return BlueprintDependencyHighlight(
            node_id=node_id,
            upstream_node_ids=sorted(upstream),
            downstream_node_ids=sorted(downstream),
            connecting_edge_ids=sorted(connecting_edges),
        )

    def compute_overlay(
        self,
        project_id: str,
        overlay: BlueprintOverlayKind,
    ) -> BlueprintOverlayReport:
        """Compute overlay annotations for security, requirements, provenance, or risk/verification."""
        doc = self.get_or_create_blueprint(project_id)
        annotations: list[BlueprintOverlayAnnotation] = []
        summary: dict[str, int] = {}

        def _bump(key: str) -> None:
            summary[key] = summary.get(key, 0) + 1

        if overlay == BlueprintOverlayKind.SECURITY_BOUNDARY:
            sensitive_types = {
                BlueprintNodeType.AUTH_BOUNDARY,
                BlueprintNodeType.SECRETS_BOUNDARY,
            }
            for node in doc.nodes:
                cls = node.security_classification.lower()
                if node.type in sensitive_types or any(
                    tok in cls for tok in ("secret", "auth", "pci", "pii", "restricted")
                ):
                    sev = "critical" if "secret" in cls or "pci" in cls else "warning"
                    annotations.append(
                        BlueprintOverlayAnnotation(
                            entity_id=node.id,
                            entity_kind="node",
                            overlay=overlay,
                            severity=sev,
                            label=f"Security boundary: {node.security_classification}",
                            detail=f"Data ownership: {node.data_ownership}",
                        )
                    )
                    _bump(sev)
                elif cls == UNKNOWN_VALUE:
                    annotations.append(
                        BlueprintOverlayAnnotation(
                            entity_id=node.id,
                            entity_kind="node",
                            overlay=overlay,
                            severity="unknown",
                            label="Security classification unknown",
                            detail="Classification has not been declared.",
                        )
                    )
                    _bump("unknown")
            for edge in doc.edges:
                cls = edge.data_classification.lower()
                if any(tok in cls for tok in ("secret", "auth", "pci", "pii")):
                    annotations.append(
                        BlueprintOverlayAnnotation(
                            entity_id=edge.id,
                            entity_kind="edge",
                            overlay=overlay,
                            severity="warning",
                            label=f"Sensitive flow ({edge.data_classification})",
                            detail=f"Protocol: {edge.protocol_or_contract} · Failure: {edge.failure_behavior}",
                        )
                    )
                    _bump("sensitive_edges")

        elif overlay == BlueprintOverlayKind.REQUIREMENT_COVERAGE:
            for node in doc.nodes:
                if node.requirements:
                    annotations.append(
                        BlueprintOverlayAnnotation(
                            entity_id=node.id,
                            entity_kind="node",
                            overlay=overlay,
                            severity="verified",
                            label=f"{len(node.requirements)} requirement(s) mapped",
                            detail=", ".join(node.requirements),
                        )
                    )
                    _bump("covered_nodes")
                else:
                    annotations.append(
                        BlueprintOverlayAnnotation(
                            entity_id=node.id,
                            entity_kind="node",
                            overlay=overlay,
                            severity="warning",
                            label="No requirements linked",
                            detail="Node has no traced requirement IDs.",
                        )
                    )
                    _bump("uncovered_nodes")

        elif overlay == BlueprintOverlayKind.CAPABILITY_PROVENANCE:
            for node in doc.nodes:
                if node.source_type == BlueprintSourceType.REUSED:
                    has_pin = node.pinned_version_or_commit != UNKNOWN_VALUE
                    sev = "verified" if has_pin else "warning"
                    annotations.append(
                        BlueprintOverlayAnnotation(
                            entity_id=node.id,
                            entity_kind="node",
                            overlay=overlay,
                            severity=sev,
                            label=f"Reused ({node.maturity}) · {node.pinned_version_or_commit}",
                            detail=f"Source: {node.source_reference}",
                        )
                    )
                    _bump("reused")
                else:
                    annotations.append(
                        BlueprintOverlayAnnotation(
                            entity_id=node.id,
                            entity_kind="node",
                            overlay=overlay,
                            severity="info"
                            if node.source_type != BlueprintSourceType.UNKNOWN
                            else "unknown",
                            label=f"{node.source_type.value} ({node.maturity})",
                            detail=f"Source: {node.source_reference}",
                        )
                    )
                    _bump(node.source_type.value)

        elif overlay == BlueprintOverlayKind.RISK_VERIFICATION:
            sev_map = {
                BlueprintVerificationState.PASS: "verified",
                BlueprintVerificationState.FAIL: "critical",
                BlueprintVerificationState.BLOCKED: "critical",
                BlueprintVerificationState.NOT_RUN: "warning",
                BlueprintVerificationState.STALE: "warning",
                BlueprintVerificationState.WAIVED: "warning",
                BlueprintVerificationState.UNKNOWN: "unknown",
            }
            for node in doc.nodes:
                sev = sev_map[node.verification_state]
                if node.risks and sev == "verified":
                    sev = "warning"
                annotations.append(
                    BlueprintOverlayAnnotation(
                        entity_id=node.id,
                        entity_kind="node",
                        overlay=overlay,
                        severity=sev,
                        label=f"{node.verification_state.value} · {len(node.risks)} risk(s)",
                        detail="; ".join(node.risks) if node.risks else "No recorded risks",
                    )
                )
                _bump(node.verification_state.value)

        return BlueprintOverlayReport(
            overlay=overlay,
            annotations=annotations,
            summary=summary,
        )

    def to_table_rows(
        self,
        project_id: str,
        *,
        query: str | None = None,
        node_type: BlueprintNodeType | None = None,
        subsystem: str | None = None,
        source_type: BlueprintSourceType | None = None,
        verification_state: BlueprintVerificationState | None = None,
    ) -> list[BlueprintTableRow]:
        """Project the Blueprint into an accessible list/table representation."""
        doc = self.filter_blueprint(
            project_id,
            query=query,
            node_type=node_type,
            subsystem=subsystem,
            source_type=source_type,
            verification_state=verification_state,
        )
        return [
            BlueprintTableRow(
                id=n.id,
                name=n.name,
                type=n.type,
                subsystem=n.subsystem,
                source_type=n.source_type,
                source_reference=n.source_reference,
                pinned_version_or_commit=n.pinned_version_or_commit,
                maturity=n.maturity,
                verification_state=n.verification_state,
                security_classification=n.security_classification,
                requirement_count=len(n.requirements),
                test_count=len(n.tests),
                risk_count=len(n.risks),
                dependency_count=len(n.dependencies),
            )
            for n in doc.nodes
        ]

    def compare_revisions(
        self,
        project_id: str,
        from_revision: int,
        to_revision: int,
    ) -> BlueprintDiff:
        """Compare two Blueprint revisions and report added, removed, and modified entities."""
        before = self.get_revision(project_id, from_revision)
        after = self.get_revision(project_id, to_revision)

        before_nodes = {n.id: n for n in before.nodes}
        after_nodes = {n.id: n for n in after.nodes}
        before_edges = {e.id: e for e in before.edges}
        after_edges = {e.id: e for e in after.edges}

        added_nodes = sorted(set(after_nodes) - set(before_nodes))
        removed_nodes = sorted(set(before_nodes) - set(after_nodes))
        modified_nodes: list[str] = []
        field_changes: dict[str, dict[str, dict[str, Any]]] = {}

        ignore_fields = {"change_history"}
        for nid in sorted(set(before_nodes) & set(after_nodes)):
            b_dump = before_nodes[nid].model_dump(mode="json")
            a_dump = after_nodes[nid].model_dump(mode="json")
            diffs: dict[str, dict[str, Any]] = {}
            for key in sorted(set(b_dump) | set(a_dump)):
                if key in ignore_fields:
                    continue
                if b_dump.get(key) != a_dump.get(key):
                    diffs[key] = {"before": b_dump.get(key), "after": a_dump.get(key)}
            if diffs:
                modified_nodes.append(nid)
                field_changes[nid] = diffs

        added_edges = sorted(set(after_edges) - set(before_edges))
        removed_edges = sorted(set(before_edges) - set(after_edges))
        modified_edges = sorted(
            eid
            for eid in (set(before_edges) & set(after_edges))
            if before_edges[eid].model_dump(mode="json") != after_edges[eid].model_dump(mode="json")
        )

        return BlueprintDiff(
            project_id=project_id,
            from_revision=from_revision,
            to_revision=to_revision,
            added_node_ids=added_nodes,
            removed_node_ids=removed_nodes,
            modified_node_ids=modified_nodes,
            added_edge_ids=added_edges,
            removed_edge_ids=removed_edges,
            modified_edge_ids=modified_edges,
            field_changes=field_changes,
        )

    def export_blueprint(
        self,
        project_id: str,
        fmt: BlueprintExportFormat,
    ) -> BlueprintExportResult:
        """Export the active Blueprint to Mermaid, JSON, or C4 Structurizr DSL."""
        doc = self.get_or_create_blueprint(project_id)

        if fmt == BlueprintExportFormat.JSON:
            return BlueprintExportResult(
                project_id=doc.project_id,
                revision=doc.revision,
                format=fmt,
                media_type="application/json",
                content=json.dumps(doc.model_dump(mode="json"), indent=2),
            )

        if fmt == BlueprintExportFormat.MERMAID:
            lines = ["flowchart LR"]
            for sub in doc.subsystems:
                safe_sub = sub.subsystem_id.replace("-", "_")
                lines.append(f'  subgraph {safe_sub}["{sub.label}"]')
                for node in doc.nodes:
                    if node.subsystem != sub.subsystem_id:
                        continue
                    safe_id = node.id.replace("-", "_")
                    label = (
                        f"{node.name} ({node.source_type.value} · {node.verification_state.value})"
                    )
                    lines.append(f'    {safe_id}["{label}"]')
                lines.append("  end")
            for edge in doc.edges:
                src = edge.source_id.replace("-", "_")
                dst = edge.target_id.replace("-", "_")
                arrow = "<-->" if edge.direction == EdgeDirection.BIDIRECTIONAL else "-->"
                lbl = f"{edge.relationship_type} ({edge.protocol_or_contract})"
                lines.append(f'  {src} {arrow}|"{lbl}"| {dst}')
            return BlueprintExportResult(
                project_id=doc.project_id,
                revision=doc.revision,
                format=fmt,
                media_type="text/vnd.mermaid",
                content="\n".join(lines),
            )

        # C4 Structurizr DSL
        c4_lines = [
            f'workspace "{doc.project_name}" "ENVIOR Blueprint rev {doc.revision}" {{',
            "  model {",
            f'    sys = softwareSystem "{doc.project_name}" {{',
        ]
        for node in doc.nodes:
            cid = node.id.replace("-", "_")
            c4_lines.append(
                f'      {cid} = container "{node.name}" "{node.responsibility}" "{node.type.value}"'
            )
        c4_lines.append("    }")
        for edge in doc.edges:
            src = edge.source_id.replace("-", "_")
            dst = edge.target_id.replace("-", "_")
            c4_lines.append(
                f'    {src} -> {dst} "{edge.relationship_type}" "{edge.protocol_or_contract}"'
            )
        c4_lines.extend(["  }", "}"])
        return BlueprintExportResult(
            project_id=doc.project_id,
            revision=doc.revision,
            format=fmt,
            media_type="text/plain",
            content="\n".join(c4_lines),
        )


def render_blueprint_html(doc: BlueprintDocument) -> str:
    """Render an accessible, interactive dark-first HTML Blueprint workspace for UI-09."""
    esc_name = html.escape(doc.project_name)
    esc_id = html.escape(doc.project_id)
    payload_json = json.dumps(doc.model_dump(mode="json")).replace("</", "<\\/")

    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ENVIOR Blueprint — {esc_name}</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
      --font-sans: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ background: var(--bg-canvas); color: var(--text-primary); font-family: var(--font-sans); min-height: 100vh; }}
    header {{
      height: 58px; background: var(--bg-surface); border-bottom: 1px solid var(--border-subtle);
      display: flex; align-items: center; justify-content: space-between; padding: 0 24px;
      position: sticky; top: 0; z-index: 20;
    }}
    .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 14px; }}
    .badge {{
      padding: 3px 10px; border-radius: 999px; font-size: 11px; font-weight: 600;
      font-family: var(--font-mono); border: 1px solid var(--border-strong); background: var(--bg-elevated);
    }}
    .badge.pass {{ color: var(--emerald); border-color: rgba(16,185,129,0.4); background: rgba(16,185,129,0.12); }}
    .badge.not_run {{ color: var(--amber); border-color: rgba(217,119,6,0.4); background: rgba(217,119,6,0.12); }}
    .badge.fail {{ color: var(--rose); border-color: rgba(244,63,94,0.4); background: rgba(244,63,94,0.12); }}
    .toolbar {{
      display: flex; flex-wrap: wrap; gap: 10px; align-items: center;
      padding: 14px 24px; background: var(--bg-surface); border-bottom: 1px solid var(--border-subtle);
    }}
    .input, .select, .btn {{
      background: var(--bg-elevated); color: var(--text-primary); border: 1px solid var(--border-subtle);
      border-radius: 8px; padding: 7px 12px; font-size: 12.5px; font-family: var(--font-sans);
    }}
    .btn {{ cursor: pointer; font-weight: 600; }}
    .btn:hover {{ border-color: var(--border-strong); }}
    .btn.active, .btn.primary {{ background: var(--accent); border-color: var(--accent); color: #ffffff; }}
    .workspace {{
      display: grid; grid-template-columns: 1fr 360px; gap: 16px; padding: 18px 24px; max-width: 1520px; margin: 0 auto;
    }}
    @media (max-width: 980px) {{ .workspace {{ grid-template-columns: 1fr; }} }}
    .card {{
      background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: 12px; padding: 16px;
    }}
    .stage {{
      position: relative; background: #07080a; border: 1px solid var(--border-subtle);
      border-radius: 10px; height: 520px; overflow: hidden;
    }}
    .minimap {{
      position: absolute; right: 12px; bottom: 12px; width: 148px; height: 96px;
      background: rgba(20,22,26,0.92); border: 1px solid var(--border-strong); border-radius: 8px; padding: 6px;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
    th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border-subtle); }}
    th {{ color: var(--text-secondary); font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; }}
    tr:hover {{ background: rgba(255,255,255,0.03); cursor: pointer; }}
    .mono {{ font-family: var(--font-mono); font-size: 11.5px; }}
    .inspector-kv {{ display: grid; gap: 8px; margin-top: 12px; font-size: 12.5px; }}
    .inspector-row {{ padding: 8px 10px; background: var(--bg-elevated); border-radius: 8px; }}
    .inspector-label {{ color: var(--text-muted); font-size: 11px; text-transform: uppercase; margin-bottom: 3px; }}
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span>ENVIOR · Project Blueprint</span>
      <span class="badge">{esc_name}</span>
      <span class="badge">rev {doc.revision}</span>
      <span class="badge pass">{len(doc.l3_capabilities_reused)} L3 capabilities reused</span>
    </div>
    <div style="display:flex;gap:8px;align-items:center;">
      <a class="btn" href="/api/v1/ux/blueprint/{esc_id}/export?format=mermaid" target="_blank">Export Mermaid</a>
      <a class="btn" href="/api/v1/ux/blueprint/{esc_id}/export?format=json" target="_blank">Export JSON</a>
      <a class="btn" href="/api/v1/ux/blueprint/{esc_id}/export?format=c4_structurizr" target="_blank">Export C4</a>
    </div>
  </header>

  <section class="toolbar" aria-label="Blueprint controls">
    <input id="bp-search" class="input" type="search" placeholder="Search nodes, interfaces, requirements…" aria-label="Search Blueprint" />
    <select id="bp-overlay" class="select" aria-label="Select Blueprint overlay">
      <option value="">Overlay: None</option>
      <option value="security_boundary">Security Boundary</option>
      <option value="requirement_coverage">Requirement Coverage</option>
      <option value="capability_provenance">Capability Provenance</option>
      <option value="risk_verification">Risk & Verification</option>
    </select>
    <button id="btn-mode-graph" class="btn active" type="button">Graph View</button>
    <button id="btn-mode-table" class="btn" type="button">Accessible Table</button>
    <button id="btn-zoom-in" class="btn" type="button" aria-label="Zoom in">Zoom +</button>
    <button id="btn-zoom-out" class="btn" type="button" aria-label="Zoom out">Zoom -</button>
    <button id="btn-zoom-fit" class="btn" type="button" aria-label="Fit graph">Fit</button>
  </section>

  <main class="workspace">
    <section class="card" aria-label="Architecture canvas and table">
      <div id="graph-container" class="stage">
        <svg id="bp-svg" width="100%" height="100%" viewBox="0 0 960 520" role="img" aria-label="Interactive architecture blueprint graph"></svg>
        <div class="minimap" aria-label="Blueprint minimap">
          <svg id="bp-minimap" width="100%" height="100%" viewBox="0 0 960 520"></svg>
        </div>
      </div>
      <div id="table-container" style="display:none;overflow-x:auto;">
        <table aria-label="Accessible architecture blueprint table">
          <thead>
            <tr>
              <th>Node</th>
              <th>Type</th>
              <th>Subsystem</th>
              <th>Source</th>
              <th>Pinned Ref</th>
              <th>Verification</th>
            </tr>
          </thead>
          <tbody id="bp-table-body"></tbody>
        </table>
      </div>
    </section>

    <aside class="card" aria-label="Blueprint contextual inspector">
      <h2 style="font-size:15px;">Contextual Inspector</h2>
      <p style="font-size:12px;color:var(--text-secondary);margin-top:4px;">Select any node in the graph or table. Unknown metadata is rendered explicitly as unknown.</p>
      <div id="bp-inspector" class="inspector-kv"></div>
    </aside>
  </main>

  <script>
    const BLUEPRINT = {payload_json};
    let scale = 1;
    let selectedId = BLUEPRINT.nodes[0] ? BLUEPRINT.nodes[0].id : null;

    function esc(v) {{
      return String(v ?? "unknown").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));
    }}

    function renderInspector(node) {{
      const el = document.getElementById("bp-inspector");
      if (!node) {{ el.innerHTML = '<div class="inspector-row">No node selected.</div>'; return; }}
      const rows = [
        ["ID / Type", `${{node.id}} · ${{node.type}}`],
        ["Responsibility", node.responsibility],
        ["Subsystem", node.subsystem],
        ["Data Ownership", node.data_ownership],
        ["Security Classification", node.security_classification],
        ["Source & Pinned Version", `${{node.source_type}} · ${{node.source_reference}} (${{node.pinned_version_or_commit}})`],
        ["Maturity / Verification", `${{node.maturity}} · ${{node.verification_state}}`],
        ["Requirements", (node.requirements || []).join(", ") || "none"],
        ["Tests", (node.tests || []).join(", ") || "none"],
        ["Risks", (node.risks || []).join("; ") || "none"],
      ];
      el.innerHTML = rows.map(([k, v]) =>
        `<div class="inspector-row"><div class="inspector-label">${{esc(k)}}</div><div class="mono">${{esc(v)}}</div></div>`
      ).join("");
    }}

    function renderViews() {{
      const q = (document.getElementById("bp-search").value || "").toLowerCase();
      const nodes = BLUEPRINT.nodes.filter(n => !q || JSON.stringify(n).toLowerCase().includes(q));
      const visible = new Set(nodes.map(n => n.id));
      const edges = BLUEPRINT.edges.filter(e => visible.has(e.source_id) && visible.has(e.target_id));

      const coords = {{}};
      nodes.forEach((n, idx) => {{
        const col = idx % 4;
        const row = Math.floor(idx / 4);
        coords[n.id] = {{ x: 40 + col * 230, y: 36 + row * 155 }};
      }});

      const svgParts = [`<g transform="scale(${{scale}})">`];
      edges.forEach(e => {{
        const a = coords[e.source_id], b = coords[e.target_id];
        if (!a || !b) return;
        svgParts.push(`<line x1="${{a.x+95}}" y1="${{a.y+36}}" x2="${{b.x+95}}" y2="${{b.y+36}}" stroke="#363c48" stroke-width="1.5" />`);
      }});
      nodes.forEach(n => {{
        const p = coords[n.id];
        const stroke = n.id === selectedId ? "#06b6d4" : (n.verification_state === "PASS" ? "#10b981" : "#d97706");
        svgParts.push(
          `<g data-node-id="${{esc(n.id)}}" style="cursor:pointer" onclick="selectNode('${{esc(n.id)}}')">` +
          `<rect x="${{p.x}}" y="${{p.y}}" width="190" height="72" rx="10" fill="#14161a" stroke="${{stroke}}" stroke-width="1.6" />` +
          `<text x="${{p.x+12}}" y="${{p.y+24}}" fill="#f1f3f5" font-size="12" font-weight="600">${{esc(n.name.slice(0,22))}}</text>` +
          `<text x="${{p.x+12}}" y="${{p.y+44}}" fill="#a1a8b3" font-size="10">${{esc(n.type)}}</text>` +
          `<text x="${{p.x+12}}" y="${{p.y+60}}" fill="#06b6d4" font-size="10">${{esc(n.source_type)}} · ${{esc(n.verification_state)}}</text>` +
          `</g>`
        );
      }});
      svgParts.push("</g>");
      document.getElementById("bp-svg").innerHTML = svgParts.join("");
      document.getElementById("bp-minimap").innerHTML = svgParts.join("");

      document.getElementById("bp-table-body").innerHTML = nodes.map(n =>
        `<tr onclick="selectNode('${{esc(n.id)}}')">` +
        `<td><strong>${{esc(n.name)}}</strong><div class="mono" style="color:var(--text-muted)">${{esc(n.id)}}</div></td>` +
        `<td class="mono">${{esc(n.type)}}</td>` +
        `<td>${{esc(n.subsystem)}}</td>` +
        `<td class="mono">${{esc(n.source_type)}}</td>` +
        `<td class="mono">${{esc(n.pinned_version_or_commit)}}</td>` +
        `<td><span class="badge ${{esc(n.verification_state.toLowerCase())}}">${{esc(n.verification_state)}}</span></td>` +
        `</tr>`
      ).join("");

      renderInspector(nodes.find(n => n.id === selectedId) || nodes[0]);
    }}

    window.selectNode = function(id) {{ selectedId = id; renderViews(); }};
    document.getElementById("bp-search").addEventListener("input", renderViews);
    document.getElementById("btn-mode-graph").addEventListener("click", () => {{
      document.getElementById("graph-container").style.display = "block";
      document.getElementById("table-container").style.display = "none";
      document.getElementById("btn-mode-graph").classList.add("active");
      document.getElementById("btn-mode-table").classList.remove("active");
    }});
    document.getElementById("btn-mode-table").addEventListener("click", () => {{
      document.getElementById("graph-container").style.display = "none";
      document.getElementById("table-container").style.display = "block";
      document.getElementById("btn-mode-table").classList.add("active");
      document.getElementById("btn-mode-graph").classList.remove("active");
    }});
    document.getElementById("btn-zoom-in").addEventListener("click", () => {{ scale = Math.min(2, scale + 0.15); renderViews(); }});
    document.getElementById("btn-zoom-out").addEventListener("click", () => {{ scale = Math.max(0.5, scale - 0.15); renderViews(); }});
    document.getElementById("btn-zoom-fit").addEventListener("click", () => {{ scale = 1; renderViews(); }});
    renderViews();
  </script>
</body>
</html>"""
