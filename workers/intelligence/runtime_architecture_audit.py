"""PR IA-01 — Existing Intelligence Architecture Audit engine.

Establishes a reproducible, code-verified audit of ENVIOR's existing
intelligence infrastructure before implementing the Shared Intelligence Runtime
(PRs IA-02 through IA-19):
- Model gateway, registry, Qwen support, routing, and escalation
- Specialist agents, contracts, and delegation
- MDS durable workflows and recovery
- Context retrieval and memory structures
- Tool execution, MCP, sandboxing, and approval permissions
- Independent verification and evaluation
- DscvrySrch <-> ENVIOR integration points
- Duplicate/overlapping components, reuse-vs-extension matrix, dependency DAG,
  gap analysis, risk register, and baseline test summary.

Reuses existing ENVIOR modules and L3-verified capabilities:
- workers.intelligence.model_registry (build_default_model_registry)
- workers.intelligence.model_routing (ALLOWED_PLANNING_MODEL, ALLOWED_TASK_MODEL)
- packages.network_orchestration.specialist_orchestrator (SpecialistSystem)
- packages.agent_orchestration.agent_contracts (L3_VERIFIED_CAPABILITIES)
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from packages.agent_orchestration.agent_contracts import (
    L3_VERIFIED_CAPABILITIES as AGENT_L3_CAPABILITIES,
)
from packages.network_orchestration.specialist_orchestrator import SpecialistSystem
from workers.intelligence.model_registry import build_default_model_registry
from workers.intelligence.model_routing import (
    ALLOWED_PLANNING_MODEL,
    ALLOWED_REMOTE_MODELS,
    ALLOWED_TASK_MODEL,
)

REQUIRED_L3_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


class SubsystemStatus(StrEnum):
    IMPLEMENTED = "implemented"
    PARTIAL = "partial"
    MISSING = "missing"


class ReuseDecision(StrEnum):
    REUSE_AS_IS = "reuse_as_is"
    EXTEND = "extend"
    CONSOLIDATE = "consolidate"
    BUILD_NEW = "build_new"


class RiskSeverity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class SubsystemAuditRecord(BaseModel):
    """Evidence-backed inventory record for an existing intelligence subsystem."""

    model_config = ConfigDict(frozen=True)

    subsystem_id: str
    domain: str
    name: str
    status: SubsystemStatus
    files: list[str]
    existing_files_verified: list[str] = Field(default_factory=list)
    missing_files: list[str] = Field(default_factory=list)
    api_routes: list[str] = Field(default_factory=list)
    data_contracts: list[str] = Field(default_factory=list)
    current_capabilities: list[str] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)


class ReuseExtensionEntry(BaseModel):
    """Decision record in the reuse-versus-extension matrix."""

    model_config = ConfigDict(frozen=True)

    capability_area: str
    existing_component: str
    decision: ReuseDecision
    target_pr: str
    rationale: str


class OverlapFinding(BaseModel):
    """Identified duplicate or overlapping implementation across the repository."""

    model_config = ConfigDict(frozen=True)

    overlap_id: str
    area: str
    overlapping_modules: list[str]
    impact: str
    consolidation_plan: str
    target_pr: str


class ArchitectureGap(BaseModel):
    """Missing infrastructure or discrepancy required by the Shared Intelligence Runtime."""

    model_config = ConfigDict(frozen=True)

    gap_id: str
    area: str
    description: str
    severity: RiskSeverity
    target_pr: str


class RiskRegisterEntry(BaseModel):
    """Audit risk entry with likelihood, impact, and concrete mitigation."""

    model_config = ConfigDict(frozen=True)

    risk_id: str
    title: str
    severity: RiskSeverity
    description: str
    mitigation: str
    owner_pr: str


class PRDependencyNode(BaseModel):
    """Roadmap PR node and its prerequisite PR identifiers."""

    model_config = ConfigDict(frozen=True)

    pr_id: str
    title: str
    phase: str
    priority: str
    dependencies: list[str] = Field(default_factory=list)


class QwenInventorySummary(BaseModel):
    """Snapshot of current Qwen and model-policy configuration in the repository."""

    model_config = ConfigDict(frozen=True)

    ollama_default_env_model: str
    registered_local_models: list[str]
    registered_remote_models: list[str]
    allowed_planning_model: str
    allowed_task_model: str
    gateway_gemini_default_discrepancy: str
    missing_qwen_capabilities: list[str]


class BaselineTestSummary(BaseModel):
    """Recorded baseline pytest execution summary."""

    model_config = ConfigDict(frozen=True)

    command: str
    suites_executed: int
    passed: int
    failed: int
    skipped: int = 0
    errors: int = 0
    duration_seconds: float = 0.0
    known_failures: list[str] = Field(default_factory=list)


class IntelligenceArchitectureAuditReport(BaseModel):
    """Complete PR IA-01 audit report containing all 7 required deliverables."""

    model_config = ConfigDict(frozen=True)

    pr_id: str = "IA-01"
    generated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    repo_root: str
    reused_l3_capabilities: dict[str, dict[str, str]]
    qwen_inventory: QwenInventorySummary
    specialist_systems: list[str]
    subsystems: list[SubsystemAuditRecord]
    reuse_matrix: list[ReuseExtensionEntry]
    overlaps: list[OverlapFinding]
    gaps: list[ArchitectureGap]
    pr_dependency_graph: list[PRDependencyNode]
    risk_register: list[RiskRegisterEntry]
    baseline_tests: BaselineTestSummary | None = None


_RAW_SUBSYSTEM_SPECS: tuple[dict[str, Any], ...] = (
    {
        "subsystem_id": "model_gateway",
        "domain": "Model Infrastructure",
        "name": "Model Gateway & Provider Adapters",
        "status": SubsystemStatus.PARTIAL,
        "files": [
            "workers/intelligence/model_gateway.py",
            "workers/intelligence/model_registry.py",
        ],
        "api_routes": ["apps/control-plane/app/model_tool_cost_routes.py"],
        "data_contracts": ["packages/common_models/model_tool_cost.py"],
        "current_capabilities": [
            "Local Ollama HTTP POST /api/generate adapter (stream=False) defaulting to ENVIOR_LOCAL_MODEL='qwen4'",
            "Remote Gemini REST adapter via urllib",
            "Prompt character budget (32,000 chars), in-memory SHA-256 response cache, secret redaction",
            "In-memory ModelRegistry with google/gemini-neon-low, google/gemini-hydrogen-low, and ollama/qwen2.5-coder:7b",
        ],
        "known_limitations": [
            "make_gemini_provider defaults to 'gemini-2.5-flash' which violates model_routing.ALLOWED_REMOTE_MODELS",
            "No Ollama model discovery (/api/tags), health check, streaming, structured output schema, or cancellation",
            "No Qwen quantization, parameter size, VRAM/RAM estimate, or hardware compatibility metadata",
            "No shared Model Session Manager or Hardware-Aware Resource Scheduler",
        ],
    },
    {
        "subsystem_id": "model_routing",
        "domain": "Model Infrastructure",
        "name": "4-Tier & Adaptive Model Routing",
        "status": SubsystemStatus.IMPLEMENTED,
        "files": [
            "workers/intelligence/model_routing.py",
            "workers/intelligence/intelligent_routing.py",
            "workers/intelligence/adaptive_router.py",
            "workers/intelligence/task_classification.py",
            "workers/intelligence/budget_enforcement.py",
            "workers/intelligence/cache_intelligence.py",
        ],
        "api_routes": [
            "apps/control-plane/app/adaptive_router_routes.py",
            "apps/control-plane/app/cache_intelligence_routes.py",
        ],
        "data_contracts": [
            "packages/common_models/adaptive_router.py",
            "packages/common_models/cache_intelligence.py",
        ],
        "current_capabilities": [
            "4-tier routing (indexed_retrieval, deterministic_analysis, local_intelligence, advanced_reasoning)",
            "Strict remote allowlist enforcement (gemini-neon-low, gemini-hydrogen-low)",
            "Risk-adjusted quality thresholds, escalation, budget enforcement, structured-output parsing",
            "Explainable routing decisions and A/B benchmarking primitives",
        ],
        "known_limitations": [
            "Three overlapping routers (TieredModelRouter, IntelligentRouter, AdaptiveModelRouter) are not unified",
            "Routing does not yet query live hardware availability or loaded Qwen session state",
            "Tier 1 (small Qwen) vs Tier 2 (stronger Qwen) distinction is not yet modeled",
        ],
    },
    {
        "subsystem_id": "agent_runtime",
        "domain": "Agent Foundations",
        "name": "Agent Contracts, Roles & Discovery Specialists",
        "status": SubsystemStatus.PARTIAL,
        "files": [
            "packages/agent_orchestration/agent_contracts.py",
            "packages/agent_orchestration/task_assignment.py",
            "packages/network_orchestration/specialist_orchestrator.py",
            "packages/network_orchestration/specialist_selection.py",
            "packages/network_orchestration/task_router.py",
            "packages/network_orchestration/master_orchestrator.py",
        ],
        "api_routes": [
            "apps/control-plane/app/agent_contracts_routes.py",
            "apps/control-plane/app/agent_observatory_routes.py",
            "apps/control-plane/app/agent_task_detail_routes.py",
        ],
        "data_contracts": [
            "packages/common_models/agent_contracts.py",
            "packages/common_models/agent_task_detail.py",
        ],
        "current_capabilities": [
            "Typed input/output validation, least-privilege tool permission scopes, file ownership conflict policies",
            "Independent review role enforcing separation of duties",
            "7 Discovery specialist systems (FRONTIER, EVIDENCE, FAILURE_LAB, PATTERN, AFTERMATH, HUMANITY_ATLAS, GHOST)",
            "MasterOrchestrator explicit state machine for investigation and engineering domains",
        ],
        "known_limitations": [
            "No unified 11-role versioned agent registry mapping Orchestrator..Evaluator with memory_scope and model_policy",
            "Discovery specialists use default stub handlers unless externally injected",
            "No dynamic subagent creation, parent-child task DAG execution, or cancellation propagation",
        ],
    },
    {
        "subsystem_id": "mds_workflows",
        "domain": "Workflow Durability",
        "name": "MDS Workflow Engine & Durable Recovery",
        "status": SubsystemStatus.IMPLEMENTED,
        "files": [
            "packages/network_orchestration/mds_workflow_engine.py",
            "workers/jobs/workflow_durability.py",
            "workers/foundry/run_orchestrator.py",
        ],
        "api_routes": [
            "apps/control-plane/app/workflow_durability_routes.py",
            "apps/control-plane/app/jobs_routes.py",
        ],
        "data_contracts": ["packages/common_models/workflow_durability.py"],
        "current_capabilities": [
            "SQLite WAL 7-stage MDS workflow state machine (BOOTSTRAP..LEARN) with idempotency, pause/resume/cancel, dead-letter",
            "SQLAlchemy-backed durable workflow engine supporting local SQLite and RDS/SQS semantics with crash reconciliation",
            "Approval gating and budget tracking per project",
        ],
        "known_limitations": [
            "Three separate workflow engines (UnifiedMDSWorkflowEngine, workflow_durability, MasterOrchestrator) with divergent state enums",
            "Agent execution runtime (IA-03) and subagent parent-child tasks (IA-04) are not yet bound to MDS persistence",
        ],
    },
    {
        "subsystem_id": "context_and_memory",
        "domain": "Context & Memory",
        "name": "Context Pack Builder & Multi-Store Memory",
        "status": SubsystemStatus.PARTIAL,
        "files": [
            "workers/intelligence/context_retrieval.py",
            "workers/intelligence/context_pack_builder.py",
            "workers/intelligence/hybrid_retrieval.py",
            "workers/intelligence/durable_memory.py",
            "workers/intelligence/memory_lifecycle.py",
            "packages/discovery_memory/store.py",
            "packages/dscvrysrch/research_memory.py",
        ],
        "api_routes": [
            "apps/control-plane/app/context_pack_routes.py",
            "apps/control-plane/app/memory_routes.py",
            "apps/control-plane/app/engineering_memory_ui_routes.py",
        ],
        "data_contracts": [
            "packages/common_models/context_pack.py",
            "packages/common_models/engineering_memory.py",
        ],
        "current_capabilities": [
            "AST symbol extraction, provenance-backed ContextPackBuilder with token budgeting and excluded-item tracking",
            "SQLite DurableEngineeringMemory with verification flags, confidence, scopes, and supersession",
            "Versioned in-memory ResearchMemoryStore preventing silent promotion of modified entries",
        ],
        "known_limitations": [
            "Three fragmented memory stores (DurableEngineeringMemory, discovery_memory.store, dscvrysrch.research_memory)",
            "Missing unified 7-domain Shared Memory facade (Research, Software, Project, Agent, Model, Execution, Evaluation)",
            "Context pack persistence and cross-product freshness checks need unification in IA-11/IA-12",
        ],
    },
    {
        "subsystem_id": "tools_and_security",
        "domain": "Tools & Security",
        "name": "MCP Server, Execution Sandbox & Approval Gates",
        "status": SubsystemStatus.PARTIAL,
        "files": [
            "packages/envior_mcp/adapter.py",
            "packages/envior_mcp/server.py",
            "workers/security/approval_gates.py",
            "workers/security/execution_sandbox.py",
            "workers/security/runtime_isolation_hardening.py",
            "workers/security/secrets_management.py",
            "packages/common_models/permission_boundaries.py",
        ],
        "api_routes": ["apps/control-plane/app/runtime_isolation_routes.py"],
        "data_contracts": [
            "packages/common_models/permission_boundaries.py",
            "packages/common_models/runtime_isolation.py",
        ],
        "current_capabilities": [
            "JSON-RPC 2.0 stdio MCP server with explicit ALLOWED_TOOLS allowlist",
            "Execution sandbox blocking shell bypass binaries, symlink escapes, and prompt injection patterns",
            "Server-side human ApprovalGateEnforcer for production, spending, sensitive data, external side effects",
            "Least-privilege PermissionBoundary and capability enforcement",
        ],
        "known_limitations": [
            "No centralized Tool Broker uniting Git, file, browser, code execution, test, and MCP tools under one schema/audit layer",
            "Secret redaction regexes are duplicated between model_gateway.py and model_routing.py",
        ],
    },
    {
        "subsystem_id": "verification_and_eval",
        "domain": "Evaluation & Learning",
        "name": "Independent Verifier, Benchmarks & Learning Loop",
        "status": SubsystemStatus.PARTIAL,
        "files": [
            "workers/testing/independent_product_verifier.py",
            "workers/testing/evidence_contract_verifier.py",
            "workers/testing/independent_eval.py",
            "workers/intelligence/model_evaluation.py",
            "workers/intelligence/comparative_evaluation.py",
            "workers/intelligence/learning_loop.py",
            "workers/intelligence/learning_flywheel.py",
        ],
        "api_routes": [
            "apps/control-plane/app/verification_center_routes.py",
            "apps/control-plane/app/engineering_benchmark_routes.py",
            "apps/control-plane/app/learning_flywheel_routes.py",
        ],
        "data_contracts": [
            "packages/common_models/verification_center.py",
            "packages/common_models/learning_flywheel.py",
        ],
        "current_capabilities": [
            "14-gate IndependentProductVerifier with EvidenceContractVerifier preventing health-only false passes",
            "IndependentBuildEvaluator rejecting self-certification (generator_process_id == evaluator_process_id)",
            "HeldOutTask model evaluation harness and comparative evaluation modules",
        ],
        "known_limitations": [
            "No Qwen-specific 10-category local benchmark suite measuring TTFT, tokens/sec, RAM, and tool-call accuracy (IA-07)",
            "No unified Independent Agent Evaluation Framework separating per-task agent metrics from build gates (IA-17)",
            "Learning loop does not yet run controlled A/B baseline experiments before promoting prompt/routing changes (IA-19)",
        ],
    },
    {
        "subsystem_id": "dscvrysrch_integration",
        "domain": "Cross-Product Integration",
        "name": "DscvrySrch <-> ENVIOR Integration Boundary",
        "status": SubsystemStatus.IMPLEMENTED,
        "files": [
            "workers/intelligence/discovery_envior_integration.py",
            "packages/envior_integration/handoff_contract.py",
            "packages/envior_integration/adapter.py",
            "packages/dscvrysrch/app.py",
            "packages/discovery_contracts/api_contracts.py",
        ],
        "api_routes": [
            "apps/control-plane/app/discovery_integration_routes.py",
            "apps/control-plane/app/discovery_routes.py",
        ],
        "data_contracts": [
            "packages/common_models/discovery_envior_integration.py",
            "packages/discovery_contracts/models.py",
        ],
        "current_capabilities": [
            "Versioned ProjectRequirementEvidencePackage with shared source/claim IDs and provenance hashes",
            "EnviorIntegrationGateway enforcing semver compatibility, tenant isolation, and staging_candidate quarantine",
            "Bounded retry, idempotency keys, trace context propagation, and explicit live/simulated/disconnected modes",
        ],
        "known_limitations": [
            "DscvrySrch and ENVIOR do not yet share a unified runtime service facade or model session manager (IA-15)",
            "Bi-directional ENVIOR -> DscvrySrch follow-up research request loop needs standardization (IA-16)",
        ],
    },
)


def _build_reuse_matrix() -> list[ReuseExtensionEntry]:
    return [
        ReuseExtensionEntry(
            capability_area="Model Registry & Policy",
            existing_component="workers/intelligence/model_registry.py + model_routing.py",
            decision=ReuseDecision.EXTEND,
            target_pr="IA-05",
            rationale="Extend ModelEntry with Qwen family/version, quantization, memory estimates, and hardware compatibility instead of building a parallel registry.",
        ),
        ReuseExtensionEntry(
            capability_area="Local Ollama Inference Adapter",
            existing_component="workers/intelligence/model_gateway.py",
            decision=ReuseDecision.EXTEND,
            target_pr="IA-06",
            rationale="Extend make_ollama_provider with health checks, /api/tags discovery, streaming, structured outputs, cancellation, and fix Gemini default model discrepancy.",
        ),
        ReuseExtensionEntry(
            capability_area="Model Routing",
            existing_component="workers/intelligence/adaptive_router.py + model_routing.py + intelligent_routing.py",
            decision=ReuseDecision.CONSOLIDATE,
            target_pr="IA-10",
            rationale="Consolidate three overlapping routers around AdaptiveModelRouter + 4-tier Qwen policies (Tier 0 deterministic, Tier 1 small Qwen, Tier 2 strong Qwen, Tier 3 escalation).",
        ),
        ReuseExtensionEntry(
            capability_area="Model Session & Hardware Scheduling",
            existing_component="(none)",
            decision=ReuseDecision.BUILD_NEW,
            target_pr="IA-08 / IA-09",
            rationale="No loaded-model session manager or RAM/GPU-aware scheduler exists; required to share one local Qwen instance across logical agents on 32 GB RAM / Radeon 840M.",
        ),
        ReuseExtensionEntry(
            capability_area="Agent Contracts & Roles",
            existing_component="packages/agent_orchestration/agent_contracts.py + specialist_orchestrator.py",
            decision=ReuseDecision.EXTEND,
            target_pr="IA-02",
            rationale="Reuse existing contract validation, file ownership, and 7 Discovery specialists; add versioned registry for all 11 core logical roles.",
        ),
        ReuseExtensionEntry(
            capability_area="Agent Lifecycle & Dynamic Subagents",
            existing_component="packages/agent_orchestration/task_assignment.py + mds_workflow_engine.py",
            decision=ReuseDecision.EXTEND,
            target_pr="IA-03 / IA-04",
            rationale="Bind standardized agent execution lifecycle and parent-child subagent DAGs onto existing MDS durable persistence without creating a new workflow engine.",
        ),
        ReuseExtensionEntry(
            capability_area="Context Engineering",
            existing_component="workers/intelligence/context_pack_builder.py + context_retrieval.py",
            decision=ReuseDecision.EXTEND,
            target_pr="IA-11",
            rationale="Reuse AST symbol extraction and token-budgeted ContextPackBuilder; add cross-domain retrieval, deduplication, compression, and package persistence.",
        ),
        ReuseExtensionEntry(
            capability_area="Shared Intelligence Memory",
            existing_component="workers/intelligence/durable_memory.py + discovery_memory/store.py + dscvrysrch/research_memory.py",
            decision=ReuseDecision.CONSOLIDATE,
            target_pr="IA-12",
            rationale="Unify access behind a 7-domain Shared Memory facade preserving provenance, verification status, supersession, and product-level boundaries.",
        ),
        ReuseExtensionEntry(
            capability_area="Tool Broker & Execution Isolation",
            existing_component="packages/envior_mcp/ + workers/security/execution_sandbox.py + approval_gates.py",
            decision=ReuseDecision.EXTEND,
            target_pr="IA-13 / IA-14",
            rationale="Wrap existing MCP adapter, sandbox, and ApprovalGateEnforcer in a centralized Tool Broker with unified schema validation and audit trails.",
        ),
        ReuseExtensionEntry(
            capability_area="DscvrySrch <-> ENVIOR Integration",
            existing_component="workers/intelligence/discovery_envior_integration.py + packages/envior_integration/",
            decision=ReuseDecision.EXTEND,
            target_pr="IA-15 / IA-16",
            rationale="Reuse existing versioned handoff package and quarantine gateway; add shared runtime service binding and ENVIOR -> DscvrySrch research requests.",
        ),
        ReuseExtensionEntry(
            capability_area="Independent Verification & Learning",
            existing_component="workers/testing/independent_product_verifier.py + independent_eval.py + model_evaluation.py",
            decision=ReuseDecision.EXTEND,
            target_pr="IA-07 / IA-17 / IA-18 / IA-19",
            rationale="Reuse anti-self-certification and held-out benchmark primitives; add Qwen 10-task benchmark, agent evaluator, performance profiles, and controlled learning experiments.",
        ),
    ]


def _build_overlaps() -> list[OverlapFinding]:
    return [
        OverlapFinding(
            overlap_id="OVL-01",
            area="Model Routing",
            overlapping_modules=[
                "workers/intelligence/model_routing.py",
                "workers/intelligence/intelligent_routing.py",
                "workers/intelligence/adaptive_router.py",
            ],
            impact="Three separate router implementations with diverging candidate schemas and tier semantics.",
            consolidation_plan="Designate AdaptiveModelRouter as the canonical policy router backed by ModelRegistry and 4-tier Qwen rules; keep TieredModelRouter as a thin compatibility facade.",
            target_pr="IA-10",
        ),
        OverlapFinding(
            overlap_id="OVL-02",
            area="Secret Redaction",
            overlapping_modules=[
                "workers/intelligence/model_gateway.py",
                "workers/intelligence/model_routing.py",
                "workers/security/secrets_management.py",
            ],
            impact="Duplicate regex sets with inconsistent coverage (e.g., Bearer tokens and key=value patterns missing in model_gateway.py).",
            consolidation_plan="Consolidate prompt and log redaction into one shared utility imported by gateway, router, and tool broker.",
            target_pr="IA-06",
        ),
        OverlapFinding(
            overlap_id="OVL-03",
            area="Workflow State Machines",
            overlapping_modules=[
                "packages/network_orchestration/mds_workflow_engine.py",
                "workers/jobs/workflow_durability.py",
                "packages/network_orchestration/master_orchestrator.py",
            ],
            impact="Three durable/stateful workflow engines with overlapping pause/resume/cancel and state transition logic.",
            consolidation_plan="Bind Agent Lifecycle Manager (IA-03) to existing MDS/workflow_durability persistence rather than introducing a fourth workflow engine.",
            target_pr="IA-03",
        ),
        OverlapFinding(
            overlap_id="OVL-04",
            area="Memory Stores",
            overlapping_modules=[
                "workers/intelligence/durable_memory.py",
                "packages/discovery_memory/store.py",
                "packages/dscvrysrch/research_memory.py",
            ],
            impact="Fragmented schemas and in-memory vs SQLite storage hinder shared provenance queries across ENVIOR and DscvrySrch.",
            consolidation_plan="Expose a unified 7-domain Shared Intelligence Memory interface backed by durable storage while keeping domain isolation.",
            target_pr="IA-12",
        ),
        OverlapFinding(
            overlap_id="OVL-05",
            area="Discovery-to-ENVIOR Handoff Contracts",
            overlapping_modules=[
                "packages/envior_integration/handoff_contract.py",
                "workers/intelligence/discovery_envior_integration.py",
            ],
            impact="Two handoff modules exist for research-to-engineering transfer.",
            consolidation_plan="Standardize on versioned ProjectRequirementEvidencePackage and extend for bidirectional ENVIOR -> DscvrySrch research requests.",
            target_pr="IA-16",
        ),
    ]


def _build_gaps() -> list[ArchitectureGap]:
    return [
        ArchitectureGap(
            gap_id="GAP-01",
            area="Model Policy Discrepancy",
            description="workers/intelligence/model_gateway.py defaults make_gemini_provider() to 'gemini-2.5-flash', which is not in model_routing.ALLOWED_REMOTE_MODELS.",
            severity=RiskSeverity.HIGH,
            target_pr="IA-06",
        ),
        ArchitectureGap(
            gap_id="GAP-02",
            area="Qwen Capability Profiles",
            description="ModelRegistry lacks Qwen family/version, quantization, parameter count, memory estimate, tool-calling, structured-output, and runtime availability separation.",
            severity=RiskSeverity.CRITICAL,
            target_pr="IA-05",
        ),
        ArchitectureGap(
            gap_id="GAP-03",
            area="Local Qwen Inference Adapter",
            description="Ollama adapter lacks /api/tags model discovery, health checks, streaming, structured JSON schema output, normalized errors, and request cancellation.",
            severity=RiskSeverity.CRITICAL,
            target_pr="IA-06",
        ),
        ArchitectureGap(
            gap_id="GAP-04",
            area="Model Session & Hardware Scheduler",
            description="No Model Session Manager or RAM/GPU-aware scheduler exists to share one loaded Qwen instance across logical agents without OOM on 32 GB RAM / Radeon 840M.",
            severity=RiskSeverity.CRITICAL,
            target_pr="IA-08",
        ),
        ArchitectureGap(
            gap_id="GAP-05",
            area="Dynamic Subagent Delegation",
            description="No orchestrator protocol for dynamic subagent spawning, parent-child DAG scheduling, isolated context handoffs, and subtask cancellation.",
            severity=RiskSeverity.CRITICAL,
            target_pr="IA-04",
        ),
        ArchitectureGap(
            gap_id="GAP-06",
            area="Centralized Tool Broker",
            description="Tools are split across envior_mcp, sandbox, and worker modules without a single broker enforcing schemas, least-privilege permissions, timeouts, and task-linked audit logs.",
            severity=RiskSeverity.CRITICAL,
            target_pr="IA-13",
        ),
        ArchitectureGap(
            gap_id="GAP-07",
            area="Independent Agent Evaluation & Evidence Learning",
            description="No 10-task Qwen benchmark harness, independent per-agent evaluator, or controlled A/B learning promotion loop.",
            severity=RiskSeverity.HIGH,
            target_pr="IA-07",
        ),
    ]


def _build_pr_dependency_graph() -> list[PRDependencyNode]:
    return [
        PRDependencyNode(
            pr_id="IA-01",
            title="Existing Intelligence Architecture Audit",
            phase="Phase 0",
            priority="Critical",
            dependencies=[],
        ),
        PRDependencyNode(
            pr_id="IA-02",
            title="Standardized Agent Contract System",
            phase="Phase 1",
            priority="Critical",
            dependencies=["IA-01"],
        ),
        PRDependencyNode(
            pr_id="IA-03",
            title="Agent Lifecycle and Execution Manager",
            phase="Phase 1",
            priority="Critical",
            dependencies=["IA-02"],
        ),
        PRDependencyNode(
            pr_id="IA-04",
            title="Dynamic Subagent Delegation",
            phase="Phase 1",
            priority="Critical",
            dependencies=["IA-02", "IA-03"],
        ),
        PRDependencyNode(
            pr_id="IA-05",
            title="Qwen Model Registry and Capability Profiles",
            phase="Phase 2",
            priority="Critical",
            dependencies=["IA-01"],
        ),
        PRDependencyNode(
            pr_id="IA-06",
            title="Local Qwen Inference Adapter",
            phase="Phase 2",
            priority="Critical",
            dependencies=["IA-05"],
        ),
        PRDependencyNode(
            pr_id="IA-07",
            title="Local Model Benchmark Harness",
            phase="Phase 2",
            priority="High",
            dependencies=["IA-06"],
        ),
        PRDependencyNode(
            pr_id="IA-08",
            title="Model Session Manager",
            phase="Phase 2",
            priority="Critical",
            dependencies=["IA-06", "IA-07"],
        ),
        PRDependencyNode(
            pr_id="IA-09",
            title="Hardware-Aware Resource Scheduler",
            phase="Phase 2",
            priority="High",
            dependencies=["IA-08"],
        ),
        PRDependencyNode(
            pr_id="IA-10",
            title="Task-Based Model Routing",
            phase="Phase 3",
            priority="Critical",
            dependencies=["IA-05", "IA-07", "IA-08"],
        ),
        PRDependencyNode(
            pr_id="IA-11",
            title="Context Retrieval and Assembly Engine",
            phase="Phase 3",
            priority="Critical",
            dependencies=["IA-02", "IA-10"],
        ),
        PRDependencyNode(
            pr_id="IA-12",
            title="Shared Intelligence Memory Integration",
            phase="Phase 3",
            priority="Critical",
            dependencies=["IA-11"],
        ),
        PRDependencyNode(
            pr_id="IA-13",
            title="Centralized Tool Broker",
            phase="Phase 4",
            priority="Critical",
            dependencies=["IA-02", "IA-03"],
        ),
        PRDependencyNode(
            pr_id="IA-14",
            title="Execution Isolation and Permission Enforcement",
            phase="Phase 4",
            priority="Critical",
            dependencies=["IA-13"],
        ),
        PRDependencyNode(
            pr_id="IA-15",
            title="Shared Intelligence Service Integration",
            phase="Phase 5",
            priority="Critical",
            dependencies=["IA-03", "IA-10", "IA-11", "IA-12", "IA-13"],
        ),
        PRDependencyNode(
            pr_id="IA-16",
            title="Research-to-Engineering Handoff",
            phase="Phase 5",
            priority="Critical",
            dependencies=["IA-15"],
        ),
        PRDependencyNode(
            pr_id="IA-17",
            title="Independent Agent Evaluation Framework",
            phase="Phase 6",
            priority="Critical",
            dependencies=["IA-03", "IA-11", "IA-13"],
        ),
        PRDependencyNode(
            pr_id="IA-18",
            title="Model and Agent Performance Profiles",
            phase="Phase 6",
            priority="High",
            dependencies=["IA-07", "IA-17"],
        ),
        PRDependencyNode(
            pr_id="IA-19",
            title="Evidence-Based Learning Engine",
            phase="Phase 6",
            priority="Critical",
            dependencies=["IA-12", "IA-17", "IA-18"],
        ),
    ]


def _build_risk_register() -> list[RiskRegisterEntry]:
    return [
        RiskRegisterEntry(
            risk_id="RSK-01",
            title="Local Memory Exhaustion on 32 GB RAM / Radeon 840M",
            severity=RiskSeverity.CRITICAL,
            description="Loading multiple Qwen instances or one model per logical agent would exhaust RAM/VRAM and destabilize the host.",
            mitigation="Enforce single active local Qwen session by default in IA-08 and conservative RAM thresholds in IA-09.",
            owner_pr="IA-08",
        ),
        RiskRegisterEntry(
            risk_id="RSK-02",
            title="Duplicate Runtime Divergence",
            severity=RiskSeverity.HIGH,
            description="Existing overlap across 3 routers, 3 workflow engines, and 3 memory stores risks inconsistent behavior if extended independently.",
            mitigation="Follow the Reuse-vs-Extension matrix: consolidate routers in IA-10, bind agents to MDS in IA-03, and unify memory facade in IA-12.",
            owner_pr="IA-10",
        ),
        RiskRegisterEntry(
            risk_id="RSK-03",
            title="Remote Model Policy Bypass",
            severity=RiskSeverity.HIGH,
            description="model_gateway.make_gemini_provider defaults to 'gemini-2.5-flash' outside ALLOWED_REMOTE_MODELS, and redaction differs from model_routing.",
            mitigation="Route all remote calls through validate_remote_model and a single shared secret redactor in IA-06.",
            owner_pr="IA-06",
        ),
        RiskRegisterEntry(
            risk_id="RSK-04",
            title="Unverified Knowledge Promotion",
            severity=RiskSeverity.HIGH,
            description="Model-generated outputs or synthetic Discovery stubs could be promoted into trusted engineering memory or capability catalog.",
            mitigation="Preserve staging_candidate quarantine, require independent verification in IA-17, and block self-certification.",
            owner_pr="IA-17",
        ),
        RiskRegisterEntry(
            risk_id="RSK-05",
            title="Unauthorized Tool or Workspace Access",
            severity=RiskSeverity.CRITICAL,
            description="Parallel subagents or unbrokered tool calls could overwrite sibling files or execute unrestricted host commands.",
            mitigation="Enforce file ownership claims, centralized Tool Broker permissions (IA-13), sandbox isolation, and ApprovalGateEnforcer (IA-14).",
            owner_pr="IA-13",
        ),
    ]


def run_intelligence_architecture_audit(
    repo_root: Path | None = None,
    *,
    baseline_tests: BaselineTestSummary | None = None,
) -> IntelligenceArchitectureAuditReport:
    """Execute a live, file-verified PR IA-01 audit against the ENVIOR repository."""
    root = (repo_root or Path(__file__).resolve().parents[2]).resolve()

    registry = build_default_model_registry()
    local_models = sorted(m.model_id for m in registry.list_models(local_only=True))
    remote_models = sorted(m.model_id for m in registry.list_models(local_only=False))

    qwen_inventory = QwenInventorySummary(
        ollama_default_env_model="qwen4 (via ENVIOR_LOCAL_MODEL in workers/intelligence/model_gateway.py)",
        registered_local_models=local_models,
        registered_remote_models=remote_models,
        allowed_planning_model=ALLOWED_PLANNING_MODEL,
        allowed_task_model=ALLOWED_TASK_MODEL,
        gateway_gemini_default_discrepancy=(
            "workers/intelligence/model_gateway.py defaults ENVIOR_GEMINI_MODEL to "
            f"'gemini-2.5-flash', outside ALLOWED_REMOTE_MODELS={sorted(ALLOWED_REMOTE_MODELS)}."
        ),
        missing_qwen_capabilities=[
            "Qwen family/version, parameter size, and quantization metadata",
            "RAM/VRAM memory estimates and hardware compatibility checks",
            "Verified tool-calling and structured-output benchmark flags",
            "Runtime availability discovery (/api/tags) separate from registry presence",
        ],
    )

    subsystems: list[SubsystemAuditRecord] = []
    for spec in _RAW_SUBSYSTEM_SPECS:
        verified: list[str] = []
        missing: list[str] = []
        for rel in spec["files"]:
            if (root / rel).exists():
                verified.append(rel)
            else:
                missing.append(rel)
        subsystems.append(
            SubsystemAuditRecord(
                subsystem_id=spec["subsystem_id"],
                domain=spec["domain"],
                name=spec["name"],
                status=spec["status"],
                files=list(spec["files"]),
                existing_files_verified=verified,
                missing_files=missing,
                api_routes=list(spec["api_routes"]),
                data_contracts=list(spec["data_contracts"]),
                current_capabilities=list(spec["current_capabilities"]),
                known_limitations=list(spec["known_limitations"]),
            )
        )

    reused_l3 = {
        cap: dict(AGENT_L3_CAPABILITIES[cap])
        for cap in REQUIRED_L3_CAPABILITIES
        if cap in AGENT_L3_CAPABILITIES
    }

    return IntelligenceArchitectureAuditReport(
        repo_root=str(root),
        reused_l3_capabilities=reused_l3,
        qwen_inventory=qwen_inventory,
        specialist_systems=[s.value for s in SpecialistSystem],
        subsystems=subsystems,
        reuse_matrix=_build_reuse_matrix(),
        overlaps=_build_overlaps(),
        gaps=_build_gaps(),
        pr_dependency_graph=_build_pr_dependency_graph(),
        risk_register=_build_risk_register(),
        baseline_tests=baseline_tests,
    )


def render_markdown_report(report: IntelligenceArchitectureAuditReport) -> str:
    """Render the PR IA-01 audit report as a structured Markdown document."""
    lines: list[str] = [
        "# PR IA-01 — Existing Intelligence Architecture Audit",
        "",
        f"- **Generated (UTC):** `{report.generated_at}`",
        f"- **Repository Root:** `{report.repo_root}`",
        f"- **Subsystems Audited:** `{len(report.subsystems)}`",
        f"- **L3 Capabilities Reused:** `{len(report.reused_l3_capabilities)}`",
        "",
        "## 1. Existing Architecture Inventory",
        "",
        "### 1.1 Qwen & Model Policy Snapshot",
        f"- **Ollama Gateway Default:** `{report.qwen_inventory.ollama_default_env_model}`",
        f"- **Registered Local Models:** `{', '.join(report.qwen_inventory.registered_local_models)}`",
        f"- **Registered Remote Models:** `{', '.join(report.qwen_inventory.registered_remote_models)}`",
        f"- **Allowed Planning / Task Models:** `{report.qwen_inventory.allowed_planning_model}` / `{report.qwen_inventory.allowed_task_model}`",
        f"- **Policy Discrepancy:** {report.qwen_inventory.gateway_gemini_default_discrepancy}",
        f"- **Discovery Specialist Systems ({len(report.specialist_systems)}):** `{', '.join(report.specialist_systems)}`",
        "",
        "### 1.2 Subsystem Inventory",
        "",
        "| Subsystem | Domain | Status | Verified Files | Key Limitations |",
        "|---|---|---|---:|---|",
    ]
    for sub in report.subsystems:
        lim = sub.known_limitations[0] if sub.known_limitations else "None"
        lines.append(
            f"| `{sub.subsystem_id}` ({sub.name}) | {sub.domain} | `{sub.status.value}` "
            f"| {len(sub.existing_files_verified)}/{len(sub.files)} | {lim} |"
        )

    lines.extend(
        [
            "",
            "## 2. Reuse-versus-Extension Matrix",
            "",
            "| Capability Area | Existing Component | Decision | Target PR | Rationale |",
            "|---|---|---|---|---|",
        ]
    )
    for row in report.reuse_matrix:
        lines.append(
            f"| {row.capability_area} | `{row.existing_component}` | `{row.decision.value}` "
            f"| `{row.target_pr}` | {row.rationale} |"
        )

    lines.extend(
        [
            "",
            "## 3. Dependency Diagram",
            "",
            "```mermaid",
            "flowchart TD",
        ]
    )
    for node in report.pr_dependency_graph:
        safe_title = node.title.replace('"', "'")
        lines.append(f'    {node.pr_id.replace("-", "_")}["{node.pr_id}: {safe_title}"]')
        for dep in node.dependencies:
            lines.append(f"    {dep.replace('-', '_')} --> {node.pr_id.replace('-', '_')}")
    lines.extend(["```", ""])

    lines.extend(
        [
            "## 4. Gap Analysis & Overlapping Components",
            "",
            "### 4.1 Duplicate / Overlapping Components",
            "",
            "| ID | Area | Overlapping Modules | Target PR | Consolidation Plan |",
            "|---|---|---|---|---|",
        ]
    )
    for ovl in report.overlaps:
        mods = ", ".join(f"`{m}`" for m in ovl.overlapping_modules)
        lines.append(
            f"| `{ovl.overlap_id}` | {ovl.area} | {mods} | `{ovl.target_pr}` | {ovl.consolidation_plan} |"
        )

    lines.extend(
        [
            "",
            "### 4.2 Missing Infrastructure & Discrepancies",
            "",
            "| Gap ID | Area | Severity | Target PR | Description |",
            "|---|---|---|---|---|",
        ]
    )
    for gap in report.gaps:
        lines.append(
            f"| `{gap.gap_id}` | {gap.area} | `{gap.severity.value}` | `{gap.target_pr}` | {gap.description} |"
        )

    lines.extend(
        [
            "",
            "## 5. Technical Implementation Plan",
            "",
            "| PR | Phase | Priority | Dependencies | Title |",
            "|---|---|---|---|---|",
        ]
    )
    for node in report.pr_dependency_graph:
        deps = ", ".join(node.dependencies) if node.dependencies else "None"
        lines.append(f"| `{node.pr_id}` | {node.phase} | {node.priority} | {deps} | {node.title} |")

    lines.extend(
        [
            "",
            "## 6. Risk Register",
            "",
            "| Risk ID | Severity | Owner PR | Title | Mitigation |",
            "|---|---|---|---|---|",
        ]
    )
    for risk in report.risk_register:
        lines.append(
            f"| `{risk.risk_id}` | `{risk.severity.value}` | `{risk.owner_pr}` | {risk.title} | {risk.mitigation} |"
        )

    lines.extend(["", "## 7. Baseline Test Report", ""])
    if report.baseline_tests is None:
        lines.append("_Baseline test execution not attached to this report instance._")
    else:
        bt = report.baseline_tests
        lines.extend(
            [
                f"- **Command:** `{bt.command}`",
                f"- **Suites Executed:** `{bt.suites_executed}`",
                f"- **Passed:** `{bt.passed}` | **Failed:** `{bt.failed}` | **Skipped:** `{bt.skipped}` | **Errors:** `{bt.errors}`",
                f"- **Duration:** `{bt.duration_seconds:.2f}s`",
            ]
        )
        if bt.known_failures:
            lines.append("- **Known Failures:**")
            for fail in bt.known_failures:
                lines.append(f"  - {fail}")
        else:
            lines.append("- **Known Failures:** None")

    return "\n".join(lines) + "\n"
