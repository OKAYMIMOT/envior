"""P3-06 — Real Multi-Architecture Factory.

Replaces generic CRUD template assumptions with requirement-driven architecture
selection across three materially distinct application classes:
1. `data_centric_ops` — Relational persistence + migrations, RBAC, hash-chained audit, KPI reporting, workflow UI.
2. `ai_knowledge` — Retrieval + chunking, model routing + fallback, guardrails, evaluation harness, telemetry UI.
3. `event_workflow` — Durable jobs, event bus, idempotency keys, retries with backoff, DLQ/stalled recovery, observability UI.

Reuses existing ENVIOR modules (`architecture_selection`, `reuse_first_assembly`,
`DEFAULT_L3_VERIFIED_CAPABILITIES`), produces build reports separating reused,
adapted, and generated code, authors Stitch-ready `DESIGN.md`, and runs real
independent verification (never setting `tests_passed=True` without executing tests).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from workers.foundry.architecture_selection import (
    ArchitectureAlternative,
    ArchitectureSelectionResult,
    SelectionPolicy,
    select_architecture,
)
from workers.foundry.assembler import validate_project_name
from workers.foundry.multi_arch_templates import get_template_files, render_design_md
from workers.foundry.reuse_first_assembly import (
    DEFAULT_L3_VERIFIED_CAPABILITIES,
    assemble_reuse_first,
)
from workers.provisioning.builder import slugify


class ArchitectureClass(StrEnum):
    """Supported requirement-driven application architecture classes."""

    DATA_CENTRIC_OPS = "data_centric_ops"
    AI_KNOWLEDGE = "ai_knowledge"
    EVENT_WORKFLOW = "event_workflow"


_CAPABILITY_BY_NAME: dict[str, dict[str, Any]] = {
    str(item["name"]): dict(item) for item in DEFAULT_L3_VERIFIED_CAPABILITIES
}


ARCHITECTURE_PROFILES: dict[ArchitectureClass, dict[str, Any]] = {
    ArchitectureClass.DATA_CENTRIC_OPS: {
        "display_name": "Data-Centric Operational Architecture",
        "summary": "Relational SQLite persistence with versioned migrations, RBAC, hash-chained audit trail, KPI reporting, and work-order workflow UI.",
        "keywords": {
            "relational",
            "rbac",
            "role",
            "audit",
            "report",
            "reporting",
            "migration",
            "migrations",
            "approval",
            "work order",
            "operational",
            "ledger",
            "compliance",
            "tenant",
            "billing",
        },
        "required_domains": {"container", "data-models", "api", "billing", "feature-flags"},
        "dependencies": [
            "fastapi>=0.115.0",
            "uvicorn>=0.30.0",
            "pydantic>=2.8.0",
            "sqlalchemy>=2.0.0",
        ],
        "data_flow_stages": [
            "http_rbac_guard",
            "work_order_state_machine",
            "relational_sqlite_persistence",
            "hash_chained_audit_log",
            "kpi_report_aggregator",
        ],
        "required_files": [
            "app/migrations.py",
            "app/rbac.py",
            "app/audit.py",
            "app/workflow.py",
            "app/main.py",
            "tests/test_domain_workflow.py",
            "requirements.txt",
            "DESIGN.md",
            "assembly.manifest.json",
            "build_report.json",
        ],
        "design_tokens": {
            "bg": "#0f172a",
            "surface": "#1e293b",
            "border": "#334155",
            "text": "#f8fafc",
            "muted": "#94a3b8",
            "accent": "#10b981",
            "accent_fg": "#022c22",
            "font": "Inter, system-ui, sans-serif",
        },
        "layout_sections": [
            "Header with tenant/role context and operational title",
            "RBAC Role Switcher & Work Order Creation Bar",
            "KPI Summary & Tamper-Evident Audit Chain Output Panel",
        ],
    },
    ArchitectureClass.AI_KNOWLEDGE: {
        "display_name": "AI-Enabled Knowledge & RAG Architecture",
        "summary": "Document chunking and lexical-vector retrieval, complexity-aware model routing with fallback, input/output guardrails, evaluation harness, and telemetry UI.",
        "keywords": {
            "ai",
            "rag",
            "retrieval",
            "vector",
            "knowledge",
            "citation",
            "citations",
            "model routing",
            "routing",
            "llm",
            "prompt",
            "guardrail",
            "guardrails",
            "evaluation",
            "eval",
            "telemetry",
            "fallback",
            "grounded",
        },
        "required_domains": {"container", "data-models", "api", "vector-search", "orchestration"},
        "dependencies": ["fastapi>=0.115.0", "uvicorn>=0.30.0", "pydantic>=2.8.0", "httpx>=0.27.0"],
        "data_flow_stages": [
            "input_guardrail_sanitizer",
            "chunk_vector_retriever",
            "model_router_with_fallback",
            "output_grounding_verifier",
            "eval_and_telemetry_sink",
        ],
        "required_files": [
            "app/retrieval.py",
            "app/guardrails.py",
            "app/model_router.py",
            "app/evaluator.py",
            "app/main.py",
            "tests/test_domain_workflow.py",
            "requirements.txt",
            "DESIGN.md",
            "assembly.manifest.json",
            "build_report.json",
        ],
        "design_tokens": {
            "bg": "#faf8f5",
            "surface": "#ffffff",
            "border": "#e5e0d8",
            "text": "#1c1917",
            "muted": "#57534e",
            "accent": "#4f46e5",
            "accent_fg": "#ffffff",
            "font": "Georgia, Cambria, serif",
        },
        "layout_sections": [
            "Knowledge Workbench Header",
            "Grounded Query Bar with Model Tier Selector",
            "Citations, Guardrail Status & Evaluation Telemetry Panel",
        ],
    },
    ArchitectureClass.EVENT_WORKFLOW: {
        "display_name": "Event-Driven Durable Workflow Architecture",
        "summary": "Topic event bus, durable job queue with idempotency deduplication, exponential-backoff retries, dead-letter queue replay, stalled-job recovery, and observability UI.",
        "keywords": {
            "event",
            "events",
            "event-driven",
            "queue",
            "queues",
            "durable",
            "job",
            "jobs",
            "retry",
            "retries",
            "backoff",
            "idempotency",
            "idempotent",
            "dead-letter",
            "dlq",
            "recovery",
            "workflow",
            "async",
            "observability",
            "scheduler",
        },
        "required_domains": {
            "container",
            "data-models",
            "api",
            "notifications",
            "orchestration",
            "feature-flags",
        },
        "dependencies": ["fastapi>=0.115.0", "uvicorn>=0.30.0", "pydantic>=2.8.0", "anyio>=4.4.0"],
        "data_flow_stages": [
            "idempotency_deduplicator",
            "durable_job_enqueuer",
            "topic_event_bus",
            "retry_backoff_executor",
            "dlq_and_stalled_recovery",
        ],
        "required_files": [
            "app/event_bus.py",
            "app/job_queue.py",
            "app/recovery.py",
            "app/main.py",
            "tests/test_domain_workflow.py",
            "requirements.txt",
            "DESIGN.md",
            "assembly.manifest.json",
            "build_report.json",
        ],
        "design_tokens": {
            "bg": "#09090b",
            "surface": "#18181b",
            "border": "#27272a",
            "text": "#fafafa",
            "muted": "#a1a1aa",
            "accent": "#06b6d4",
            "accent_fg": "#042f2e",
            "font": "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
        },
        "layout_sections": [
            "Event & Durable Queue Console Header",
            "Job Enqueue Bar with Topic & Idempotency-Key Controls",
            "Queue Observability & Dead-Letter Recovery Panel",
        ],
    },
}


class FactoryProjectSpec(BaseModel):
    """Input specification for requirement-driven multi-architecture generation."""

    project_name: str = Field(..., min_length=1)
    description: str = Field(default="")
    requirements: list[str] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)
    preferred_architecture: ArchitectureClass | None = None
    min_maturity: str = Field(default="L3")


class ReusedCapabilityEntry(BaseModel):
    """L3-verified ENVIOR capability reused directly without rebuilding."""

    capability_name: str
    maturity: str
    domain: str
    license: str
    interface: str
    trace_id: str
    provenance_sha256: str


class AdaptedCodeEntry(BaseModel):
    """Integration adapter written to bridge a reused ENVIOR capability."""

    path: str
    source_capability: str
    target_interface: str
    trace_id: str
    sha256: str
    line_count: int


class GeneratedCodeEntry(BaseModel):
    """Newly generated domain-specific source, test, or design file."""

    path: str
    role: str
    sha256: str
    line_count: int


class CodeInventory(BaseModel):
    """Explicit separation of reused, adapted, and newly generated code."""

    reused: list[ReusedCapabilityEntry] = Field(default_factory=list)
    adapted: list[AdaptedCodeEntry] = Field(default_factory=list)
    generated: list[GeneratedCodeEntry] = Field(default_factory=list)
    reused_capability_count: int = 0
    adapted_file_count: int = 0
    generated_file_count: int = 0
    adapted_lines: int = 0
    generated_lines: int = 0
    reuse_ratio: float = 0.0


class TestExecutionEvidence(BaseModel):
    """Honest, executed pytest subprocess evidence."""

    executed: bool = False
    command: list[str] = Field(default_factory=list)
    returncode: int | None = None
    passed_count: int = 0
    failed_count: int = 0
    duration_ms: float = 0.0
    stdout: str = ""
    stderr: str = ""


class VerificationReport(BaseModel):
    """Independent verification report for a generated workspace."""

    workspace_path: str
    architecture_class: str
    required_files_present: bool
    missing_files: list[str] = Field(default_factory=list)
    design_md_present: bool
    build_report_valid: bool
    test_execution: TestExecutionEvidence
    tests_passed: bool
    verified: bool
    verification_status: str


class MultiArchBuildReport(BaseModel):
    """Complete build report returned by the multi-architecture factory."""

    project_slug: str
    project_name: str
    architecture_class: ArchitectureClass
    architecture_display_name: str
    selection_result: dict[str, Any]
    data_flow_stages: list[str]
    dependencies: list[str]
    workspace_path: str
    code_inventory: CodeInventory
    verification: VerificationReport
    tests_passed: bool
    manifest_sha256: str
    built_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _requirement_matches(requirement: str, keywords: set[str]) -> bool:
    lowered = requirement.lower()
    return any(kw in lowered for kw in keywords)


def select_architecture_class(
    spec: FactoryProjectSpec,
) -> tuple[ArchitectureClass, ArchitectureSelectionResult]:
    """Select the best architecture class using ENVIOR's `select_architecture` engine."""
    normalized_reqs = [r.strip() for r in spec.requirements if r.strip()]
    if not normalized_reqs and spec.description.strip():
        normalized_reqs = [spec.description.strip()]
    if not normalized_reqs:
        normalized_reqs = [spec.project_name.strip()]

    alternatives: list[ArchitectureAlternative] = []
    for arch_class, profile in ARCHITECTURE_PROFILES.items():
        keywords: set[str] = profile["keywords"]
        satisfied = [r for r in normalized_reqs if _requirement_matches(r, keywords)]
        if spec.preferred_architecture == arch_class:
            satisfied = list(normalized_reqs)
        caps = [
            str(cap["name"])
            for cap in DEFAULT_L3_VERIFIED_CAPABILITIES
            if str(cap["domain"]) in profile["required_domains"]
        ]
        alternatives.append(
            ArchitectureAlternative(
                alternative_id=arch_class.value,
                name=str(profile["display_name"]),
                description=str(profile["summary"]),
                capabilities=caps,
                satisfies_requirements=satisfied,
                estimated_cost_tier="low",
                risk_level="low",
                metadata={"architecture_class": arch_class.value},
            )
        )

    result = select_architecture(
        requirements=normalized_reqs,
        alternatives=alternatives,
        policy=SelectionPolicy(min_requirement_coverage=0.0),
    )
    selected_id = result.selected_alternative_id or ArchitectureClass.DATA_CENTRIC_OPS.value
    return ArchitectureClass(selected_id), result


