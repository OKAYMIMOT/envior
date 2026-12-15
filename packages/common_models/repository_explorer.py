"""Pydantic v2 contracts for UI-15 — Repository Explorer (Intelligence Environment)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class RepositoryAnalysisState(StrEnum):
    """Distinguishes analyzed repositories from merely discovered/registered ones."""

    ANALYZED = "analyzed"
    ANALYZING = "analyzing"
    DISCOVERED = "discovered"
    FAILED = "failed"


class LicenseComplianceStatus(StrEnum):
    """License compliance classification derived from SPDX detection."""

    PERMISSIVE = "permissive"
    COPYLEFT_REVIEW = "copyleft_review_required"
    UNKNOWN_REVIEW = "unknown_review_required"


class FindingSeverity(StrEnum):
    """Severity levels for repository security, quality, and compliance findings."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class FindingCategory(StrEnum):
    """Domain categories for repository findings."""

    SECURITY = "security"
    QUALITY = "quality"
    COMPLIANCE = "compliance"
    PROVENANCE = "provenance"


class RepositoryFinding(BaseModel):
    """Evidence-backed security, quality, compliance, or provenance finding."""

    finding_id: str
    severity: FindingSeverity
    category: FindingCategory
    title: str
    detail: str
    evidence_ref: str = ""


class RepositorySnapshotSummary(BaseModel):
    """Immutable Software DNA snapshot in a repository's provenance history."""

    snapshot_id: str
    commit_sha: str
    is_pinned_commit: bool
    analyzer_version: str
    license: str = "unknown"
    files_scanned: int = 0
    routes_count: int = 0
    models_count: int = 0
    dependencies_count: int = 0
    test_file_count: int = 0
    created_at: datetime | None = None


class ExtractedCapabilitySummary(BaseModel):
    """Capability extracted from a repository with provenance and maturity metadata."""

    capability_id: str
    name: str
    level: str
    maturity: str
    license: str
    source_commit: str
    tests_passed: bool = False
    critical_findings: int = 0
    quarantined: bool = False
    quarantine_reason: str = ""


class RepositoryArchitectureSignals(BaseModel):
    """Observed languages, frameworks, dependencies, and structural signals."""

    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    manifests: list[str] = Field(default_factory=list)
    api_files: list[str] = Field(default_factory=list)
    container_files: list[str] = Field(default_factory=list)
    sample_tests: list[str] = Field(default_factory=list)
    files_scanned: int = 0
    routes_count: int = 0
    models_count: int = 0
    test_file_count: int = 0
    truncated: bool = False


class RepositoryActionAvailability(BaseModel):
    """Explicit backend support flags so the UI never fakes unsupported actions."""

    can_reingest: bool = False
    reingest_reason: str = ""
    can_compare_snapshots: bool = False
    compare_snapshots_reason: str = ""


class RepositoryExplorerCard(BaseModel):
    """Summary card for the Repository Explorer list and search view."""

    repository_id: str
    name: str
    source_host: str
    source_url: str = ""
    local_path: str = ""
    analysis_state: RepositoryAnalysisState
    analysis_badge_label: str
    commit_sha: str
    is_pinned_commit: bool
    latest_snapshot_id: str | None = None
    analyzer_version: str | None = None
    license: str = "unknown"
    license_evidence: str | None = None
    compliance_status: LicenseComplianceStatus = LicenseComplianceStatus.UNKNOWN_REVIEW
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    dependency_count: int = 0
    extracted_capability_count: int = 0
    snapshot_count: int = 0
    critical_finding_count: int = 0
    warning_finding_count: int = 0
    created_at: datetime | None = None
    last_analyzed_at: datetime | None = None


class RepositoryExplorerDetail(BaseModel):
    """Full Repository Explorer detail view with provenance, signals, capabilities, and findings."""

    card: RepositoryExplorerCard
    architecture: RepositoryArchitectureSignals = Field(
        default_factory=RepositoryArchitectureSignals
    )
    capabilities: list[ExtractedCapabilitySummary] = Field(default_factory=list)
    findings: list[RepositoryFinding] = Field(default_factory=list)
    snapshots: list[RepositorySnapshotSummary] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    actions: RepositoryActionAvailability = Field(
        default_factory=RepositoryActionAvailability
    )


class RepositoryExplorerListResponse(BaseModel):
    """Filtered list response with truthful analyzed vs. discovered counts."""

    total_count: int = 0
    analyzed_count: int = 0
    discovered_count: int = 0
    analyzing_count: int = 0
    failed_count: int = 0
    available_hosts: list[str] = Field(default_factory=list)
    available_languages: list[str] = Field(default_factory=list)
    available_licenses: list[str] = Field(default_factory=list)
    repositories: list[RepositoryExplorerCard] = Field(default_factory=list)


class RepositoryReingestRequest(BaseModel):
    """Request payload to trigger a real re-ingestion of a repository."""

    force: bool = True


class RepositoryReingestResponse(BaseModel):
    """Result of a real repository re-ingestion run."""

    repository_id: str
    snapshot_id: str
    commit_sha: str
    analyzer_version: str
    analysis_state: RepositoryAnalysisState
    cached: bool = False
    files_scanned: int = 0


class RepositoryComparisonResponse(BaseModel):
    """Structured comparison between two repositories or two snapshots."""

    mode: str  # "repositories" or "snapshots"
    left_label: str
    right_label: str
    left_commit_sha: str
    right_commit_sha: str
    left_license: str
    right_license: str
    shared_languages: list[str] = Field(default_factory=list)
    only_left_languages: list[str] = Field(default_factory=list)
    only_right_languages: list[str] = Field(default_factory=list)
    shared_frameworks: list[str] = Field(default_factory=list)
    only_left_frameworks: list[str] = Field(default_factory=list)
    only_right_frameworks: list[str] = Field(default_factory=list)
    added_dependencies: list[str] = Field(default_factory=list)
    removed_dependencies: list[str] = Field(default_factory=list)
    shared_dependencies_count: int = 0
    files_scanned_delta: int = 0
    routes_count_delta: int = 0
    models_count_delta: int = 0
    test_file_count_delta: int = 0
    capability_count_delta: int = 0
