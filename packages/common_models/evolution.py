"""P3-07: Canonical data models for the Existing-Project Evolution Engine."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

EVOLUTION_SCHEMA_VERSION = "1.0.0"


class EvolutionScope(BaseModel):
    """Approved scope and guardrails for an existing-project evolution run."""

    goal: str = Field(default="Safe incremental project evolution", min_length=1)
    approved_paths: list[str] = Field(
        default_factory=list,
        description="Relative file paths or directory prefixes approved for modification.",
    )
    forbidden_paths: list[str] = Field(
        default_factory=list,
        description="Relative file paths or directory prefixes that must never be modified.",
    )
    target_modules: list[str] = Field(
        default_factory=list,
        description="Target module paths or names for change impact analysis.",
    )
    obsolete_tests: dict[str, str] = Field(
        default_factory=dict,
        description="Mapping of explicitly obsolete test_id/test_path -> justification.",
    )
    max_files_per_pr: int = Field(default=5, ge=1, le=50)
    require_new_tests: bool = Field(default=True)


class ArchitectureLayerSummary(BaseModel):
    """Reconstructed architectural layer from static repository analysis."""

    layer: str
    modules: list[str] = Field(default_factory=list)
    entrypoints: list[str] = Field(default_factory=list)
    api_count: int = 0
    schema_count: int = 0


class RepositoryBaseline(BaseModel):
    """Immutable baseline snapshot and reconstructed architecture of an existing repository."""

    schema_version: str = EVOLUTION_SCHEMA_VERSION
    baseline_id: str
    project_name: str
    repo_path: str
    snapshot_id: str
    commit_sha: str | None = None
    captured_at: str
    baseline_hash: str
    dna_summary: dict[str, Any] = Field(default_factory=dict)
    languages: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    packages: list[str] = Field(default_factory=list)
    modules: list[str] = Field(default_factory=list)
    apis: list[dict[str, Any]] = Field(default_factory=list)
    events: list[dict[str, Any]] = Field(default_factory=list)
    schemas: list[dict[str, Any]] = Field(default_factory=list)
    interfaces: list[dict[str, Any]] = Field(default_factory=list)
    entrypoints: list[dict[str, Any]] = Field(default_factory=list)
    permissions: list[dict[str, Any]] = Field(default_factory=list)
    file_hashes: dict[str, str] = Field(default_factory=dict)
    file_imports: dict[str, list[str]] = Field(default_factory=dict)
    architecture_layers: list[ArchitectureLayerSummary] = Field(default_factory=list)
    security_passed: bool = True
    security_finding_count: int = 0
    security_findings: list[dict[str, Any]] = Field(default_factory=list)


class TestCaseRecord(BaseModel):
    """Observed test case captured before changes."""

    __test__ = False

    test_id: str
    file_path: str
    name: str
    target_sources: list[str] = Field(default_factory=list)


class BehaviorInventory(BaseModel):
    """Pre-change inventory of existing tests and observable behaviors."""

    schema_version: str = EVOLUTION_SCHEMA_VERSION
    inventory_id: str
    baseline_id: str
    test_files: list[str] = Field(default_factory=list)
    test_cases: list[TestCaseRecord] = Field(default_factory=list)
    test_to_source_map: dict[str, list[str]] = Field(default_factory=dict)
    public_apis: list[str] = Field(default_factory=list)
    public_schemas: list[str] = Field(default_factory=list)
    public_entrypoints: list[str] = Field(default_factory=list)
    untested_modules: list[str] = Field(default_factory=list)
    captured_before_changes: bool = True


class ChangeImpactAnalysis(BaseModel):
    """Deterministic change impact analysis across module dependencies, APIs, and tests."""

    directly_affected_files: list[str] = Field(default_factory=list)
    transitively_affected_files: list[str] = Field(default_factory=list)
    affected_apis: list[str] = Field(default_factory=list)
    affected_schemas: list[str] = Field(default_factory=list)
    affected_tests: list[str] = Field(default_factory=list)
    out_of_scope_impacts: list[str] = Field(default_factory=list)
    dependency_graph: dict[str, list[str]] = Field(default_factory=dict)
    risk_level: Literal["low", "medium", "high", "critical"] = "low"
    risk_reasons: list[str] = Field(default_factory=list)


class MigrationStep(BaseModel):
    """Atomic, verifiable step in a migration/refactor plan."""

    step_id: str
    order: int
    title: str
    change_type: Literal["baseline_tests", "refactor", "migration", "security_fix", "verification"]
    target_files: list[str] = Field(default_factory=list)
    rationale: str
    preconditions: list[str] = Field(default_factory=list)
    verification_tests: list[str] = Field(default_factory=list)
    rollback_action: str


class RollbackPlan(BaseModel):
    """Concrete, executable rollback path to restore pre-evolution baseline."""

    strategy: str = "git_revert_and_snapshot_restore"
    baseline_id: str
    baseline_snapshot_id: str
    baseline_commit_sha: str | None = None
    affected_file_checksums: dict[str, str] = Field(default_factory=dict)
    restore_commands: list[str] = Field(default_factory=list)
    verification_command: str = "pytest"
    verified_ready: bool = True


class ProposedFileChange(BaseModel):
    """Description of a proposed or observed file modification for regression guarding."""

    path: str = Field(min_length=1)
    change_type: Literal["added", "modified", "deleted"] = "modified"
    removed_tests: list[str] = Field(default_factory=list)
    added_tests: list[str] = Field(default_factory=list)
    reason: str = ""


class RegressionProtectionReport(BaseModel):
    """Result of validating scope, test preservation, new-test coverage, and security."""

    passed: bool
    scope_violations: list[str] = Field(default_factory=list)
    removed_tests: list[str] = Field(default_factory=list)
    authorized_obsolete_tests: list[str] = Field(default_factory=list)
    uncovered_source_changes: list[str] = Field(default_factory=list)
    security_regressions: list[str] = Field(default_factory=list)
    preserved_test_count: int = 0
    new_test_count: int = 0
    blocking_reasons: list[str] = Field(default_factory=list)


class IncrementalPR(BaseModel):
    """Small, reviewable, dependency-ordered PR specification."""

    pr_index: int
    branch_name: str
    title: str
    summary: str
    scope_files: list[str] = Field(default_factory=list)
    new_or_updated_tests: list[str] = Field(default_factory=list)
    preserved_tests: list[str] = Field(default_factory=list)
    depends_on_pr_indices: list[int] = Field(default_factory=list)
    rollback_instructions: list[str] = Field(default_factory=list)
    acceptance_checklist: list[str] = Field(default_factory=list)


class TestExecutionEvidence(BaseModel):
    """Observed test execution result (never fabricated)."""

    __test__ = False

    executed: bool = False
    command: str = ""
    passed_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    exit_code: int | None = None


class BeforeAfterEvidence(BaseModel):
    """Verifiable before/after comparison of an existing-project evolution."""

    schema_version: str = EVOLUTION_SCHEMA_VERSION
    baseline_id: str
    after_baseline_id: str
    files_added: list[str] = Field(default_factory=list)
    files_modified: list[str] = Field(default_factory=list)
    files_removed: list[str] = Field(default_factory=list)
    apis_added: list[str] = Field(default_factory=list)
    apis_removed: list[str] = Field(default_factory=list)
    apis_preserved: list[str] = Field(default_factory=list)
    tests_preserved: list[str] = Field(default_factory=list)
    tests_added: list[str] = Field(default_factory=list)
    tests_removed: list[str] = Field(default_factory=list)
    obsolete_tests_authorized: list[str] = Field(default_factory=list)
    security_findings_before: int = 0
    security_findings_after: int = 0
    security_delta: int = 0
    test_execution: TestExecutionEvidence | None = None
    tests_passed: bool | None = None
    scope_compliance_passed: bool = True
    regression_protection_passed: bool = True
    rollback_ready: bool = True
    evidence_verdict: Literal["approved", "blocked"] = "approved"
    blocking_reasons: list[str] = Field(default_factory=list)
