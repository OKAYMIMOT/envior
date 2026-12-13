"""Software DNA Explorer (PR 18.3).

Inspects repository stack, architecture, capabilities, quality, maturity,
and repository comparisons using persisted/registered DNA records.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MaturityLevel = Literal["L0", "L1", "L2", "L3", "L4", "L5"]

MATURITY_ORDER: dict[MaturityLevel, int] = {
    "L0": 0,
    "L1": 1,
    "L2": 2,
    "L3": 3,
    "L4": 4,
    "L5": 5,
}

L3_VERIFIED_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


class StackProfile(BaseModel):
    """Technology stack metadata for a repository."""

    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    runtime: str = "python3.11"
    container_blueprints: list[str] = Field(default_factory=list)


class CapabilitySummary(BaseModel):
    """Capability entry extracted from or linked to a repository."""

    capability_id: str
    name: str
    category: str
    maturity_level: MaturityLevel = "L0"
    quality_score: float = Field(default=0.0, ge=0.0, le=100.0)
    verified: bool = False


class QualityMetrics(BaseModel):
    """Reproducible quality and verification metrics for a repository."""

    test_coverage: float = Field(default=0.0, ge=0.0, le=100.0)
    lint_clean: bool = False
    security_scan_passed: bool = False
    maintainability_score: float = Field(default=0.0, ge=0.0, le=100.0)


class RepositoryDNA(BaseModel):
    """Complete Software DNA profile for a repository."""

    repo_id: str
    name: str
    url: str = ""
    stack: StackProfile = Field(default_factory=StackProfile)
    architecture_style: str = "modular"
    capabilities: list[CapabilitySummary] = Field(default_factory=list)
    quality: QualityMetrics = Field(default_factory=QualityMetrics)
    maturity_level: MaturityLevel = "L0"
    reused_capabilities: list[str] = Field(default_factory=list)


class DNAComparison(BaseModel):
    """Comparison result between two RepositoryDNA profiles."""

    left_repo_id: str
    right_repo_id: str
    shared_capabilities: list[str] = Field(default_factory=list)
    unique_left: list[str] = Field(default_factory=list)
    unique_right: list[str] = Field(default_factory=list)
    stack_overlap_score: float = Field(default=0.0, ge=0.0, le=1.0)
    maturity_delta: int = 0
    recommendations: list[str] = Field(default_factory=list)


class SoftwareDNAExplorer:
    """In-memory explorer for inspecting and comparing repository Software DNA."""

    def __init__(self) -> None:
        self._repositories: dict[str, RepositoryDNA] = {}

    def register_repository(self, dna: RepositoryDNA) -> RepositoryDNA:
        """Register or update a repository's Software DNA profile."""
        self._repositories[dna.repo_id] = dna
        return dna

    def get_repository(self, repo_id: str) -> RepositoryDNA | None:
        """Retrieve a repository DNA profile by ID."""
        return self._repositories.get(repo_id)

    def list_repositories(
        self,
        maturity_level: MaturityLevel | None = None,
        architecture_style: str | None = None,
    ) -> list[RepositoryDNA]:
        """List registered repositories with optional maturity and architecture filters."""
        results = list(self._repositories.values())
        if maturity_level is not None:
            results = [r for r in results if r.maturity_level == maturity_level]
        if architecture_style is not None:
            results = [r for r in results if r.architecture_style == architecture_style]
        return results

    def inspect_capabilities(
        self,
        repo_id: str,
        min_maturity: MaturityLevel | None = None,
    ) -> list[CapabilitySummary]:
        """Inspect capabilities for a repository, optionally filtered by minimum maturity."""
        repo = self._repositories.get(repo_id)
        if repo is None:
            raise KeyError(f"Repository '{repo_id}' not found")
        if min_maturity is None:
            return list(repo.capabilities)
        threshold = MATURITY_ORDER[min_maturity]
        return [
            cap
            for cap in repo.capabilities
            if MATURITY_ORDER[cap.maturity_level] >= threshold
        ]

    def compare_repositories(
        self,
        left_repo_id: str,
        right_repo_id: str,
    ) -> DNAComparison:
        """Compare two repositories across capabilities, stack overlap, and maturity."""
        left = self._repositories.get(left_repo_id)
        if left is None:
            raise KeyError(f"Repository '{left_repo_id}' not found")
        right = self._repositories.get(right_repo_id)
        if right is None:
            raise KeyError(f"Repository '{right_repo_id}' not found")

        left_caps = {c.capability_id for c in left.capabilities} | set(left.reused_capabilities)
        right_caps = {c.capability_id for c in right.capabilities} | set(right.reused_capabilities)

        shared = sorted(left_caps & right_caps)
        unique_left = sorted(left_caps - right_caps)
        unique_right = sorted(right_caps - left_caps)

        left_stack = set(left.stack.languages) | set(left.stack.frameworks)
        right_stack = set(right.stack.languages) | set(right.stack.frameworks)
        union_stack = left_stack | right_stack
        stack_overlap = (
            round(len(left_stack & right_stack) / len(union_stack), 4)
            if union_stack
            else 0.0
        )

        maturity_delta = (
            MATURITY_ORDER[left.maturity_level] - MATURITY_ORDER[right.maturity_level]
        )

        recommendations: list[str] = []
        verified_set = set(L3_VERIFIED_CAPABILITIES)
        for cap_id in unique_right:
            if cap_id in verified_set:
                recommendations.append(
                    f"Consider reusing L3-verified capability '{cap_id}' from {right.name}"
                )

        return DNAComparison(
            left_repo_id=left_repo_id,
            right_repo_id=right_repo_id,
            shared_capabilities=shared,
            unique_left=unique_left,
            unique_right=unique_right,
            stack_overlap_score=stack_overlap,
            maturity_delta=maturity_delta,
            recommendations=recommendations,
        )

    @staticmethod
    def get_verified_capability_catalog() -> list[str]:
        """Return the list of L3-verified ENVIOR capabilities."""
        return list(L3_VERIFIED_CAPABILITIES)
