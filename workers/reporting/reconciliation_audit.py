"""P0-01 Repository, PR, and Runtime Reconciliation Audit.

Provides a deterministic, non-destructive baseline audit of the ENVIOR repository:
- Inspects git state (branch, HEAD commit, working tree, recent commits).
- Inspects open PRs and CI run status when `gh` CLI is available (graceful fallback).
- Inventories key documentation artifacts with size, line count, and SHA-256 hash.
- Maps major roadmap capabilities to verified on-disk implementation and test paths
  with explicit evidence classifications (never claiming completion from README/LOG alone).
- Maps recent commits/PRs to delivered capability areas.
- Renders reproducible JSON and Markdown baseline reports without modifying app behavior.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class EvidenceStatus(StrEnum):
    """Canonical ENVIOR evidence classification statuses (P0-01 / Master Roadmap §1.3)."""

    IMPLEMENTED_UNVERIFIED = "implemented_unverified"
    EXPERIMENTAL = "experimental"
    VERIFIED = "verified"
    PRODUCTION_HARDENED = "production_hardened"
    DEPRECATED = "deprecated"
    BLOCKED = "blocked"
    SIMULATED = "simulated"


KEY_DOCUMENT_PATHS: tuple[str, ...] = (
    "README.md",
    "LOG.md",
    "docs/product/ROADMAP.md",
    "docs/architecture/SYSTEM_ARCHITECTURE.md",
    "docs/RELEASE_SIGNOFF_PR0_PR17.md",
    "docs/handoffs/CURRENT_AGENT_HANDOFF.md",
)


@dataclass(frozen=True)
class CapabilitySpec:
    """Declarative mapping of a major ENVIOR capability to expected code and test paths."""

    capability_id: str
    name: str
    pillar: str
    implementation_paths: tuple[str, ...]
    test_globs: tuple[str, ...]
    baseline_status: EvidenceStatus
    evidence_notes: str
    commit_keywords: tuple[str, ...] = ()


CAPABILITY_REGISTRY: tuple[CapabilitySpec, ...] = (
    CapabilitySpec(
        capability_id="repo_ingestion_snapshots",
        name="Repository Ingestion & Immutable Snapshots",
        pillar="Software Intelligence",
        implementation_paths=(
            "workers/intelligence/repo_fetcher.py",
            "workers/intelligence/snapshot.py",
        ),
        test_globs=(
            "tests/unit/*snapshot*.py",
            "tests/unit/*ingest*.py",
            "tests/unit/*repo_fetcher*.py",
        ),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Snapshot and remote fetcher modules exist; live catalog inventory reconciliation pending P0-02.",
        commit_keywords=("ingest", "snapshot", "fetcher"),
    ),
    CapabilitySpec(
        capability_id="software_dna_analysis",
        name="Software DNA & Structural Analysis",
        pillar="Software Intelligence",
        implementation_paths=(
            "workers/intelligence/dna_analyzer.py",
            "workers/intelligence/structural_dna.py",
            "workers/intelligence/workflow_permission.py",
            "workers/intelligence/language_adapters.py",
        ),
        test_globs=("tests/unit/*dna*.py", "tests/unit/*language_adapter*.py"),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Python and JS/TS structural DNA analyzers present; cross-repo accuracy needs live benchmark.",
        commit_keywords=("dna", "structural", "language-adapter"),
    ),
    CapabilitySpec(
        capability_id="capability_catalog_maturity",
        name="Capability Catalog, Quality Scoring & Promotion",
        pillar="Software Intelligence",
        implementation_paths=(
            "workers/intelligence/capability_catalog.py",
            "workers/intelligence/capability_extractor_v2.py",
            "workers/intelligence/capability_search.py",
            "workers/intelligence/quality_scoring.py",
            "workers/foundry/promotion.py",
        ),
        test_globs=(
            "tests/unit/*capability*.py",
            "tests/unit/*promotion*.py",
            "tests/unit/*quality*.py",
        ),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Catalog, scoring, and promotion modules present; live catalog export required in P0-02.",
        commit_keywords=("catalog", "capability", "promotion", "cap library"),
    ),
    CapabilitySpec(
        capability_id="compatibility_engine",
        name="Compatibility Engine",
        pillar="Software Intelligence",
        implementation_paths=(
            "workers/intelligence/compatibility.py",
            "workers/intelligence/compatibility_v2.py",
            "workers/intelligence/compatibility_analysis.py",
        ),
        test_globs=("tests/unit/*compat*.py",),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Compatibility v2 analysis implemented; requires end-to-end multi-repo composition proof.",
        commit_keywords=("compat", "compatibility"),
    ),
    CapabilitySpec(
        capability_id="engineering_memory",
        name="Durable Engineering Memory & Learning Loop",
        pillar="Software Intelligence",
        implementation_paths=(
            "workers/intelligence/durable_memory.py",
            "workers/intelligence/learning_loop.py",
            "workers/intelligence/context_retrieval.py",
        ),
        test_globs=("tests/unit/*memory*.py", "tests/unit/*learning*.py"),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Durable memory and learning loop implemented; contradiction/stale audit pending P0-03.",
        commit_keywords=("memory", "learning"),
    ),
    CapabilitySpec(
        capability_id="model_gateway_routing",
        name="Model Gateway, Routing & Budget Enforcement",
        pillar="Software Intelligence",
        implementation_paths=(
            "workers/intelligence/model_gateway.py",
            "workers/intelligence/model_routing.py",
            "workers/intelligence/intelligent_routing.py",
            "workers/intelligence/budget_enforcement.py",
        ),
        test_globs=("tests/unit/*model*.py", "tests/unit/*gateway*.py", "tests/unit/*budget*.py"),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Model policy and routing implemented; live cost/quality telemetry verification ongoing.",
        commit_keywords=("model", "gateway", "routing", "ollama", "gemini"),
    ),
    CapabilitySpec(
        capability_id="foundry_planning_composition",
        name="Foundry Planning, Source Reuse & Composition",
        pillar="Software Foundry",
        implementation_paths=(
            "workers/foundry/planner.py",
            "workers/foundry/planner_v2.py",
            "workers/foundry/composer.py",
            "workers/foundry/assembler.py",
            "workers/foundry/real_reuse.py",
            "workers/foundry/reuse_first_assembly.py",
            "workers/foundry/source_resolver.py",
        ),
        test_globs=(
            "tests/unit/*planner*.py",
            "tests/unit/*compos*.py",
            "tests/unit/*assembl*.py",
            "tests/unit/*reuse*.py",
        ),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Planner, source resolver, and reuse-first assembler exist; architecture diversity proof pending.",
        commit_keywords=("planner", "compose", "assembl", "reuse", "foundry"),
    ),
    CapabilitySpec(
        capability_id="project_aware_builder",
        name="Project-Aware Application Builder",
        pillar="Software Foundry",
        implementation_paths=(
            "workers/foundry/project_aware_builder.py",
            "workers/foundry/application_blueprint.py",
            "workers/foundry/spec_generator.py",
        ),
        test_globs=(
            "tests/unit/*builder*.py",
            "tests/unit/*blueprint*.py",
            "tests/unit/*spec_generator*.py",
        ),
        baseline_status=EvidenceStatus.IMPLEMENTED_UNVERIFIED,
        evidence_notes="Roadmap §1.2 notes generic FastAPI/items CRUD path; diverse real-app generation not yet verified.",
        commit_keywords=("builder", "blueprint", "spec"),
    ),
    CapabilitySpec(
        capability_id="workflow_orchestration",
        name="Durable Workflow & Run Orchestration",
        pillar="Software Foundry",
        implementation_paths=(
            "workers/foundry/run_orchestrator.py",
            "workers/jobs/sqs_worker.py",
            "workers/pipeline.py",
        ),
        test_globs=(
            "tests/unit/*orchestrat*.py",
            "tests/unit/*workflow*.py",
            "tests/unit/*sqs*.py",
        ),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Run orchestrator and SQS worker implemented; recovery/cancellation stress tests needed.",
        commit_keywords=("orchestrat", "workflow", "sqs", "pipeline"),
    ),
    CapabilitySpec(
        capability_id="independent_product_verifier",
        name="Independent Product Verifier (14 Gates)",
        pillar="POC Lab",
        implementation_paths=(
            "workers/testing/independent_product_verifier.py",
            "workers/testing/independent_eval.py",
            "workers/testing/policy_gate.py",
            "workers/testing/security_gate.py",
        ),
        test_globs=("tests/unit/*verifier*.py", "tests/unit/*gate*.py", "tests/unit/*eval*.py"),
        baseline_status=EvidenceStatus.IMPLEMENTED_UNVERIFIED,
        evidence_notes="Roadmap §1.2 flags shared basic-success inference across gates; independent gate evidence required.",
        commit_keywords=("verifier", "14-gate", "gate", "security_gate"),
    ),
    CapabilitySpec(
        capability_id="autonomous_repair_loop",
        name="Autonomous & Bounded Repair Loop",
        pillar="POC Lab",
        implementation_paths=(
            "workers/testing/autonomous_repair_loop.py",
            "workers/testing/bounded_repair.py",
            "workers/testing/failure_diagnosis.py",
        ),
        test_globs=("tests/unit/*repair*.py", "tests/unit/*diagnosis*.py"),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Bounded repair and failure diagnosis implemented; live end-to-end recovery proof ongoing.",
        commit_keywords=("repair", "diagnosis"),
    ),
    CapabilitySpec(
        capability_id="discovery_workflows",
        name="Discovery Workflows & MDS Execution",
        pillar="Software Intelligence",
        implementation_paths=(
            "scripts/continuous_discovery_loop.py",
            "scripts/envior_autonomous_runner.py",
            "workers/intelligence/gap_discovery.py",
            "workers/intelligence/repo_recommender.py",
        ),
        test_globs=(
            "tests/unit/*mds*.py",
            "tests/unit/*discovery*.py",
            "tests/unit/*recommender*.py",
        ),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Roadmap §1.2 notes MDS e2e tests use synthetic research evidence; live-source provenance needed.",
        commit_keywords=("discovery", "mds", "runner", "recommender"),
    ),
    CapabilitySpec(
        capability_id="product_completion_preview",
        name="Product Completion Report & Preview Provisioning",
        pillar="POC Lab",
        implementation_paths=(
            "workers/foundry/product_completion_report.py",
            "workers/foundry/product_packaging.py",
            "workers/provisioning/ecs_preview.py",
            "workers/provisioning/deployment_readiness.py",
        ),
        test_globs=(
            "tests/unit/*completion*.py",
            "tests/unit/*preview*.py",
            "tests/unit/*packaging*.py",
        ),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Completion reporting and preview modules exist; live deployment smoke verification required.",
        commit_keywords=("preview", "completion", "packaging", "reap"),
    ),
    CapabilitySpec(
        capability_id="existing_project_evolution",
        name="Existing-Project Analysis & Evolution",
        pillar="Software Foundry",
        implementation_paths=(
            "workers/foundry/evolution.py",
            "workers/foundry/intake.py",
        ),
        test_globs=("tests/unit/*evolution*.py", "tests/unit/*intake*.py"),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Evolution and intake modules implemented; multi-repo evolution benchmarks pending.",
        commit_keywords=("evolution", "intake"),
    ),
    CapabilitySpec(
        capability_id="security_rbac_sandboxing",
        name="Security, RBAC, Sandboxing & Governance",
        pillar="Security & Governance",
        implementation_paths=(
            "workers/security/approval_gates.py",
            "workers/security/audit_integrity.py",
            "workers/security/data_governance.py",
            "workers/security/execution_sandbox.py",
            "workers/security/secrets_management.py",
        ),
        test_globs=(
            "tests/unit/*security*.py",
            "tests/unit/*sandbox*.py",
            "tests/unit/*rbac*.py",
            "tests/unit/*governance*.py",
        ),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="Security and sandbox modules implemented; independent security review required before production_hardened.",
        commit_keywords=("security", "rbac", "sandbox", "secret", "audit"),
    ),
    CapabilitySpec(
        capability_id="control_plane_api_cli",
        name="FastAPI Control Plane & CLI",
        pillar="Platform Surface",
        implementation_paths=(
            "app/main.py",
            "packages/envior_cli",
        ),
        test_globs=("tests/unit/*api*.py", "tests/unit/*cli*.py", "tests/api/*.py"),
        baseline_status=EvidenceStatus.EXPERIMENTAL,
        evidence_notes="FastAPI control plane and CLI package exist; fresh CI run required to verify reported test totals.",
        commit_keywords=("api", "cli", "control-plane", "mcp"),
    ),
    CapabilitySpec(
        capability_id="dashboard_ui_surfaces",
        name="Dashboard & Product UI Surfaces",
        pillar="Platform Surface",
        implementation_paths=("apps/dashboard",),
        test_globs=("tests/unit/*ui*.py", "tests/unit/*dashboard*.py"),
        baseline_status=EvidenceStatus.IMPLEMENTED_UNVERIFIED,
        evidence_notes="Dashboard exists; reported 17-view UI audit treated as repository-reported until freshly verified.",
        commit_keywords=("dashboard", "ui", "workbench", "palette"),
    ),
    CapabilitySpec(
        capability_id="stitch_design_integration",
        name="Google Stitch Design Integration",
        pillar="Software Foundry",
        implementation_paths=("workers/foundry/stitch_skills_catalog.py",),
        test_globs=("tests/unit/*stitch*.py",),
        baseline_status=EvidenceStatus.IMPLEMENTED_UNVERIFIED,
        evidence_notes="Roadmap §1.2 notes capabilities registered but external execution and visual validation need e2e proof.",
        commit_keywords=("stitch", "design"),
    ),
)


@dataclass
class DocumentRecord:
    path: str
    exists: bool
    size_bytes: int = 0
    line_count: int = 0
    sha256: str = ""


@dataclass
class CommitRecord:
    sha: str
    date: str
    subject: str
    mapped_capabilities: list[str] = field(default_factory=list)


@dataclass
class CapabilityAuditRecord:
    capability_id: str
    name: str
    pillar: str
    status: str
    documentation_only: bool
    existing_implementation_paths: list[str]
    missing_implementation_paths: list[str]
    matched_test_paths: list[str]
    evidence_notes: str


@dataclass
class GitState:
    branch: str
    head_sha: str
    head_subject: str
    head_date: str
    modified_files: list[str]
    untracked_files: list[str]
    recent_commits: list[CommitRecord]


@dataclass
class GitHubRuntimeState:
    gh_available: bool
    open_prs: list[dict[str, Any]]
    open_prs_status: str
    ci_workflows: list[str]
    recent_ci_runs: list[dict[str, Any]]
    ci_runs_status: str


@dataclass
class BaselineAuditReport:
    schema_version: str
    work_package: str
    generated_at_utc: str
    repo_root: str
    git_state: GitState
    github_state: GitHubRuntimeState
    documents: list[DocumentRecord]
    capabilities: list[CapabilityAuditRecord]
    status_summary: dict[str, int]
    notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _run_cmd(cmd: list[str], cwd: Path, timeout: int = 15) -> tuple[int, str, str]:
    """Run a read-only subprocess command safely and return (returncode, stdout, stderr)."""
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def _inspect_document(repo_root: Path, rel_path: str) -> DocumentRecord:
    full_path = repo_root / rel_path
    if not full_path.is_file():
        return DocumentRecord(path=rel_path, exists=False)
    raw = full_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    line_count = raw.count(b"\n") + (1 if raw and not raw.endswith(b"\n") else 0)
    return DocumentRecord(
        path=rel_path,
        exists=True,
        size_bytes=len(raw),
        line_count=line_count,
        sha256=digest,
    )


def _map_commit_to_capabilities(
    subject: str,
    registry: tuple[CapabilitySpec, ...],
) -> list[str]:
    lowered = subject.lower()
    matched: list[str] = []
    for spec in registry:
        if any(kw.lower() in lowered for kw in spec.commit_keywords):
            matched.append(spec.capability_id)
    return matched


def inspect_git_state(
    repo_root: Path,
    commit_limit: int = 25,
    registry: tuple[CapabilitySpec, ...] = CAPABILITY_REGISTRY,
) -> GitState:
    """Inspect current branch, HEAD commit, working tree, and recent commits."""
    _, branch, _ = _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], repo_root)
    _, head_line, _ = _run_cmd(["git", "log", "-1", "--format=%H|%cI|%s"], repo_root)
    head_sha, head_date, head_subject = "", "", ""
    if head_line and "|" in head_line:
        parts = head_line.split("|", 2)
        if len(parts) == 3:
            head_sha, head_date, head_subject = parts

    _, status_out, _ = _run_cmd(["git", "status", "--porcelain"], repo_root)
    modified: list[str] = []
    untracked: list[str] = []
    for line in status_out.splitlines():
        if not line:
            continue
        if line.startswith("??"):
            untracked.append(line[3:].strip())
        else:
            modified.append(line[3:].strip())

    _, log_out, _ = _run_cmd(
        ["git", "log", f"-n{commit_limit}", "--format=%h|%cI|%s"],
        repo_root,
    )
    commits: list[CommitRecord] = []
    for line in log_out.splitlines():
        parts = line.split("|", 2)
        if len(parts) == 3:
            sha, date_str, subj = parts
            commits.append(
                CommitRecord(
                    sha=sha,
                    date=date_str,
                    subject=subj,
                    mapped_capabilities=_map_commit_to_capabilities(subj, registry),
                )
            )

    return GitState(
        branch=branch or "unknown",
        head_sha=head_sha,
        head_subject=head_subject,
        head_date=head_date,
        modified_files=modified,
        untracked_files=untracked,
        recent_commits=commits,
    )


def inspect_github_runtime(
    repo_root: Path,
    query_github: bool = True,
) -> GitHubRuntimeState:
    """Inspect local CI workflow files and optionally query open PRs and CI runs via `gh`."""
    wf_dir = repo_root / ".github" / "workflows"
    workflows = sorted(p.name for p in wf_dir.iterdir() if p.is_file()) if wf_dir.is_dir() else []

    if not query_github:
        return GitHubRuntimeState(
            gh_available=False,
            open_prs=[],
            open_prs_status="skipped",
            ci_workflows=workflows,
            recent_ci_runs=[],
            ci_runs_status="skipped",
        )

    rc_ver, _, _ = _run_cmd(["gh", "--version"], repo_root)
    if rc_ver != 0:
        return GitHubRuntimeState(
            gh_available=False,
            open_prs=[],
            open_prs_status="gh_cli_unavailable",
            ci_workflows=workflows,
            recent_ci_runs=[],
            ci_runs_status="gh_cli_unavailable",
        )

    rc_pr, pr_out, pr_err = _run_cmd(
        [
            "gh",
            "pr",
            "list",
            "--state",
            "open",
            "--limit",
            "50",
            "--json",
            "number,title,headRefName,url,updatedAt",
        ],
        repo_root,
    )
    if rc_pr == 0:
        try:
            open_prs = json.loads(pr_out or "[]")
            open_prs_status = "ok"
        except json.JSONDecodeError:
            open_prs = []
            open_prs_status = "parse_error"
    else:
        open_prs = []
        open_prs_status = f"unavailable: {pr_err or 'gh error'}"

    rc_ci, ci_out, ci_err = _run_cmd(
        [
            "gh",
            "run",
            "list",
            "--limit",
            "10",
            "--json",
            "databaseId,workflowName,status,conclusion,headBranch,url,createdAt",
        ],
        repo_root,
    )
    if rc_ci == 0:
        try:
            recent_ci_runs = json.loads(ci_out or "[]")
            ci_runs_status = "ok"
        except json.JSONDecodeError:
            recent_ci_runs = []
            ci_runs_status = "parse_error"
    else:
        recent_ci_runs = []
        ci_runs_status = f"unavailable: {ci_err or 'gh error'}"

    return GitHubRuntimeState(
        gh_available=True,
        open_prs=open_prs,
        open_prs_status=open_prs_status,
        ci_workflows=workflows,
        recent_ci_runs=recent_ci_runs,
        ci_runs_status=ci_runs_status,
    )


def audit_capabilities(
    repo_root: Path,
    registry: tuple[CapabilitySpec, ...] = CAPABILITY_REGISTRY,
) -> list[CapabilityAuditRecord]:
    """Verify each declared capability against on-disk implementation and test files."""
    records: list[CapabilityAuditRecord] = []
    for spec in registry:
        existing_impl: list[str] = []
        missing_impl: list[str] = []
        for rel in spec.implementation_paths:
            if (repo_root / rel).exists():
                existing_impl.append(rel)
            else:
                missing_impl.append(rel)

        matched_tests_set: set[str] = set()
        for pattern in spec.test_globs:
            for path in repo_root.glob(pattern):
                if path.is_file():
                    matched_tests_set.add(path.relative_to(repo_root).as_posix())
        matched_tests = sorted(matched_tests_set)

        doc_only = len(existing_impl) == 0
        status = spec.baseline_status
        # Never allow verified / production_hardened without on-disk code AND tests.
        if doc_only or (
            status in (EvidenceStatus.VERIFIED, EvidenceStatus.PRODUCTION_HARDENED)
            and not matched_tests
        ):
            status = EvidenceStatus.IMPLEMENTED_UNVERIFIED

        records.append(
            CapabilityAuditRecord(
                capability_id=spec.capability_id,
                name=spec.name,
                pillar=spec.pillar,
                status=status.value,
                documentation_only=doc_only,
                existing_implementation_paths=existing_impl,
                missing_implementation_paths=missing_impl,
                matched_test_paths=matched_tests,
                evidence_notes=spec.evidence_notes,
            )
        )
    return records


def run_reconciliation_audit(
    repo_root: Path,
    *,
    commit_limit: int = 25,
    query_github: bool = True,
    registry: tuple[CapabilitySpec, ...] = CAPABILITY_REGISTRY,
) -> BaselineAuditReport:
    """Execute the full P0-01 non-destructive repository, PR, and runtime reconciliation audit."""
    root = repo_root.resolve()
    git_state = inspect_git_state(root, commit_limit=commit_limit, registry=registry)
    github_state = inspect_github_runtime(root, query_github=query_github)
    documents = [_inspect_document(root, rel) for rel in KEY_DOCUMENT_PATHS]
    capabilities = audit_capabilities(root, registry=registry)

    status_summary: dict[str, int] = {s.value: 0 for s in EvidenceStatus}
    for cap in capabilities:
        status_summary[cap.status] = status_summary.get(cap.status, 0) + 1

    notes = [
        "Non-destructive baseline audit generated by workers/reporting/reconciliation_audit.py.",
        "No claim of completion is derived solely from README.md or LOG.md.",
        "Capabilities without fresh independent end-to-end evidence remain experimental or implemented_unverified.",
    ]

    return BaselineAuditReport(
        schema_version="1.0.0",
        work_package="P0-01",
        generated_at_utc=datetime.now(UTC).isoformat(),
        repo_root=root.as_posix(),
        git_state=git_state,
        github_state=github_state,
        documents=documents,
        capabilities=capabilities,
        status_summary=status_summary,
        notes=notes,
    )


def render_markdown_report(report: BaselineAuditReport) -> str:
    """Render a deterministic human-readable Markdown report from a BaselineAuditReport."""
    lines: list[str] = [
        "# ENVIOR P0-01 — Repository, PR, and Runtime Reconciliation Report",
        "",
        f"- **Work package:** `{report.work_package}`",
        f"- **Schema version:** `{report.schema_version}`",
        f"- **Generated (UTC):** `{report.generated_at_utc}`",
        f"- **Branch:** `{report.git_state.branch}`",
        f"- **HEAD:** `{report.git_state.head_sha[:12]}` — {report.git_state.head_subject}",
        f"- **Working tree:** {len(report.git_state.modified_files)} modified, {len(report.git_state.untracked_files)} untracked",
        "",
        "## 1. Evidence Classification Summary",
        "",
        "| Status | Count |",
        "|---|---:|",
    ]
    for status, count in report.status_summary.items():
        lines.append(f"| `{status}` | {count} |")

    lines.extend(
        [
            "",
            "## 2. Key Documentation Artifacts",
            "",
            "| Path | Exists | Lines | Bytes | SHA-256 (prefix) |",
            "|---|---|---:|---:|---|",
        ]
    )
    for doc in report.documents:
        sha_short = doc.sha256[:12] if doc.sha256 else "-"
        lines.append(
            f"| `{doc.path}` | `{doc.exists}` | {doc.line_count} | {doc.size_bytes} | `{sha_short}` |"
        )

    lines.extend(
        [
            "",
            "## 3. Capability-to-Implementation & Test Mapping",
            "",
            "| Capability | Pillar | Status | Doc-Only | Impl Files | Matched Tests | Evidence Notes |",
            "|---|---|---|---|---:|---:|---|",
        ]
    )
    for cap in report.capabilities:
        lines.append(
            f"| `{cap.capability_id}` ({cap.name}) | {cap.pillar} | `{cap.status}` | "
            f"`{cap.documentation_only}` | {len(cap.existing_implementation_paths)} | "
            f"{len(cap.matched_test_paths)} | {cap.evidence_notes} |"
        )

    lines.extend(
        [
            "",
            "## 4. CI Workflows, Runs & Open PRs",
            "",
            f"- **Workflow files (`.github/workflows/`):** {', '.join(f'`{w}`' for w in report.github_state.ci_workflows) or 'none'}",
            f"- **Open PRs status:** `{report.github_state.open_prs_status}` ({len(report.github_state.open_prs)} open)",
            f"- **Recent CI runs status:** `{report.github_state.ci_runs_status}` ({len(report.github_state.recent_ci_runs)} listed)",
            "",
            "## 5. Recent Commits Mapped to Capabilities",
            "",
            "| Commit | Date | Subject | Mapped Capabilities |",
            "|---|---|---|---|",
        ]
    )
    for commit in report.git_state.recent_commits:
        mapped = ", ".join(f"`{c}`" for c in commit.mapped_capabilities) or "_unmapped_"
        subj = commit.subject.replace("|", "\\|")
        lines.append(f"| `{commit.sha}` | `{commit.date}` | {subj} | {mapped} |")

    lines.extend(["", "## 6. Audit Notes", ""])
    for note in report.notes:
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


def write_audit_report(
    report: BaselineAuditReport,
    output_dir: Path,
) -> tuple[Path, Path]:
    """Write JSON and Markdown baseline reports to output_dir and return their paths."""
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "reconciliation_report.json"
    md_path = output_dir / "reconciliation_report.md"
    json_path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    return json_path, md_path
