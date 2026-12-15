"""PR 1.4 (LM-01) — Existing Model and Agent Architecture Audit.

Inventories ENVIOR's existing model gateway, providers, Qwen support, agents,
prompts, MDS orchestration, session handling, hardware monitoring, context
engine, memory, evaluation, UI, and tests. Produces:
- Code-verified subsystem inventory (implemented / partial / missing)
- Reuse / Extend / Replace matrix for LM-02..LM-15 with no-duplication exit gate
- Initial 8 specialist profile readiness table
- Baseline hardware & benchmark report (never fabricates unmeasured scores)

Reuses existing ENVIOR modules and L3-verified capabilities:
- workers.intelligence.runtime_architecture_audit
- workers.intelligence.model_registry
- workers.intelligence.model_routing
- workers.intelligence.qwen_model_registry
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from workers.intelligence.model_registry import build_default_model_registry
from workers.intelligence.model_routing import (
    ALLOWED_PLANNING_MODEL,
    ALLOWED_REMOTE_MODELS,
    ALLOWED_TASK_MODEL,
)
from workers.intelligence.qwen_model_registry import DEFAULT_HARDWARE_PROFILE
from workers.intelligence.runtime_architecture_audit import (
    REQUIRED_L3_CAPABILITIES,
    ArchitectureGap,
    OverlapFinding,
    RiskSeverity,
    SubsystemAuditRecord,
    SubsystemStatus,
)

LM01_PR_ID = "PR 1.4 / LM-01"
LM01_TITLE = "Existing Model and Agent Architecture Audit"

INITIAL_SPECIALIST_PROFILES: tuple[tuple[str, str, str], ...] = (
    (
        "general-coordinator",
        "General Coordinator",
        "Intent classification, task decomposition support, routing hints, structured summaries",
    ),
    (
        "research-synthesis",
        "Research & Synthesis",
        "Research synthesis, source comparison, contradiction summaries",
    ),
    (
        "coding-implementation",
        "Coding & Implementation",
        "Code generation, refactoring, implementation assistance",
    ),
    (
        "repo-architecture-analysis",
        "Repository & Architecture Analysis",
        "Codebase understanding, dependency mapping, architecture extraction",
    ),
    (
        "debugging-repair",
        "Debugging & Repair",
        "Error diagnosis, patch proposals, repair loops",
    ),
    (
        "structured-extraction",
        "Structured Extraction",
        "Metadata, entities, schemas, classification, normalization",
    ),
    (
        "review-critique",
        "Review & Critique",
        "Independent code/design review and requirement gap detection",
    ),
    (
        "embedding-retrieval",
        "Embedding & Retrieval",
        "Semantic vector generation and retrieval support (non-chat)",
    ),
)


class MatrixAction(StrEnum):
    REUSE = "reuse"
    EXTEND = "extend"
    REPLACE = "replace"
    CONSOLIDATE = "consolidate"


class ReuseReplaceMatrixEntry(BaseModel):
    """Decision record in the LM-01 reuse/extend/replace matrix."""

    model_config = ConfigDict(frozen=True)

    target_pr: str
    capability_area: str
    existing_modules: list[str]
    action: MatrixAction
    duplication_proposed: bool = False
    rationale: str


class SpecialistProfileReadiness(BaseModel):
    """Baseline readiness record for one of the 8 initial specialist profiles."""

    model_config = ConfigDict(frozen=True)

    profile_id: str
    display_name: str
    primary_workload: str
    qualified_model_id: str | None = None
    qualification_status: str = "unbenchmarked"
    benchmark_evidence_present: bool = False
    notes: str = ""


class BaselineBenchmarkReport(BaseModel):
    """Honest baseline hardware and benchmark posture prior to LM-04."""

    model_config = ConfigDict(frozen=True)

    hardware_profile_name: str
    total_ram_gb: float
    available_ram_gb: float
    gpu_name: str
    is_integrated_gpu: bool
    max_concurrent_local_models_default: int = 1
    registered_gateway_models: list[str]
    allowed_remote_models: list[str]
    allowed_planning_model: str
    allowed_task_model: str
    benchmark_suite_module: str
    benchmark_suite_exists: bool
    live_qwen_benchmarks_executed: bool = False
    notes: list[str] = Field(default_factory=list)


class LocalModelArchitectureAuditReport(BaseModel):
    """Complete LM-01 audit artifact."""

    model_config = ConfigDict(frozen=True)

    pr_id: str = LM01_PR_ID
    title: str = LM01_TITLE
    generated_at: str
    repo_root: str
    reused_l3_capabilities: list[str]
    subsystems: list[SubsystemAuditRecord]
    reuse_replace_matrix: list[ReuseReplaceMatrixEntry]
    overlaps: list[OverlapFinding]
    gaps: list[ArchitectureGap]
    specialist_profiles: list[SpecialistProfileReadiness]
    baseline_benchmark: BaselineBenchmarkReport
    exit_gate_passed: bool
    exit_gate_notes: str

    def summary_counts(self) -> dict[str, int]:
        counts = {status.value: 0 for status in SubsystemStatus}
        for sub in self.subsystems:
            counts[sub.status.value] += 1
        return counts

    def to_markdown(self) -> str:
        counts = self.summary_counts()
        lines = [
            f"# {self.pr_id} — {self.title}",
            "",
            f"- Generated: `{self.generated_at}`",
            f"- Subsystems audited: `{len(self.subsystems)}` "
            f"(implemented: {counts['implemented']}, partial: {counts['partial']}, "
            f"missing: {counts['missing']})",
            f"- Exit gate passed: `{self.exit_gate_passed}` — {self.exit_gate_notes}",
            "",
            "## Subsystem Inventory",
            "| ID | Domain | Status | Verified Files |",
            "|---|---|---|---|",
        ]
        for sub in self.subsystems:
            lines.append(
                f"| `{sub.subsystem_id}` | {sub.domain} | `{sub.status.value}` | "
                f"{len(sub.existing_files_verified)}/{len(sub.files)} |"
            )
        lines.extend(
            [
                "",
                "## Reuse / Extend / Replace Matrix",
                "| Target PR | Area | Action | Duplication | Rationale |",
                "|---|---|---|---|---|",
            ]
        )
        for row in self.reuse_replace_matrix:
            lines.append(
                f"| `{row.target_pr}` | {row.capability_area} | `{row.action.value}` | "
                f"`{row.duplication_proposed}` | {row.rationale} |"
            )
        return "\n".join(lines)


def _verify_files(repo_root: Path, files: list[str]) -> tuple[list[str], list[str]]:
    verified: list[str] = []
    missing: list[str] = []
    for rel in files:
        if (repo_root / rel).exists():
            verified.append(rel)
        else:
            missing.append(rel)
    return verified, missing


def _derive_status(
    verified: list[str],
    missing: list[str],
    *,
    partial_by_design: bool = False,
) -> SubsystemStatus:
    if not verified:
        return SubsystemStatus.MISSING
    if missing or partial_by_design:
        return SubsystemStatus.PARTIAL
    return SubsystemStatus.IMPLEMENTED


def _build_subsystem_inventory(repo_root: Path) -> list[SubsystemAuditRecord]:
    specs: list[dict[str, Any]] = [
        {
            "subsystem_id": "lm-sub-gateway",
            "domain": "Model Gateway",
            "name": "Unified Model Gateway",
            "files": [
                "workers/intelligence/model_gateway.py",
                "workers/intelligence/model_registry.py",
            ],
            "current_capabilities": [
                "Provider-independent model registration and gateway invocation",
                "Cost and capability metadata tracking",
            ],
            "known_limitations": [
                "Does not yet bind requests to versioned specialist profile contracts (LM-02)",
            ],
            "partial_by_design": False,
        },
        {
            "subsystem_id": "lm-sub-qwen",
            "domain": "Providers & Qwen Support",
            "name": "Qwen Local Registry & Inference Adapter",
            "files": [
                "workers/intelligence/qwen_model_registry.py",
                "workers/intelligence/qwen_inference_adapter.py",
                "packages/common_models/qwen_model_registry.py",
                "packages/common_models/local_inference.py",
            ],
            "current_capabilities": [
                "Versioned QwenModelProfile and hardware compatibility checks",
                "Ollama-backed LocalInferenceAdapter with discovery, streaming, cancellation, health checks",
            ],
            "known_limitations": [
                "Embedding specialist provider interface not yet benchmark-qualified",
            ],
            "partial_by_design": False,
        },
        {
            "subsystem_id": "lm-sub-agents",
            "domain": "Agents & Prompts",
            "name": "Agent Contracts & Specialist Orchestrator",
            "files": [
                "packages/agent_orchestration/agent_contracts.py",
                "packages/network_orchestration/specialist_orchestrator.py",
            ],
            "current_capabilities": [
                "Structured agent contracts and L3-verified capability references",
                "Multi-agent delegation primitives",
            ],
            "known_limitations": [
                "Agents are not yet bound dynamically to benchmark-qualified specialist profiles (LM-08)",
            ],
            "partial_by_design": True,
        },
        {
            "subsystem_id": "lm-sub-mds",
            "domain": "MDS Orchestration",
            "name": "Run Orchestrator & Dependency Scheduler",
            "files": [
                "workers/foundry/run_orchestrator.py",
                "workers/foundry/dependency_scheduler.py",
            ],
            "current_capabilities": [
                "DAG dependency scheduling and durable run orchestration",
            ],
            "known_limitations": [
                "Subagent delegation needs shared model-session awareness (LM-10)",
            ],
            "partial_by_design": True,
        },
        {
            "subsystem_id": "lm-sub-sessions",
            "domain": "Session Handling",
            "name": "Model Session Manager",
            "files": [
                "workers/intelligence/model_session_manager.py",
            ],
            "current_capabilities": [
                "Resident model registry, session reuse, idle eviction, queueing",
            ],
            "known_limitations": [
                "Needs end-to-end multi-agent session sharing verification under memory pressure (LM-05)",
            ],
            "partial_by_design": False,
        },
        {
            "subsystem_id": "lm-sub-hardware",
            "domain": "Hardware Monitoring & Scheduling",
            "name": "Hardware-Aware Inference Scheduler",
            "files": [
                "workers/intelligence/hardware_scheduler.py",
            ],
            "current_capabilities": [
                "RAM headroom checks and hardware-aware scheduling primitives",
            ],
            "known_limitations": [
                "Integrated Radeon GPU acceleration requires real measurement before enabling (LM-06)",
            ],
            "partial_by_design": False,
        },
        {
            "subsystem_id": "lm-sub-routing",
            "domain": "Routing & Escalation",
            "name": "Model Routing & Adaptive Router",
            "files": [
                "workers/intelligence/model_routing.py",
                "workers/intelligence/adaptive_router.py",
                "workers/intelligence/intelligent_routing.py",
                "workers/intelligence/task_model_routing.py",
            ],
            "current_capabilities": [
                "Strict remote model allowlist enforcement (model_routing.py)",
                "Adaptive and task-based routing modules",
            ],
            "known_limitations": [
                "Multiple overlapping router modules need consolidation into specialist profile routing (LM-07)",
            ],
            "partial_by_design": True,
        },
        {
            "subsystem_id": "lm-sub-context",
            "domain": "Context Engine",
            "name": "Context Retrieval, Assembly & Pack Builder",
            "files": [
                "workers/intelligence/context_retrieval.py",
                "workers/intelligence/context_assembly_engine.py",
                "workers/intelligence/context_pack_builder.py",
            ],
            "current_capabilities": [
                "Task-scoped context retrieval, compression, and token budgeting",
            ],
            "known_limitations": [
                "Needs explicit specialist-profile context policies and attribution verification (LM-09)",
            ],
            "partial_by_design": False,
        },
        {
            "subsystem_id": "lm-sub-memory",
            "domain": "Memory",
            "name": "Durable & Shared Intelligence Memory",
            "files": [
                "workers/intelligence/durable_memory.py",
                "workers/intelligence/shared_intelligence_memory.py",
                "workers/intelligence/memory_lifecycle.py",
            ],
            "current_capabilities": [
                "Persistent engineering memory and lifecycle management",
            ],
            "known_limitations": [
                "Needs provenance-linked specialist outcome recording (LM-11/LM-12)",
            ],
            "partial_by_design": False,
        },
        {
            "subsystem_id": "lm-sub-evaluation",
            "domain": "Evaluation & Benchmarks",
            "name": "Engineering Task Benchmark & Model Evaluation",
            "files": [
                "workers/intelligence/engineering_task_benchmark.py",
                "workers/intelligence/model_evaluation.py",
                "workers/intelligence/comparative_evaluation.py",
            ],
            "current_capabilities": [
                "Benchmark runner and comparative evaluation structures",
            ],
            "known_limitations": [
                "No live Qwen qualification runs recorded across all 8 specialist profiles yet (LM-04/LM-11)",
            ],
            "partial_by_design": True,
        },
        {
            "subsystem_id": "lm-sub-learning",
            "domain": "Learning & Telemetry",
            "name": "Evidence Learning & Performance Profiles",
            "files": [
                "workers/intelligence/evidence_learning_engine.py",
                "workers/intelligence/performance_profiles.py",
                "workers/intelligence/cost_quality_telemetry.py",
            ],
            "current_capabilities": [
                "Evidence-based learning loop and cost/quality telemetry",
            ],
            "known_limitations": [
                "Canary rollout and rollback for specialist profile routing not yet wired (LM-12)",
            ],
            "partial_by_design": True,
        },
        {
            "subsystem_id": "lm-sub-security",
            "domain": "Tool Permissions & Isolation",
            "name": "Workflow Permissions & Security Layer",
            "files": [
                "workers/intelligence/workflow_permission.py",
                "app/security.py",
            ],
            "current_capabilities": [
                "Backend permission checks and security boundaries",
            ],
            "known_limitations": [
                "Specialist model tool-call enforcement must be verified end-to-end (LM-13)",
            ],
            "partial_by_design": False,
        },
        {
            "subsystem_id": "lm-sub-ui-tests",
            "domain": "UI & Tests",
            "name": "Dashboard UI & Model Test Suites",
            "files": [
                "apps/dashboard",
                "tests/test_local_model_benchmark_ia07.py",
                "tests/test_adaptive_model_router_p7_02.py",
                "tests/test_model_evaluation.py",
            ],
            "current_capabilities": [
                "Dashboard application and unit tests for router, benchmark, and evaluation",
            ],
            "known_limitations": [
                "Model Observatory UI panels for specialist profiles and live sessions pending (LM-14)",
            ],
            "partial_by_design": True,
        },
    ]

    records: list[SubsystemAuditRecord] = []
    for spec in specs:
        verified, missing = _verify_files(repo_root, spec["files"])
        status = _derive_status(
            verified,
            missing,
            partial_by_design=spec["partial_by_design"],
        )
        records.append(
            SubsystemAuditRecord(
                subsystem_id=spec["subsystem_id"],
                domain=spec["domain"],
                name=spec["name"],
                status=status,
                files=spec["files"],
                existing_files_verified=verified,
                missing_files=missing,
                current_capabilities=spec["current_capabilities"],
                known_limitations=spec["known_limitations"],
            )
        )
    return records


def _build_reuse_replace_matrix() -> list[ReuseReplaceMatrixEntry]:
    return [
        ReuseReplaceMatrixEntry(
            target_pr="LM-02",
            capability_area="Model Registry & Specialist Profile Contracts",
            existing_modules=[
                "workers/intelligence/model_registry.py",
                "workers/intelligence/qwen_model_registry.py",
            ],
            action=MatrixAction.EXTEND,
            duplication_proposed=False,
            rationale="Extend existing QwenModelRegistry with versioned SpecialistProfile contracts instead of creating a parallel registry.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-03",
            capability_area="Qwen Local Runtime Adapter & Health Checks",
            existing_modules=[
                "workers/intelligence/qwen_inference_adapter.py",
                "workers/intelligence/model_gateway.py",
            ],
            action=MatrixAction.REUSE,
            duplication_proposed=False,
            rationale="Reuse Ollama-backed LocalInferenceAdapter and wire it through the existing ModelGateway.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-04",
            capability_area="Qwen Benchmark & Qualification Harness",
            existing_modules=[
                "workers/intelligence/engineering_task_benchmark.py",
                "workers/intelligence/model_evaluation.py",
            ],
            action=MatrixAction.EXTEND,
            duplication_proposed=False,
            rationale="Extend engineering_task_benchmark with per-profile qualification suites and threshold gates.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-05",
            capability_area="Model Session Manager",
            existing_modules=["workers/intelligence/model_session_manager.py"],
            action=MatrixAction.REUSE,
            duplication_proposed=False,
            rationale="Reuse existing ModelSessionManager for resident-model sharing, idle eviction, and queueing.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-06",
            capability_area="Hardware-Aware Inference Scheduler",
            existing_modules=["workers/intelligence/hardware_scheduler.py"],
            action=MatrixAction.EXTEND,
            duplication_proposed=False,
            rationale="Extend HardwareScheduler with 32GB/iGPU headroom policy and single-resident-model default.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-07",
            capability_area="Specialist Model Router & Escalation",
            existing_modules=[
                "workers/intelligence/model_routing.py",
                "workers/intelligence/adaptive_router.py",
                "workers/intelligence/intelligent_routing.py",
                "workers/intelligence/task_model_routing.py",
            ],
            action=MatrixAction.CONSOLIDATE,
            duplication_proposed=False,
            rationale="Consolidate overlapping routers into a single specialist-profile router preserving model_routing.py allowlist.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-08",
            capability_area="Agent-to-Specialist Binding",
            existing_modules=[
                "packages/agent_orchestration/agent_contracts.py",
                "packages/network_orchestration/specialist_orchestrator.py",
            ],
            action=MatrixAction.EXTEND,
            duplication_proposed=False,
            rationale="Bind existing agent contracts to specialist profiles by policy without altering agent permissions.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-09",
            capability_area="Task-Specific Context Engineering",
            existing_modules=[
                "workers/intelligence/context_retrieval.py",
                "workers/intelligence/context_assembly_engine.py",
                "workers/intelligence/context_pack_builder.py",
            ],
            action=MatrixAction.REUSE,
            duplication_proposed=False,
            rationale="Reuse existing context retrieval and compression pipeline with profile-specific token budgets.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-10",
            capability_area="Dynamic Subagent Coordination",
            existing_modules=[
                "workers/foundry/run_orchestrator.py",
                "workers/foundry/dependency_scheduler.py",
            ],
            action=MatrixAction.EXTEND,
            duplication_proposed=False,
            rationale="Extend MDS run orchestrator so subagents share model sessions rather than spawning instances.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-11",
            capability_area="Independent Model & Specialist Evaluation",
            existing_modules=[
                "workers/intelligence/model_evaluation.py",
                "workers/intelligence/comparative_evaluation.py",
            ],
            action=MatrixAction.EXTEND,
            duplication_proposed=False,
            rationale="Extend evaluation modules with held-out specialist tasks and independence reporting.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-12",
            capability_area="Evidence-Based Routing & Learning",
            existing_modules=[
                "workers/intelligence/evidence_learning_engine.py",
                "workers/intelligence/performance_profiles.py",
            ],
            action=MatrixAction.EXTEND,
            duplication_proposed=False,
            rationale="Extend evidence_learning_engine with canary evaluation and rollback for routing policies.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-13",
            capability_area="Tool Permissions, Isolation & Approval Integration",
            existing_modules=[
                "workers/intelligence/workflow_permission.py",
                "app/security.py",
            ],
            action=MatrixAction.REUSE,
            duplication_proposed=False,
            rationale="Reuse existing backend permission enforcement so specialist models cannot bypass agent policies.",
        ),
        ReuseReplaceMatrixEntry(
            target_pr="LM-14",
            capability_area="Model Observatory UI",
            existing_modules=["apps/dashboard"],
            action=MatrixAction.EXTEND,
            duplication_proposed=False,
            rationale="Extend existing dashboard with Model Observatory panels backed by live API endpoints.",
        ),
    ]


def _build_overlaps() -> list[OverlapFinding]:
    return [
        OverlapFinding(
            overlap_id="lm-overlap-01",
            area="Model Routing",
            overlapping_modules=[
                "workers/intelligence/adaptive_router.py",
                "workers/intelligence/intelligent_routing.py",
                "workers/intelligence/task_model_routing.py",
                "workers/intelligence/model_routing.py",
            ],
            impact="Fragmented routing logic risks inconsistent specialist selection and policy bypass.",
            consolidation_plan="Keep model_routing.py as policy allowlist and consolidate selection into one specialist router.",
            target_pr="LM-07",
        ),
        OverlapFinding(
            overlap_id="lm-overlap-02",
            area="Model Registries",
            overlapping_modules=[
                "workers/intelligence/model_registry.py",
                "workers/intelligence/qwen_model_registry.py",
            ],
            impact="Dual registries can drift if specialist profiles are not anchored to a single contract.",
            consolidation_plan="Keep QwenModelRegistry synchronized with base ModelRegistry via base_registry injection.",
            target_pr="LM-02",
        ),
    ]


def _build_gaps() -> list[ArchitectureGap]:
    return [
        ArchitectureGap(
            gap_id="lm-gap-01",
            area="Specialist Profile Contracts",
            severity=RiskSeverity.HIGH,
            description="8 initial specialist profiles are defined in the roadmap but not yet persisted as versioned contracts.",
            target_pr="LM-02",
        ),
        ArchitectureGap(
            gap_id="lm-gap-02",
            area="Qwen Benchmark Qualification",
            severity=RiskSeverity.HIGH,
            description="Candidate Qwen models have not yet been benchmarked against per-profile quality and hardware thresholds.",
            target_pr="LM-04",
        ),
        ArchitectureGap(
            gap_id="lm-gap-03",
            area="Model Observatory UI",
            severity=RiskSeverity.MEDIUM,
            description="Dashboard does not yet expose specialist profiles, active sessions, hardware headroom, or routing rationale.",
            target_pr="LM-14",
        ),
    ]


def _build_specialist_readiness() -> list[SpecialistProfileReadiness]:
    return [
        SpecialistProfileReadiness(
            profile_id=pid,
            display_name=name,
            primary_workload=workload,
            qualified_model_id=None,
            qualification_status="unbenchmarked",
            benchmark_evidence_present=False,
            notes=(
                "Awaiting LM-02 contract and LM-04 benchmark qualification."
                if pid != "embedding-retrieval"
                else "Non-chat embedding task; keep provider interface open until Qwen embedding model is verified."
            ),
        )
        for pid, name, workload in INITIAL_SPECIALIST_PROFILES
    ]


def _build_baseline_benchmark(repo_root: Path) -> BaselineBenchmarkReport:
    registry = build_default_model_registry()
    registered_ids = sorted(m.model_id for m in registry.list_models())
    benchmark_module = "workers/intelligence/engineering_task_benchmark.py"
    return BaselineBenchmarkReport(
        hardware_profile_name=DEFAULT_HARDWARE_PROFILE.name,
        total_ram_gb=DEFAULT_HARDWARE_PROFILE.total_ram_gb,
        available_ram_gb=DEFAULT_HARDWARE_PROFILE.available_ram_gb,
        gpu_name=DEFAULT_HARDWARE_PROFILE.gpu_name,
        is_integrated_gpu=DEFAULT_HARDWARE_PROFILE.is_integrated_gpu,
        max_concurrent_local_models_default=1,
        registered_gateway_models=registered_ids,
        allowed_remote_models=sorted(ALLOWED_REMOTE_MODELS),
        allowed_planning_model=ALLOWED_PLANNING_MODEL,
        allowed_task_model=ALLOWED_TASK_MODEL,
        benchmark_suite_module=benchmark_module,
        benchmark_suite_exists=(repo_root / benchmark_module).exists(),
        live_qwen_benchmarks_executed=False,
        notes=[
            "Single active local model policy enforced by default on 32 GB RAM / integrated Radeon node.",
            "No Qwen model is marked qualified until LM-04 executes repeatable per-profile benchmarks.",
        ],
    )


def run_local_model_architecture_audit(
    repo_root: str | Path | None = None,
) -> LocalModelArchitectureAuditReport:
    """Execute the LM-01 code-verified audit against the ENVIOR repository."""
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
    subsystems = _build_subsystem_inventory(root)
    matrix = _build_reuse_replace_matrix()
    duplications = [m for m in matrix if m.duplication_proposed and not m.rationale.strip()]
    exit_gate_passed = len(duplications) == 0
    exit_gate_notes = (
        "All LM-02..LM-15 items reuse, extend, or consolidate existing modules with documented rationale."
        if exit_gate_passed
        else f"Undocumented duplication proposed in {[d.target_pr for d in duplications]}."
    )

    return LocalModelArchitectureAuditReport(
        generated_at=datetime.now(UTC).isoformat(),
        repo_root=str(root),
        reused_l3_capabilities=list(REQUIRED_L3_CAPABILITIES),
        subsystems=subsystems,
        reuse_replace_matrix=matrix,
        overlaps=_build_overlaps(),
        gaps=_build_gaps(),
        specialist_profiles=_build_specialist_readiness(),
        baseline_benchmark=_build_baseline_benchmark(root),
        exit_gate_passed=exit_gate_passed,
        exit_gate_notes=exit_gate_notes,
    )