def _parse_pytest_counts(output: str) -> tuple[int, int]:
    passed_match = re.search(r"(\d+)\s+passed", output)
    failed_match = re.search(r"(\d+)\s+failed", output)
    error_match = re.search(r"(\d+)\s+error", output)
    passed = int(passed_match.group(1)) if passed_match else 0
    failed = (int(failed_match.group(1)) if failed_match else 0) + (
        int(error_match.group(1)) if error_match else 0
    )
    return passed, failed


def verify_generated_workspace(
    workspace_dir: Path,
    *,
    expected_architecture: ArchitectureClass | None = None,
    execute_tests: bool = True,
    timeout_seconds: int = 60,
) -> VerificationReport:
    """Independently verify a generated workspace and execute its real pytest suite."""
    ws = workspace_dir.resolve()
    manifest_path = ws / "assembly.manifest.json"
    build_report_path = ws / "build_report.json"

    detected_arch = expected_architecture.value if expected_architecture else ""
    if not detected_arch and manifest_path.exists():
        try:
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            detected_arch = str(manifest_data.get("architecture_class", ""))
        except Exception:
            detected_arch = ""

    required_files: list[str] = []
    if detected_arch in {a.value for a in ArchitectureClass}:
        required_files = list(
            ARCHITECTURE_PROFILES[ArchitectureClass(detected_arch)]["required_files"]
        )
    else:
        required_files = [
            "app/main.py",
            "tests/test_domain_workflow.py",
            "DESIGN.md",
            "assembly.manifest.json",
            "build_report.json",
        ]

    missing_files = [rel for rel in required_files if not (ws / rel).is_file()]
    design_md_present = (ws / "DESIGN.md").is_file()

    build_report_valid = False
    if build_report_path.is_file():
        try:
            br = json.loads(build_report_path.read_text(encoding="utf-8"))
            inv = br.get("code_inventory", {})
            build_report_valid = (
                isinstance(inv.get("reused"), list)
                and isinstance(inv.get("adapted"), list)
                and isinstance(inv.get("generated"), list)
            )
        except Exception:
            build_report_valid = False

    if not execute_tests:
        evidence = TestExecutionEvidence(executed=False)
        return VerificationReport(
            workspace_path=str(ws),
            architecture_class=detected_arch or "unknown",
            required_files_present=len(missing_files) == 0,
            missing_files=missing_files,
            design_md_present=design_md_present,
            build_report_valid=build_report_valid,
            test_execution=evidence,
            tests_passed=False,
            verified=False,
            verification_status="not_executed",
        )

    cmd = [sys.executable, "-m", "pytest", "-q", str(ws / "tests")]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ws)
    t0 = time.perf_counter()
    proc = subprocess.run(
        cmd,
        cwd=str(ws),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    combined_output = f"{proc.stdout}\n{proc.stderr}"
    passed_count, failed_count = _parse_pytest_counts(combined_output)

    # Strict rule: never set tests_passed=True without executed tests returning 0 with >0 passed.
    tests_passed = proc.returncode == 0 and passed_count > 0 and failed_count == 0
    evidence = TestExecutionEvidence(
        executed=True,
        command=cmd,
        returncode=proc.returncode,
        passed_count=passed_count,
        failed_count=failed_count,
        duration_ms=duration_ms,
        stdout=proc.stdout,
        stderr=proc.stderr,
    )
    verified = len(missing_files) == 0 and design_md_present and build_report_valid and tests_passed
    return VerificationReport(
        workspace_path=str(ws),
        architecture_class=detected_arch or "unknown",
        required_files_present=len(missing_files) == 0,
        missing_files=missing_files,
        design_md_present=design_md_present,
        build_report_valid=build_report_valid,
        test_execution=evidence,
        tests_passed=tests_passed,
        verified=verified,
        verification_status="passed" if verified else "failed",
    )


def build_multi_arch_project(
    spec: FactoryProjectSpec,
    output_root: Path,
    *,
    run_verification: bool = True,
) -> MultiArchBuildReport:
    """Build a requirement-driven project workspace with reused, adapted, and generated code."""
    safe_name = validate_project_name(spec.project_name)
    project_slug = slugify(safe_name)
    arch_class, selection_result = select_architecture_class(spec)
    profile = ARCHITECTURE_PROFILES[arch_class]

    ws = (output_root / project_slug).resolve()
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "app").mkdir(parents=True, exist_ok=True)
    (ws / "adapters").mkdir(parents=True, exist_ok=True)
    (ws / "tests").mkdir(parents=True, exist_ok=True)
    (ws / "adapters" / "__init__.py").write_text("", encoding="utf-8")

    # 1. Reuse-first assembly using L3-verified ENVIOR capabilities
    reuse_result = assemble_reuse_first(
        project_name=safe_name,
        required_domains=set(profile["required_domains"]),
        min_maturity=spec.min_maturity,
    )

    reused_entries: list[ReusedCapabilityEntry] = []
    for decision in reuse_result.selected_components:
        cap_meta = _CAPABILITY_BY_NAME.get(decision.capability_name, {})
        prov_sha = _sha256_text(json.dumps(cap_meta, sort_keys=True))
        reused_entries.append(
            ReusedCapabilityEntry(
                capability_name=decision.capability_name,
                maturity=decision.maturity,
                domain=decision.domain,
                license=str(cap_meta.get("license", "MIT")),
                interface=str(cap_meta.get("interface", "generic_adapter")),
                trace_id=decision.trace_id,
                provenance_sha256=prov_sha,
            )
        )

    adapted_entries: list[AdaptedCodeEntry] = []
    for adapter in reuse_result.integration_adapters:
        rel_path = adapter.adapter_module.replace(".", "/") + ".py"
        file_path = ws / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(adapter.code, encoding="utf-8")
        adapted_entries.append(
            AdaptedCodeEntry(
                path=rel_path,
                source_capability=adapter.source_capability,
                target_interface=adapter.target_interface,
                trace_id=adapter.trace_id,
                sha256=_sha256_text(adapter.code),
                line_count=len(adapter.code.splitlines()),
            )
        )

    # 2. Generate architecture-specific domain code, UI, tests, and Stitch DESIGN.md
    template_files = get_template_files(
        architecture_class=arch_class.value,
        project_name=safe_name,
        tokens=dict(profile["design_tokens"]),
    )
    design_md_content = render_design_md(
        project_name=safe_name,
        architecture_class=arch_class.value,
        summary=str(profile["summary"]),
        tokens=dict(profile["design_tokens"]),
        layout_sections=list(profile["layout_sections"]),
    )
    template_files["DESIGN.md"] = ("design_system", design_md_content)

    generated_entries: list[GeneratedCodeEntry] = []
    for rel_path, (role, content) in sorted(template_files.items()):
        target = ws / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        generated_entries.append(
            GeneratedCodeEntry(
                path=rel_path,
                role=role,
                sha256=_sha256_text(content),
                line_count=len(content.splitlines()),
            )
        )

    code_inventory = CodeInventory(
        reused=reused_entries,
        adapted=adapted_entries,
        generated=generated_entries,
        reused_capability_count=len(reused_entries),
        adapted_file_count=len(adapted_entries),
        generated_file_count=len(generated_entries),
        adapted_lines=sum(item.line_count for item in adapted_entries),
        generated_lines=sum(item.line_count for item in generated_entries),
        reuse_ratio=float(reuse_result.summary.get("reuse_ratio", 0.0)),
    )

    # 3. Write assembly manifest & preliminary build_report.json
    manifest: dict[str, Any] = {
        "project_slug": project_slug,
        "project_name": safe_name,
        "architecture_class": arch_class.value,
        "data_flow_stages": list(profile["data_flow_stages"]),
        "dependencies": list(profile["dependencies"]),
        "reused_capabilities": [r.model_dump() for r in reused_entries],
        "adapted_files": [a.path for a in adapted_entries],
        "generated_files": [g.path for g in generated_entries],
    }
    manifest_text = json.dumps(manifest, indent=2, sort_keys=True)
    (ws / "assembly.manifest.json").write_text(manifest_text, encoding="utf-8")
    manifest_sha = _sha256_text(manifest_text)

    preliminary_verification = VerificationReport(
        workspace_path=str(ws),
        architecture_class=arch_class.value,
        required_files_present=False,
        missing_files=[],
        design_md_present=(ws / "DESIGN.md").is_file(),
        build_report_valid=True,
        test_execution=TestExecutionEvidence(executed=False),
        tests_passed=False,
        verified=False,
        verification_status="not_executed",
    )

    report = MultiArchBuildReport(
        project_slug=project_slug,
        project_name=safe_name,
        architecture_class=arch_class,
        architecture_display_name=str(profile["display_name"]),
        selection_result=selection_result.model_dump(),
        data_flow_stages=list(profile["data_flow_stages"]),
        dependencies=list(profile["dependencies"]),
        workspace_path=str(ws),
        code_inventory=code_inventory,
        verification=preliminary_verification,
        tests_passed=False,
        manifest_sha256=manifest_sha,
    )
    (ws / "build_report.json").write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True),
        encoding="utf-8",
    )

    # 4. Run independent verification (never hardcodes tests_passed=True)
    verification = verify_generated_workspace(
        ws,
        expected_architecture=arch_class,
        execute_tests=run_verification,
    )
    final_report = report.model_copy(
        update={
            "verification": verification,
            "tests_passed": verification.tests_passed,
        }
    )
    (ws / "build_report.json").write_text(
        json.dumps(final_report.model_dump(mode="json"), indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return final_report


def build_proving_suite(
    output_root: Path,
    *,
    run_verification: bool = True,
) -> list[MultiArchBuildReport]:
    """Build all three required P3-06 proving applications."""
    specs = [
        FactoryProjectSpec(
            project_name="OpsLedger",
            description="Data-centric operational work-order platform with RBAC, migrations, audit trail, and KPI reporting.",
            requirements=[
                "Relational persistence with versioned migrations",
                "Role-based access control (RBAC) and tenant isolation",
                "Tamper-evident audit trail and operational KPI reporting",
            ],
        ),
        FactoryProjectSpec(
            project_name="CitadelRAG",
            description="AI-enabled grounded knowledge workbench with retrieval, model routing, guardrails, evaluation, and telemetry.",
            requirements=[
                "Document chunking and vector retrieval with provenance citations",
                "Complexity-aware model routing with automatic fallback",
                "Prompt-injection guardrails, PII redaction, evaluation harness, and telemetry",
            ],
        ),
        FactoryProjectSpec(
            project_name="PulseFlow",
            description="Event-driven workflow orchestrator with durable jobs, queues, retries, idempotency, and DLQ recovery.",
            requirements=[
                "Event-driven topic bus and durable job queue",
                "Idempotency key deduplication and exponential-backoff retries",
                "Dead-letter queue replay, stalled job recovery, and observability",
            ],
        ),
    ]
    return [
        build_multi_arch_project(spec, output_root, run_verification=run_verification)
        for spec in specs
    ]
