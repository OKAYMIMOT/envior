"""P3-07: Existing-Project Evolution Engine.

Safely improves existing repositories with:
- Repository baseline and architecture reconstruction
- Existing test and behavior inventory
- Deterministic change impact analysis
- Migration/refactor plan with explicit rollback path
- Regression protection (scope, test preservation, new-test coverage, security)
- Incremental PR generation
- Verifiable before/after evidence
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import re
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.evolution import (
    ArchitectureLayerSummary,
    BeforeAfterEvidence,
    BehaviorInventory,
    ChangeImpactAnalysis,
    EvolutionScope,
    IncrementalPR,
    MigrationStep,
    ProposedFileChange,
    RegressionProtectionReport,
    RepositoryBaseline,
    RollbackPlan,
    TestCaseRecord,
    TestExecutionEvidence,
)
from workers.intelligence.dna_analyzer import analyze_repository
from workers.intelligence.repo_analysis_compiler import RepositoryAnalysisCompiler
from workers.testing.security_gate import SecurityGate

_CODE_EXTENSIONS = frozenset({".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs"})
_JS_TEST_RE = re.compile(r"""\b(?:it|test)\s*\(\s*['"`]([^'"`]+)['"`]""")


def _norm_path(path: str) -> str:
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.strip("/")


def _is_test_path(rel_path: str) -> bool:
    norm = _norm_path(rel_path)
    parts = norm.split("/")
    name = parts[-1] if parts else ""
    return (
        "tests" in parts
        or "__tests__" in parts
        or name.startswith("test_")
        or ".test." in name
        or ".spec." in name
    )


def _is_code_source_path(rel_path: str) -> bool:
    norm = _norm_path(rel_path)
    return not _is_test_path(norm) and Path(norm).suffix.lower() in _CODE_EXTENSIONS


def _path_matches_rule(rel_path: str, rule: str) -> bool:
    norm_path = _norm_path(rel_path)
    norm_rule = _norm_path(rule)
    if not norm_rule:
        return False
    if norm_path == norm_rule:
        return True
    if norm_path.startswith(f"{norm_rule}/"):
        return True
    return fnmatch.fnmatch(norm_path, norm_rule)


def _is_path_in_scope(rel_path: str, scope: EvolutionScope) -> tuple[bool, str | None]:
    norm = _norm_path(rel_path)
    for forbidden in scope.forbidden_paths:
        if _path_matches_rule(norm, forbidden):
            return False, f"{norm} matches forbidden path '{forbidden}'"
    if scope.approved_paths and not any(
        _path_matches_rule(norm, rule) for rule in scope.approved_paths
    ):
        return False, f"{norm} is outside approved_paths"
    return True, None


def _classify_layer(rel_path: str, api_files: set[str], schema_files: set[str]) -> str:
    norm = _norm_path(rel_path).lower()
    parts = set(norm.split("/"))
    if _is_test_path(norm):
        return "tests"
    if norm in api_files or "routes" in norm or "api" in parts or "controllers" in parts:
        return "api"
    if norm in schema_files or "models" in parts or "schemas" in parts or "common_models" in parts:
        return "domain_models"
    if "workers" in parts or "services" in parts or "foundry" in parts or "intelligence" in parts:
        return "services_workers"
    if "migrations" in parts or "db" in parts or "repositories" in parts:
        return "data_persistence"
    if (
        "dashboard" in parts
        or "frontend" in parts
        or "ui" in parts
        or norm.endswith((".tsx", ".jsx", ".css"))
    ):
        return "ui_frontend"
    if norm.endswith((".toml", ".yaml", ".yml", ".json", ".tf")) or "dockerfile" in norm:
        return "config_infra"
    return "core_modules"


def _extract_test_cases(repo_path: Path, rel_path: str) -> list[str]:
    """Extract deterministic test case identifiers from a Python or JS/TS test file."""
    full_path = repo_path / rel_path
    if not full_path.is_file():
        return []
    text = full_path.read_text(encoding="utf-8", errors="ignore")
    suffix = full_path.suffix.lower()
    cases: list[str] = []

    if suffix == ".py":
        try:
            tree = ast.parse(text, filename=rel_path)
        except SyntaxError:
            return []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
                "test_"
            ):
                cases.append(f"{rel_path}::{node.name}")
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                for item in node.body:
                    if isinstance(
                        item, (ast.FunctionDef, ast.AsyncFunctionDef)
                    ) and item.name.startswith("test_"):
                        cases.append(f"{rel_path}::{node.name}::{item.name}")
    elif suffix in {".js", ".jsx", ".ts", ".tsx"}:
        for match in _JS_TEST_RE.finditer(text):
            cases.append(f"{rel_path}::{match.group(1)}")

    return sorted(set(cases))


def _format_api_signature(api: dict[str, Any]) -> str:
    method = str(api.get("method", "ANY")).upper()
    path = str(api.get("path", "/"))
    handler = str(api.get("handler", ""))
    return f"{method} {path} ({handler})" if handler else f"{method} {path}"


def _format_schema_signature(schema: dict[str, Any]) -> str:
    path = _norm_path(str(schema.get("path", "")))
    name = str(schema.get("name", "Unknown"))
    return f"{path}::{name}" if path else name


def _resolve_import_targets(
    importer: str,
    imports: list[str],
    all_files: list[str],
) -> list[str]:
    """Map raw import strings to repository-relative file paths."""
    by_module_key: dict[str, list[str]] = {}
    for rel in all_files:
        norm = _norm_path(rel)
        stem = Path(norm).with_suffix("")
        dotted = ".".join(stem.parts)
        by_module_key.setdefault(dotted, []).append(norm)
        by_module_key.setdefault(stem.name, []).append(norm)
        if stem.name == "__init__" and len(stem.parts) > 1:
            pkg_dotted = ".".join(stem.parts[:-1])
            by_module_key.setdefault(pkg_dotted, []).append(norm)

    importer_dir = _norm_path(str(Path(importer).parent))
    targets: set[str] = set()
    for raw in imports:
        cleaned = raw.strip().lstrip(".")
        if not cleaned:
            continue
        if cleaned in by_module_key:
            targets.update(by_module_key[cleaned])
        last_part = cleaned.split(".")[-1]
        if last_part in by_module_key:
            for candidate in by_module_key[last_part]:
                if (importer_dir and candidate.startswith(f"{importer_dir}/")) or (
                    last_part == cleaned
                ):
                    targets.add(candidate)
        # Relative JS/TS import resolution
        if raw.startswith(".") and importer_dir:
            rel_candidate = _norm_path(str((Path(importer_dir) / raw).as_posix()))
            for ext in ("", ".py", ".ts", ".tsx", ".js", ".jsx"):
                probe = f"{rel_candidate}{ext}"
                if probe in all_files:
                    targets.add(probe)

    targets.discard(_norm_path(importer))
    return sorted(targets)


class ExistingProjectEvolutionEngine:
    """P3-07 Existing-project evolution engine."""

    def __init__(
        self,
        *,
        compiler: RepositoryAnalysisCompiler | None = None,
        security_gate: SecurityGate | None = None,
    ) -> None:
        self._compiler = compiler or RepositoryAnalysisCompiler()
        self._security_gate = security_gate or SecurityGate()

    def capture_baseline(self, repo_path: Path, *, project_name: str) -> RepositoryBaseline:
        """Capture immutable repository baseline and reconstruct architecture."""
        if not repo_path.is_dir():
            raise ValueError(f"Repository path not found: {repo_path}")

        dna = analyze_repository(repo_path, name=project_name)
        compiled = self._compiler.compile(repo_path)
        analysis = compiled["analysis"]
        file_cache: dict[str, dict[str, Any]] = compiled.get("file_cache", {})
        gate = self._security_gate.run(repo_path)

        file_hashes = {
            _norm_path(path): str(meta.get("sha256", ""))
            for path, meta in sorted(file_cache.items())
        }
        file_imports = {
            _norm_path(path): sorted(set(str(i) for i in meta.get("imports", [])))
            for path, meta in sorted(file_cache.items())
        }

        apis = list(analysis.get("apis", []))
        schemas = list(analysis.get("schemas", []))
        entrypoints = list(analysis.get("entrypoints", []))
        api_files = {_norm_path(str(a.get("path", ""))) for a in apis if a.get("path")}
        schema_files = {_norm_path(str(s.get("path", ""))) for s in schemas if s.get("path")}
        entrypoint_files = {
            _norm_path(str(e.get("path", ""))) for e in entrypoints if e.get("path")
        }

        layer_buckets: dict[str, list[str]] = {}
        for rel in sorted(file_hashes):
            layer = _classify_layer(rel, api_files, schema_files)
            layer_buckets.setdefault(layer, []).append(rel)

        architecture_layers = [
            ArchitectureLayerSummary(
                layer=layer,
                modules=mods,
                entrypoints=[m for m in mods if m in entrypoint_files],
                api_count=sum(1 for a in apis if _norm_path(str(a.get("path", ""))) in mods),
                schema_count=sum(1 for s in schemas if _norm_path(str(s.get("path", ""))) in mods),
            )
            for layer, mods in sorted(layer_buckets.items())
        ]

        canonical_payload = json.dumps(
            {
                "project_name": project_name,
                "snapshot_id": compiled.get("snapshot_id", ""),
                "file_hashes": file_hashes,
                "security_passed": gate.passed,
                "finding_count": len(gate.findings),
            },
            sort_keys=True,
        ).encode("utf-8")
        baseline_hash = hashlib.sha256(canonical_payload).hexdigest()
        baseline_id = f"base-{baseline_hash[:12]}"

        return RepositoryBaseline(
            baseline_id=baseline_id,
            project_name=project_name,
            repo_path=str(repo_path),
            snapshot_id=str(compiled.get("snapshot_id", "")),
            commit_sha=compiled.get("commit_sha") or dna["identity"].get("commit_sha"),
            captured_at=datetime.now(UTC).isoformat(),
            baseline_hash=baseline_hash,
            dna_summary=dna["technology"],
            languages=list(dna["technology"].get("languages", [])),
            dependencies=list(dna["technology"].get("dependencies", [])),
            packages=sorted(
                str(p.get("name", p)) if isinstance(p, dict) else str(p)
                for p in analysis.get("packages", [])
            ),
            modules=sorted(file_hashes.keys()),
            apis=apis,
            events=list(analysis.get("events", [])),
            schemas=schemas,
            interfaces=list(analysis.get("interfaces", [])),
            entrypoints=entrypoints,
            permissions=list(analysis.get("permissions", [])),
            file_hashes=file_hashes,
            file_imports=file_imports,
            architecture_layers=architecture_layers,
            security_passed=gate.passed,
            security_finding_count=len(gate.findings),
            security_findings=[
                f if isinstance(f, dict) else getattr(f, "__dict__", {"finding": str(f)})
                for f in gate.findings
            ],
        )

    def inventory_existing_behavior(
        self,
        repo_path: Path,
        baseline: RepositoryBaseline,
    ) -> BehaviorInventory:
        """Inventory existing tests, test-to-source links, and observable public behavior."""
        compiled = self._compiler.compile(repo_path)
        raw_map: Any = compiled["analysis"].get("test_to_source_map", [])
        test_to_source_map: dict[str, list[str]] = {}
        if isinstance(raw_map, dict):
            for test_path, srcs in sorted(raw_map.items()):
                test_to_source_map[_norm_path(test_path)] = sorted(_norm_path(str(s)) for s in srcs)
        elif isinstance(raw_map, list):
            for entry in raw_map:
                if not isinstance(entry, dict) or not entry.get("test_file"):
                    continue
                tf = _norm_path(str(entry["test_file"]))
                targets = [
                    _norm_path(str(t["source"] if isinstance(t, dict) else t))
                    for t in entry.get("targets", [])
                    if (t.get("source") if isinstance(t, dict) else t)
                ]
                test_to_source_map[tf] = sorted(set(targets))

        test_files = sorted(
            set(test_to_source_map.keys()) | {m for m in baseline.modules if _is_test_path(m)}
        )

        test_cases: list[TestCaseRecord] = []
        for tf in test_files:
            targets = test_to_source_map.get(tf, [])
            extracted = _extract_test_cases(repo_path, tf)
            for tc_id in extracted:
                name = tc_id.split("::", 1)[1] if "::" in tc_id else tc_id
                test_cases.append(
                    TestCaseRecord(
                        test_id=tc_id,
                        file_path=tf,
                        name=name,
                        target_sources=targets,
                    )
                )

        covered_sources: set[str] = set()
        for srcs in test_to_source_map.values():
            covered_sources.update(srcs)

        untested_modules = sorted(
            m for m in baseline.modules if _is_code_source_path(m) and m not in covered_sources
        )

        public_apis = sorted({_format_api_signature(a) for a in baseline.apis})
        public_schemas = sorted({_format_schema_signature(s) for s in baseline.schemas})
        public_entrypoints = sorted(
            {_norm_path(str(e.get("path", ""))) for e in baseline.entrypoints if e.get("path")}
        )

        inv_hash = hashlib.sha256(
            json.dumps(
                {
                    "baseline_id": baseline.baseline_id,
                    "test_cases": [tc.test_id for tc in test_cases],
                    "public_apis": public_apis,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

        return BehaviorInventory(
            inventory_id=f"inv-{inv_hash[:12]}",
            baseline_id=baseline.baseline_id,
            test_files=test_files,
            test_cases=test_cases,
            test_to_source_map=test_to_source_map,
            public_apis=public_apis,
            public_schemas=public_schemas,
            public_entrypoints=public_entrypoints,
            untested_modules=untested_modules,
            captured_before_changes=True,
        )

    def analyze_change_impact(
        self,
        baseline: RepositoryBaseline,
        inventory: BehaviorInventory,
        scope: EvolutionScope,
    ) -> ChangeImpactAnalysis:
        """Compute direct, transitive, API, schema, test, and out-of-scope impacts."""
        all_files = sorted(baseline.modules)
        dependency_graph: dict[str, list[str]] = {}
        reverse_graph: dict[str, set[str]] = {f: set() for f in all_files}

        for src, imports in baseline.file_imports.items():
            targets = _resolve_import_targets(src, imports, all_files)
            dependency_graph[src] = targets
            for tgt in targets:
                reverse_graph.setdefault(tgt, set()).add(src)

        if scope.target_modules:
            directly_affected = sorted(
                f
                for f in all_files
                if any(_path_matches_rule(f, target) for target in scope.target_modules)
            )
        elif scope.approved_paths:
            directly_affected = sorted(
                f
                for f in all_files
                if any(_path_matches_rule(f, rule) for rule in scope.approved_paths)
                and not any(_path_matches_rule(f, fpath) for fpath in scope.forbidden_paths)
            )
        else:
            directly_affected = sorted(f for f in all_files if _is_code_source_path(f))

        # BFS over reverse dependencies to find transitively impacted non-test files
        visited: set[str] = set(directly_affected)
        queue: deque[str] = deque(directly_affected)
        transitive: set[str] = set()
        while queue:
            current = queue.popleft()
            for dependent in sorted(reverse_graph.get(current, set())):
                if dependent not in visited:
                    visited.add(dependent)
                    if not _is_test_path(dependent):
                        transitive.add(dependent)
                    queue.append(dependent)

        transitively_affected = sorted(transitive)
        all_impacted = set(directly_affected) | transitive

        affected_apis = sorted(
            {
                _format_api_signature(a)
                for a in baseline.apis
                if _norm_path(str(a.get("path", ""))) in all_impacted
            }
        )
        affected_schemas = sorted(
            {
                _format_schema_signature(s)
                for s in baseline.schemas
                if _norm_path(str(s.get("path", ""))) in all_impacted
            }
        )

        affected_tests_set: set[str] = set()
        for tf, targets in inventory.test_to_source_map.items():
            if tf in all_impacted or any(t in all_impacted for t in targets):
                affected_tests_set.add(tf)
        for tf in inventory.test_files:
            if tf in all_impacted:
                affected_tests_set.add(tf)
        affected_tests = sorted(affected_tests_set)

        out_of_scope_impacts = sorted(
            f for f in transitively_affected if not _is_path_in_scope(f, scope)[0]
        )

        risk_reasons: list[str] = []
        risk_level: str = "low"
        untested_direct = [f for f in directly_affected if f in inventory.untested_modules]

        if not baseline.security_passed:
            risk_level = "critical"
            risk_reasons.append(
                f"Baseline has {baseline.security_finding_count} unresolved security finding(s)."
            )
        if any(
            any(_path_matches_rule(f, fp) for fp in scope.forbidden_paths)
            for f in directly_affected
        ):
            risk_level = "critical"
            risk_reasons.append("Directly affected files intersect forbidden_paths.")
        if out_of_scope_impacts:
            if risk_level != "critical":
                risk_level = "high"
            risk_reasons.append(
                f"{len(out_of_scope_impacts)} transitively impacted file(s) fall outside approved scope."
            )
        if untested_direct:
            if risk_level == "low":
                risk_level = "medium"
            risk_reasons.append(
                f"{len(untested_direct)} directly affected module(s) lack baseline test coverage."
            )
        if affected_apis or affected_schemas:
            if risk_level == "low":
                risk_level = "medium"
            risk_reasons.append(
                f"Change touches {len(affected_apis)} API(s) and {len(affected_schemas)} schema(s)."
            )

        return ChangeImpactAnalysis(
            directly_affected_files=directly_affected,
            transitively_affected_files=transitively_affected,
            affected_apis=affected_apis,
            affected_schemas=affected_schemas,
            affected_tests=affected_tests,
            out_of_scope_impacts=out_of_scope_impacts,
            dependency_graph=dependency_graph,
            risk_level=risk_level,  # type: ignore[arg-type]
            risk_reasons=risk_reasons,
        )

    def build_migration_and_rollback_plan(
        self,
        baseline: RepositoryBaseline,
        inventory: BehaviorInventory,
        impact: ChangeImpactAnalysis,
        scope: EvolutionScope,
    ) -> tuple[list[MigrationStep], RollbackPlan]:
        """Create an ordered migration/refactor plan and concrete rollback plan."""
        steps: list[MigrationStep] = []
        order = 1

        untested_targets = [
            f
            for f in impact.directly_affected_files
            if f in inventory.untested_modules and _is_code_source_path(f)
        ]
        if untested_targets or not inventory.test_files:
            steps.append(
                MigrationStep(
                    step_id=f"step-{order:02d}-baseline-tests",
                    order=order,
                    title="Capture characterization tests for untested target modules",
                    change_type="baseline_tests",
                    target_files=untested_targets or impact.directly_affected_files[:5],
                    rationale="Lock in existing behavior before modifying production code.",
                    preconditions=[f"Baseline {baseline.baseline_id} captured"],
                    verification_tests=inventory.test_files[:10],
                    rollback_action="Revert newly added characterization test files.",
                )
            )
            order += 1

        if not baseline.security_passed:
            steps.append(
                MigrationStep(
                    step_id=f"step-{order:02d}-security-remediation",
                    order=order,
                    title="Resolve baseline security gate findings",
                    change_type="security_fix",
                    target_files=impact.directly_affected_files[: scope.max_files_per_pr],
                    rationale=f"Baseline has {baseline.security_finding_count} security finding(s).",
                    preconditions=["Baseline security report archived"],
                    verification_tests=impact.affected_tests,
                    rollback_action="git checkout baseline commit for security-patched files.",
                )
            )
            order += 1

        scoped_code_files = [
            f
            for f in impact.directly_affected_files
            if _is_code_source_path(f) and _is_path_in_scope(f, scope)[0]
        ]
        batch_size = max(1, scope.max_files_per_pr)
        for idx in range(0, max(1, len(scoped_code_files)), batch_size):
            batch = scoped_code_files[idx : idx + batch_size]
            if not batch:
                break
            related_tests = sorted(
                {
                    tf
                    for tf, targets in inventory.test_to_source_map.items()
                    if any(t in batch for t in targets)
                }
            )
            steps.append(
                MigrationStep(
                    step_id=f"step-{order:02d}-evolve-batch",
                    order=order,
                    title=f"Apply scoped evolution to {', '.join(Path(f).name for f in batch[:3])}",
                    change_type="refactor",
                    target_files=batch,
                    rationale=scope.goal,
                    preconditions=[
                        f"Behavior inventory {inventory.inventory_id} recorded",
                        "All target files verified within approved scope",
                    ],
                    verification_tests=related_tests or impact.affected_tests,
                    rollback_action=f"Restore {len(batch)} file(s) from baseline {baseline.baseline_id}.",
                )
            )
            order += 1

        steps.append(
            MigrationStep(
                step_id=f"step-{order:02d}-verify-evidence",
                order=order,
                title="Run regression suite and generate before/after evidence",
                change_type="verification",
                target_files=impact.affected_tests or inventory.test_files,
                rationale="Prove existing tests pass, new tests cover changes, and no regressions occurred.",
                preconditions=["All evolution batches applied"],
                verification_tests=sorted(set(inventory.test_files) | set(impact.affected_tests)),
                rollback_action="Execute RollbackPlan restore_commands if evidence verdict is blocked.",
            )
        )

        affected_checksums = {
            f: baseline.file_hashes[f]
            for f in sorted(
                set(impact.directly_affected_files) | set(impact.transitively_affected_files)
            )
            if f in baseline.file_hashes
        }
        restore_commands: list[str] = []
        if baseline.commit_sha:
            restore_commands.append(f"git revert --no-commit {baseline.commit_sha}..HEAD")
            if affected_checksums:
                sample = " ".join(sorted(affected_checksums.keys())[:10])
                restore_commands.append(f"git checkout {baseline.commit_sha} -- {sample}")
        else:
            restore_commands.append("git checkout -- .")
            restore_commands.append(
                f"# Restore files matching snapshot {baseline.snapshot_id} checksums"
            )

        rollback_plan = RollbackPlan(
            strategy="git_revert_and_snapshot_restore",
            baseline_id=baseline.baseline_id,
            baseline_snapshot_id=baseline.snapshot_id,
            baseline_commit_sha=baseline.commit_sha,
            affected_file_checksums=affected_checksums,
            restore_commands=restore_commands,
            verification_command="pytest",
            verified_ready=bool(restore_commands and baseline.baseline_id),
        )
        return steps, rollback_plan

    def generate_incremental_prs(
        self,
        *,
        project_name: str,
        scope: EvolutionScope,
        steps: list[MigrationStep],
        inventory: BehaviorInventory,
        rollback_plan: RollbackPlan,
    ) -> list[IncrementalPR]:
        """Partition migration steps into small, independently reviewable incremental PRs."""
        prs: list[IncrementalPR] = []
        slug = re.sub(r"[^a-z0-9]+", "-", project_name.lower()).strip("-") or "project"

        actionable_steps = [s for s in steps if s.change_type != "verification"]
        if not actionable_steps:
            actionable_steps = steps

        for idx, step in enumerate(actionable_steps, start=1):
            scope_files = [f for f in step.target_files if _is_path_in_scope(f, scope)[0]][
                : scope.max_files_per_pr
            ]
            new_tests = [
                f"tests/unit/test_{Path(f).stem}_evolution.py"
                for f in scope_files
                if _is_code_source_path(f)
            ]
            preserved_tests = sorted(set(step.verification_tests) & set(inventory.test_files))
            prs.append(
                IncrementalPR(
                    pr_index=idx,
                    branch_name=f"evolve/{slug}/pr-{idx:02d}-{step.change_type}",
                    title=f"[Evolution {idx}/{len(actionable_steps)}] {step.title}",
                    summary=f"{step.rationale} (step={step.step_id}, files={len(scope_files)})",
                    scope_files=scope_files,
                    new_or_updated_tests=new_tests,
                    preserved_tests=preserved_tests,
                    depends_on_pr_indices=[idx - 1] if idx > 1 else [],
                    rollback_instructions=list(rollback_plan.restore_commands),
                    acceptance_checklist=[
                        "All modified files stay strictly within approved scope.",
                        "Existing tests remain preserved unless explicitly marked obsolete.",
                        "New or updated tests cover every changed source behavior.",
                        "Before/after evidence passes security and regression checks.",
                    ],
                )
            )
        return prs

    def validate_changes(
        self,
        *,
        baseline: RepositoryBaseline,
        inventory: BehaviorInventory,
        scope: EvolutionScope,
        proposed_changes: list[ProposedFileChange],
        after_security_finding_count: int | None = None,
    ) -> RegressionProtectionReport:
        """Enforce scope boundaries, existing test preservation, new-test coverage, and security."""
        scope_violations: list[str] = []
        removed_tests: list[str] = []
        authorized_obsolete: list[str] = []
        uncovered_sources: list[str] = []
        security_regressions: list[str] = []

        existing_test_files = set(inventory.test_files)
        existing_test_ids = {tc.test_id for tc in inventory.test_cases}
        existing_test_names = {tc.name for tc in inventory.test_cases}
        obsolete_map = {k.strip(): v.strip() for k, v in scope.obsolete_tests.items() if v.strip()}

        changed_code_files: list[str] = []
        added_or_updated_test_files: set[str] = set()
        new_test_count = 0

        for change in proposed_changes:
            norm = _norm_path(change.path)
            allowed, reason = _is_path_in_scope(norm, scope)
            if not allowed and reason:
                scope_violations.append(reason)

            # Check deleted existing test file
            if change.change_type == "deleted" and norm in existing_test_files:
                if norm in obsolete_map:
                    authorized_obsolete.append(norm)
                else:
                    removed_tests.append(norm)

            # Check individually removed test cases
            for tc in change.removed_tests:
                if (
                    tc in existing_test_ids
                    or tc in existing_test_names
                    or tc in existing_test_files
                ):
                    if tc in obsolete_map or norm in obsolete_map:
                        authorized_obsolete.append(tc)
                    else:
                        removed_tests.append(tc)

            if _is_test_path(norm) and change.change_type in {"added", "modified"}:
                added_or_updated_test_files.add(norm)
                new_test_count += max(
                    len(change.added_tests), 1 if change.change_type == "added" else 0
                )
            elif change.added_tests:
                new_test_count += len(change.added_tests)

            if _is_code_source_path(norm):
                changed_code_files.append(norm)

        # Verify new tests cover changed source behavior
        if scope.require_new_tests and changed_code_files:
            if new_test_count == 0 and not added_or_updated_test_files:
                uncovered_sources.extend(sorted(set(changed_code_files)))
            else:
                # If test files were updated/added without explicit added_tests, check coverage mapping
                for src in sorted(set(changed_code_files)):
                    src_stem = Path(src).stem
                    covered_by_updated = any(
                        src in inventory.test_to_source_map.get(tf, []) or src_stem in Path(tf).stem
                        for tf in added_or_updated_test_files
                    )
                    if not covered_by_updated and new_test_count == 0:
                        uncovered_sources.append(src)

        if (
            after_security_finding_count is not None
            and after_security_finding_count > baseline.security_finding_count
        ):
            delta = after_security_finding_count - baseline.security_finding_count
            security_regressions.append(
                f"Security findings increased by {delta} "
                f"(before={baseline.security_finding_count}, after={after_security_finding_count})."
            )

        blocking_reasons: list[str] = []
        if scope_violations:
            blocking_reasons.append(f"Scope violations detected: {', '.join(scope_violations)}")
        if removed_tests:
            blocking_reasons.append(
                f"Existing tests removed without explicit obsolescence approval: {', '.join(sorted(set(removed_tests)))}"
            )
        if uncovered_sources:
            blocking_reasons.append(
                f"Changed source files lack new/updated test coverage: {', '.join(sorted(set(uncovered_sources)))}"
            )
        if security_regressions:
            blocking_reasons.extend(security_regressions)

        total_existing_tests = len(inventory.test_cases) or len(inventory.test_files)
        preserved_count = max(
            0, total_existing_tests - len(set(removed_tests)) - len(set(authorized_obsolete))
        )

        return RegressionProtectionReport(
            passed=len(blocking_reasons) == 0,
            scope_violations=sorted(set(scope_violations)),
            removed_tests=sorted(set(removed_tests)),
            authorized_obsolete_tests=sorted(set(authorized_obsolete)),
            uncovered_source_changes=sorted(set(uncovered_sources)),
            security_regressions=security_regressions,
            preserved_test_count=preserved_count,
            new_test_count=new_test_count,
            blocking_reasons=blocking_reasons,
        )

    def collect_before_after_evidence(
        self,
        *,
        before_baseline: RepositoryBaseline,
        before_inventory: BehaviorInventory,
        after_repo_path: Path,
        project_name: str,
        scope: EvolutionScope,
        rollback_plan: RollbackPlan | None = None,
        test_execution: TestExecutionEvidence | None = None,
    ) -> BeforeAfterEvidence:
        """Compute verifiable before/after evidence comparing baseline vs post-change repository."""
        after_baseline = self.capture_baseline(after_repo_path, project_name=project_name)
        after_inventory = self.inventory_existing_behavior(after_repo_path, after_baseline)

        before_files = before_baseline.file_hashes
        after_files = after_baseline.file_hashes

        files_added = sorted(set(after_files) - set(before_files))
        files_removed = sorted(set(before_files) - set(after_files))
        files_modified = sorted(
            f for f in set(before_files) & set(after_files) if before_files[f] != after_files[f]
        )

        before_apis = set(before_inventory.public_apis)
        after_apis = set(after_inventory.public_apis)
        apis_added = sorted(after_apis - before_apis)
        apis_removed = sorted(before_apis - after_apis)
        apis_preserved = sorted(before_apis & after_apis)

        before_test_ids = {tc.test_id for tc in before_inventory.test_cases}
        after_test_ids = {tc.test_id for tc in after_inventory.test_cases}
        tests_preserved = sorted(before_test_ids & after_test_ids)
        tests_added = sorted(after_test_ids - before_test_ids)
        raw_tests_removed = sorted(before_test_ids - after_test_ids)

        obsolete_map = {k.strip(): v.strip() for k, v in scope.obsolete_tests.items() if v.strip()}
        obsolete_authorized = sorted(
            t for t in raw_tests_removed if t in obsolete_map or t.split("::", 1)[0] in obsolete_map
        )
        unauthorized_removed_tests = sorted(set(raw_tests_removed) - set(obsolete_authorized))

        # Construct observed file changes and run regression protection
        observed_changes: list[ProposedFileChange] = []
        for f in files_added:
            added_in_file = [t for t in tests_added if t.startswith(f"{f}::")]
            observed_changes.append(
                ProposedFileChange(path=f, change_type="added", added_tests=added_in_file)
            )
        for f in files_modified:
            added_in_file = [t for t in tests_added if t.startswith(f"{f}::")]
            removed_in_file = [t for t in raw_tests_removed if t.startswith(f"{f}::")]
            observed_changes.append(
                ProposedFileChange(
                    path=f,
                    change_type="modified",
                    added_tests=added_in_file,
                    removed_tests=removed_in_file,
                )
            )
        for f in files_removed:
            removed_in_file = [t for t in raw_tests_removed if t.startswith(f"{f}::")]
            observed_changes.append(
                ProposedFileChange(path=f, change_type="deleted", removed_tests=removed_in_file)
            )

        guard = self.validate_changes(
            baseline=before_baseline,
            inventory=before_inventory,
            scope=scope,
            proposed_changes=observed_changes,
            after_security_finding_count=after_baseline.security_finding_count,
        )

        # Never fabricate tests_passed=True without real execution evidence
        tests_passed: bool | None = None
        blocking_reasons = list(guard.blocking_reasons)
        if test_execution is not None and test_execution.executed:
            tests_passed = test_execution.failed_count == 0 and test_execution.exit_code == 0
            if not tests_passed:
                blocking_reasons.append(
                    f"Test execution failed (failed={test_execution.failed_count}, "
                    f"exit_code={test_execution.exit_code})."
                )

        rollback_ready = True if rollback_plan is None else rollback_plan.verified_ready
        if not rollback_ready:
            blocking_reasons.append("Rollback plan is not verified ready.")

        security_delta = (
            after_baseline.security_finding_count - before_baseline.security_finding_count
        )
        verdict = "approved" if not blocking_reasons else "blocked"

        return BeforeAfterEvidence(
            baseline_id=before_baseline.baseline_id,
            after_baseline_id=after_baseline.baseline_id,
            files_added=files_added,
            files_modified=files_modified,
            files_removed=files_removed,
            apis_added=apis_added,
            apis_removed=apis_removed,
            apis_preserved=apis_preserved,
            tests_preserved=tests_preserved,
            tests_added=tests_added,
            tests_removed=unauthorized_removed_tests,
            obsolete_tests_authorized=obsolete_authorized,
            security_findings_before=before_baseline.security_finding_count,
            security_findings_after=after_baseline.security_finding_count,
            security_delta=security_delta,
            test_execution=test_execution,
            tests_passed=tests_passed,
            scope_compliance_passed=len(guard.scope_violations) == 0,
            regression_protection_passed=guard.passed,
            rollback_ready=rollback_ready,
            evidence_verdict=verdict,  # type: ignore[arg-type]
            blocking_reasons=blocking_reasons,
        )

    def plan_evolution(
        self,
        repo_path: Path,
        *,
        project_name: str,
        scope: EvolutionScope | None = None,
    ) -> dict[str, Any]:
        """Run end-to-end baseline, behavior inventory, impact, migration/rollback, and PR planning."""
        effective_scope = scope or EvolutionScope()
        baseline = self.capture_baseline(repo_path, project_name=project_name)
        inventory = self.inventory_existing_behavior(repo_path, baseline)
        impact = self.analyze_change_impact(baseline, inventory, effective_scope)
        steps, rollback_plan = self.build_migration_and_rollback_plan(
            baseline, inventory, impact, effective_scope
        )
        incremental_prs = self.generate_incremental_prs(
            project_name=project_name,
            scope=effective_scope,
            steps=steps,
            inventory=inventory,
            rollback_plan=rollback_plan,
        )

        dna = analyze_repository(repo_path, name=project_name)
        recommendations: list[dict[str, str]] = []
        if dna["quality"]["test_file_count"] == 0:
            recommendations.append(
                {
                    "type": "testing",
                    "priority": "HIGH",
                    "action": "Add automated unit tests before refactoring any subsystem.",
                }
            )
        if dna["identity"]["license"] == "unknown":
            recommendations.append(
                {
                    "type": "governance",
                    "priority": "MEDIUM",
                    "action": "Add an explicit LICENSE file for provenance tracking.",
                }
            )
        if not baseline.security_passed:
            recommendations.append(
                {
                    "type": "security",
                    "priority": "CRITICAL",
                    "action": (
                        f"Resolve {baseline.security_finding_count} security finding(s) before release."
                    ),
                }
            )
        if impact.out_of_scope_impacts:
            recommendations.append(
                {
                    "type": "scope",
                    "priority": "HIGH",
                    "action": (
                        f"Review {len(impact.out_of_scope_impacts)} out-of-scope transitive impact(s) "
                        "or expand approved_paths explicitly."
                    ),
                }
            )

        return {
            # Backwards-compatible legacy fields
            "project_name": project_name,
            "dna_summary": baseline.dna_summary,
            "security_passed": baseline.security_passed,
            "finding_count": baseline.security_finding_count,
            "recommendations": recommendations,
            "safe_to_refactor": (
                baseline.security_passed
                and dna["quality"]["test_file_count"] > 0
                and len(impact.out_of_scope_impacts) == 0
            ),
            # P3-07 Existing-project evolution engine outputs
            "scope": effective_scope.model_dump(),
            "baseline": baseline.model_dump(),
            "behavior_inventory": inventory.model_dump(),
            "impact_analysis": impact.model_dump(),
            "migration_plan": [s.model_dump() for s in steps],
            "rollback_plan": rollback_plan.model_dump(),
            "incremental_prs": [pr.model_dump() for pr in incremental_prs],
        }


def plan_project_evolution(
    repo_path: Path,
    *,
    project_name: str,
    scope: EvolutionScope | None = None,
) -> dict[str, Any]:
    """Analyze an existing project and emit a safe, evidence-backed evolution plan."""
    return ExistingProjectEvolutionEngine().plan_evolution(
        repo_path,
        project_name=project_name,
        scope=scope,
    )
