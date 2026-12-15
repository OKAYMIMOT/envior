"""PR 1.3 — Phase 0 — Audit and baseline (LM-01).

Code-verified inventory, reuse/extend/replace matrix, and baseline benchmark
report for ENVIOR's Specialized Local Qwen Model System.

Reuses existing ENVIOR modules and L3-verified capabilities:
- workers.intelligence.runtime_architecture_audit (SubsystemStatus, ReuseDecision,
  REQUIRED_L3_CAPABILITIES)
- workers.intelligence.qwen_model_registry (build_default_qwen_registry,
  DEFAULT_HARDWARE_PROFILE)
- workers.intelligence.model_registry (build_default_model_registry)
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from workers.intelligence.model_registry import build_default_model_registry
from workers.intelligence.qwen_model_registry import (
    DEFAULT_HARDWARE_PROFILE,
    build_default_qwen_registry,
)
from workers.intelligence.runtime_architecture_audit import (
    REQUIRED_L3_CAPABILITIES,
    ReuseDecision,
    SubsystemStatus,
)

PR_CODE = "PR 1.3"
PHASE_NAME = "Phase 0 — Audit and baseline (LM-01)"

INITIAL_SPECIALIST_PROFILES: tuple[str, ...] = (
    "coordinator_task_planning",
    "research_and_synthesis",
    "coding_and_implementation",
    "repo_and_architecture_analysis",
    "debugging_and_repair",
    "structured_extraction_and_classification",
    "review_and_critique",
    "embedding_and_retrieval",
)


class LocalModelComponentRecord(BaseModel):
    """Disk-verified inventory record for a local-model architecture domain."""

    model_config = ConfigDict(frozen=True)

    component_id: str
    domain: str
    name: str
    status: SubsystemStatus
    expected_files: list[str]
    verified_files: list[str] = Field(default_factory=list)
    missing_files: list[str] = Field(default_factory=list)
    notes: str = ""


class ReuseMatrixEntry(BaseModel):
    """Reuse/extend/consolidate/build_new decision with mandatory rationale."""

    model_config = ConfigDict(frozen=True)

    domain: str
    existing_module: str
    decision: ReuseDecision
    target_pr: str
    rationale: str


class BaselineModelSnapshot(BaseModel):
    """Baseline status of a registered Qwen model prior to qualification runs."""

    model_config = ConfigDict(frozen=True)

    model_id: str
    version: str
    parameter_size: str
    quantization: str
    estimated_ram_gb: float
    fits_default_hardware: bool
    benchmark_runs_recorded: int
    qualified_for_specialties: bool


class BaselineBenchmarkReport(BaseModel):
    """Baseline hardware, registry, and qualification readiness report."""

    model_config = ConfigDict(frozen=True)

    hardware_profile_name: str
    total_ram_gb: float
    available_ram_gb: float
    gpu_name: str
    is_integrated_gpu: bool
    base_registry_model_count: int
    qwen_registered_models: list[BaselineModelSnapshot]
    specialist_profiles_defined: list[str]
    specialist_profiles_qualified: int
    measured_live_inference_runs: int
    limitations: list[str]


class LocalModelAuditReport(BaseModel):
    """Complete PR 1.3 Phase 0 audit & baseline report."""

    model_config = ConfigDict(frozen=True)

    pr_code: str = PR_CODE
    phase: str = PHASE_NAME
    generated_at: str
    repo_root: str
    reused_l3_capabilities: list[str]
    inventory: list[LocalModelComponentRecord]
    reuse_matrix: list[ReuseMatrixEntry]
    baseline_benchmark: BaselineBenchmarkReport
    exit_gate_passed: bool
    exit_gate_notes: list[str]


_COMPONENT_SPECS: tuple[tuple[str, str, str, SubsystemStatus, tuple[str, ...], str], ...] = (
    (
        "lm_gateway",
        "model_gateway",
        "Model Gateway & Provider Routing",
        SubsystemStatus.IMPLEMENTED,
        (
            "workers/intelligence/model_gateway.py",
            "workers/intelligence/model_routing.py",
            "workers/intelligence/model_registry.py",
        ),
        "Shared gateway, policy enforcement, and base registry exist and are active.",
    ),
    (
        "lm_qwen_support",
        "qwen_support",
        "Qwen Registry & Local Inference Adapter",
        SubsystemStatus.IMPLEMENTED,
        (
            "workers/intelligence/qwen_model_registry.py",
            "workers/intelligence/qwen_inference_adapter.py",
            "apps/control-plane/app/qwen_model_registry_routes.py",
        ),
        "Versioned Qwen profiles and local adapter exist; live qualification runs remain pending.",
    ),
    (
        "lm_agents_prompts",
        "agents_and_prompts",
        "Agent Contracts & Specialist Orchestration",
        SubsystemStatus.PARTIAL,
        (
            "packages/agent_orchestration/agent_contracts.py",
            "packages/network_orchestration/specialist_orchestrator.py",
        ),
        "Agent contracts exist; policy-driven binding to benchmark-qualified specialist profiles is partial.",
    ),
    (
        "lm_mds_orchestration",
        "mds_orchestration",
        "MDS Durable Workflow & Subagent Coordination",
        SubsystemStatus.IMPLEMENTED,
        (
            "apps/control-plane/app/subagent_delegation_routes.py",
            "apps/control-plane/app/workflow_durability_routes.py",
        ),
        "Durable workflows and subagent delegation routes exist and should be extended, not rebuilt.",
    ),
    (
        "lm_session_handling",
        "session_handling",
        "Model Session Manager",
        SubsystemStatus.IMPLEMENTED,
        (
            "workers/intelligence/model_session_manager.py",
            "apps/control-plane/app/model_session_manager_routes.py",
        ),
        "Resident-model session manager and control-plane routes exist.",
    ),
    (
        "lm_hardware_monitoring",
        "hardware_monitoring",
        "Hardware-Aware Inference Scheduler",
        SubsystemStatus.IMPLEMENTED,
        (
            "workers/intelligence/hardware_scheduler.py",
            "apps/control-plane/app/hardware_scheduler_routes.py",
        ),
        "RAM/headroom-aware scheduling exists for constrained 32 GB workstations.",
    ),
    (
        "lm_context_engine",
        "context_engine",
        "Context Retrieval, Assembly & Pack Builder",
        SubsystemStatus.IMPLEMENTED,
        (
            "workers/intelligence/context_assembly_engine.py",
            "workers/intelligence/context_retrieval.py",
            "workers/intelligence/context_pack_builder.py",
        ),
        "Task-specific context assembly and retrieval exist; extend for specialist token budgets.",
    ),
    (
        "lm_memory",
        "memory",
        "Durable Memory & Audit",
        SubsystemStatus.IMPLEMENTED,
        (
            "workers/intelligence/durable_memory.py",
            "workers/intelligence/memory_audit.py",
            "workers/intelligence/shared_intelligence_memory.py",
        ),
        "Shared and durable memory layers exist and should be reused as-is.",
    ),
    (
        "lm_evaluation",
        "evaluation",
        "Model Evaluation & Engineering Benchmarks",
        SubsystemStatus.PARTIAL,
        (
            "workers/intelligence/model_evaluation.py",
            "workers/intelligence/engineering_task_benchmark.py",
            "workers/intelligence/performance_profiles.py",
        ),
        "Evaluation primitives exist; per-specialist held-out qualification suites require LM-04/LM-11.",
    ),
    (
        "lm_observatory_ui",
        "ui_and_routes",
        "Model Observatory & Benchmark Routes",
        SubsystemStatus.PARTIAL,
        (
            "apps/control-plane/app/local_model_benchmark_routes.py",
            "apps/control-plane/app/intelligence_observatory_routes.py",
        ),
        "Backend observatory routes exist; unified specialist profile & routing visibility is extended in LM-14.",
    ),
)

_REUSE_MATRIX: tuple[ReuseMatrixEntry, ...] = (
    ReuseMatrixEntry(
        domain="model_gateway",
        existing_module="workers/intelligence/model_gateway.py",
        decision=ReuseDecision.EXTEND,
        target_pr="LM-03 / LM-07",
        rationale="Reuse existing gateway and extend with specialist profile routing and escalation.",
    ),
    ReuseMatrixEntry(
        domain="qwen_support",
        existing_module="workers/intelligence/qwen_model_registry.py",
        decision=ReuseDecision.EXTEND,
        target_pr="LM-02 / LM-04",
        rationale="Reuse versioned Qwen registry and attach benchmark qualification thresholds per specialist profile.",
    ),
    ReuseMatrixEntry(
        domain="session_handling",
        existing_module="workers/intelligence/model_session_manager.py",
        decision=ReuseDecision.REUSE_AS_IS,
        target_pr="LM-05",
        rationale="Existing resident-model session manager already supports shared sessions and eviction.",
    ),
    ReuseMatrixEntry(
        domain="hardware_monitoring",
        existing_module="workers/intelligence/hardware_scheduler.py",
        decision=ReuseDecision.REUSE_AS_IS,
        target_pr="LM-06",
        rationale="Existing hardware scheduler already enforces RAM headroom and safe concurrency.",
    ),
    ReuseMatrixEntry(
        domain="context_engine",
        existing_module="workers/intelligence/context_assembly_engine.py",
        decision=ReuseDecision.EXTEND,
        target_pr="LM-09",
        rationale="Reuse context assembly and extend with per-specialist token budgets and provenance checks.",
    ),
    ReuseMatrixEntry(
        domain="memory",
        existing_module="workers/intelligence/durable_memory.py",
        decision=ReuseDecision.REUSE_AS_IS,
        target_pr="LM-10",
        rationale="Reuse durable and shared intelligence memory without creating parallel memory stores.",
    ),
    ReuseMatrixEntry(
        domain="evaluation",
        existing_module="workers/intelligence/engineering_task_benchmark.py",
        decision=ReuseDecision.EXTEND,
        target_pr="LM-04 / LM-11",
        rationale="Extend existing benchmark harness with specialist profile qualification suites and held-out checks.",
    ),
    ReuseMatrixEntry(
        domain="agents_and_prompts",
        existing_module="packages/agent_orchestration/agent_contracts.py",
        decision=ReuseDecision.EXTEND,
        target_pr="LM-08",
        rationale="Bind existing agent contracts to specialist profiles via policy rather than hardcoded model IDs.",
    ),
    ReuseMatrixEntry(
        domain="mds_orchestration",
        existing_module="apps/control-plane/app/subagent_delegation_routes.py",
        decision=ReuseDecision.REUSE_AS_IS,
        target_pr="LM-10",
        rationale="Reuse existing MDS and subagent delegation workflows so agents share model infrastructure.",
    ),
    ReuseMatrixEntry(
        domain="ui_and_routes",
        existing_module="apps/control-plane/app/local_model_benchmark_routes.py",
        decision=ReuseDecision.EXTEND,
        target_pr="LM-14",
        rationale="Extend existing benchmark and observatory routes to surface specialist routing and qualification state.",
    ),
)


def _verify_components(repo_root: Path) -> list[LocalModelComponentRecord]:
    records: list[LocalModelComponentRecord] = []
    for comp_id, domain, name, declared_status, expected_files, notes in _COMPONENT_SPECS:
        verified: list[str] = []
        missing: list[str] = []
        for rel_path in expected_files:
            if (repo_root / rel_path).exists():
                verified.append(rel_path)
            else:
                missing.append(rel_path)

        if not verified:
            effective_status = SubsystemStatus.MISSING
        elif missing and declared_status == SubsystemStatus.IMPLEMENTED:
            effective_status = SubsystemStatus.PARTIAL
        else:
            effective_status = declared_status

        records.append(
            LocalModelComponentRecord(
                component_id=comp_id,
                domain=domain,
                name=name,
                status=effective_status,
                expected_files=list(expected_files),
                verified_files=verified,
                missing_files=missing,
                notes=notes,
            )
        )
    return records


def _build_baseline_benchmark() -> BaselineBenchmarkReport:
    base_registry = build_default_model_registry()
    qwen_registry = build_default_qwen_registry(base_registry=base_registry)
    hw = DEFAULT_HARDWARE_PROFILE

    snapshots: list[BaselineModelSnapshot] = []
    for profile in qwen_registry.list_all():
        fits = profile.memory_estimate.weights_ram_gb <= (
            hw.available_ram_gb - profile.hardware_compatibility.conservative_ram_headroom_gb
        )
        snapshots.append(
            BaselineModelSnapshot(
                model_id=profile.model_id,
                version=profile.profile_version,
                parameter_size=f"{profile.parameter_size_b}B",
                quantization=profile.quantization,
                estimated_ram_gb=profile.memory_estimate.weights_ram_gb,
                fits_default_hardware=fits,
                benchmark_runs_recorded=len(profile.benchmark_results),
                qualified_for_specialties=len(profile.benchmark_results) > 0,
            )
        )

    qualified_count = sum(1 for s in snapshots if s.qualified_for_specialties)
    return BaselineBenchmarkReport(
        hardware_profile_name=hw.name,
        total_ram_gb=hw.total_ram_gb,
        available_ram_gb=hw.available_ram_gb,
        gpu_name=hw.gpu_name or "unknown",
        is_integrated_gpu=hw.is_integrated_gpu,
        base_registry_model_count=len(base_registry.list_models()),
        qwen_registered_models=snapshots,
        specialist_profiles_defined=list(INITIAL_SPECIALIST_PROFILES),
        specialist_profiles_qualified=qualified_count,
        measured_live_inference_runs=0,
        limitations=[
            "No candidate Qwen model is qualified for a specialist profile until LM-04 benchmarks run.",
            "Baseline report records static hardware constraints and registry state; live tok/s and TTFT require local runtime execution.",
            "Only one active local model should be resident by default on 32 GB RAM hosts.",
        ],
    )


def run_local_model_architecture_audit(
    repo_root: Path | None = None,
) -> LocalModelAuditReport:
    """Run the Phase 0 (LM-01) code-verified audit and baseline report."""
    root = (repo_root or Path(__file__).resolve().parents[2]).resolve()
    inventory = _verify_components(root)
    reuse_matrix = list(_REUSE_MATRIX)
    baseline = _build_baseline_benchmark()

    exit_gate_notes: list[str] = []
    undocumented_builds = [
        entry
        for entry in reuse_matrix
        if entry.decision == ReuseDecision.BUILD_NEW and not entry.rationale.strip()
    ]
    if undocumented_builds:
        exit_gate_notes.append(
            f"Found {len(undocumented_builds)} build_new entries without documented rationale."
        )
    else:
        exit_gate_notes.append(
            "Exit gate satisfied: zero undocumented implementation duplications proposed."
        )

    missing_components = [c.component_id for c in inventory if c.status == SubsystemStatus.MISSING]
    if missing_components:
        exit_gate_notes.append(
            f"Missing components detected on disk: {', '.join(missing_components)}."
        )

    return LocalModelAuditReport(
        generated_at=datetime.now(UTC).isoformat(),
        repo_root=str(root),
        reused_l3_capabilities=list(REQUIRED_L3_CAPABILITIES),
        inventory=inventory,
        reuse_matrix=reuse_matrix,
        baseline_benchmark=baseline,
        exit_gate_passed=len(undocumented_builds) == 0,
        exit_gate_notes=exit_gate_notes,
    )


def render_local_model_audit_markdown(report: LocalModelAuditReport) -> str:
    """Render the PR 1.3 audit and baseline report as concise Markdown."""
    lines = [
        f"# {report.pr_code} — {report.phase}",
        "",
        f"- **Generated at:** `{report.generated_at}`",
        f"- **Exit gate passed:** `{report.exit_gate_passed}`",
        f"- **Reused L3 capabilities:** {', '.join(f'`{c}`' for c in report.reused_l3_capabilities)}",
        "",
        "## 1. Component Inventory",
        "",
        "| Domain | Component | Status | Verified Files |",
        "|---|---|---|---|",
    ]
    for item in report.inventory:
        verified = f"{len(item.verified_files)}/{len(item.expected_files)}"
        lines.append(f"| `{item.domain}` | {item.name} | `{item.status.value}` | {verified} |")

    lines.extend(
        [
            "",
            "## 2. Reuse / Extend / Replace Matrix",
            "",
            "| Domain | Existing Module | Decision | Target PR | Rationale |",
            "|---|---|---|---|---|",
        ]
    )
    for row in report.reuse_matrix:
        lines.append(
            f"| `{row.domain}` | `{row.existing_module}` | `{row.decision.value}` | "
            f"{row.target_pr} | {row.rationale} |"
        )

    bm = report.baseline_benchmark
    lines.extend(
        [
            "",
            "## 3. Baseline Benchmark Report",
            "",
            f"- **Hardware profile:** `{bm.hardware_profile_name}` "
            f"({bm.total_ram_gb} GB total / {bm.available_ram_gb} GB available, {bm.gpu_name})",
            f"- **Base registry models:** {bm.base_registry_model_count}",
            f"- **Registered Qwen models:** {len(bm.qwen_registered_models)}",
            f"- **Defined specialist profiles:** {len(bm.specialist_profiles_defined)}",
            f"- **Qualified specialist profiles:** {bm.specialist_profiles_qualified}",
            f"- **Measured live inference runs:** {bm.measured_live_inference_runs}",
            "",
            "### Known Baseline Limitations",
            "",
        ]
    )
    for lim in bm.limitations:
        lines.append(f"- {lim}")

    return "\n".join(lines) + "\n"
