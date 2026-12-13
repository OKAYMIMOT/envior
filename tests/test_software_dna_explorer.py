"""Unit tests for Software DNA Explorer (PR 18.3)."""

import pytest

from packages.network_orchestration.software_dna_explorer import (
    L3_VERIFIED_CAPABILITIES,
    CapabilitySummary,
    QualityMetrics,
    RepositoryDNA,
    SoftwareDNAExplorer,
    StackProfile,
)


def _sample_repo_a() -> RepositoryDNA:
    return RepositoryDNA(
        repo_id="repo-a",
        name="envior-core",
        url="https://github.com/envior/core",
        stack=StackProfile(
            languages=["python"],
            frameworks=["fastapi", "pydantic"],
            runtime="python3.11",
            container_blueprints=["instructor-container-blueprint"],
        ),
        architecture_style="modular-monolith",
        capabilities=[
            CapabilitySummary(
                capability_id="instructor-data-models",
                name="Instructor Data Models",
                category="data-models",
                maturity_level="L3",
                quality_score=92.0,
                verified=True,
            ),
            CapabilitySummary(
                capability_id="custom-router",
                name="Custom Router",
                category="api",
                maturity_level="L1",
                quality_score=70.0,
                verified=False,
            ),
        ],
        quality=QualityMetrics(
            test_coverage=88.5,
            lint_clean=True,
            security_scan_passed=True,
            maintainability_score=85.0,
        ),
        maturity_level="L3",
        reused_capabilities=["instructor-container-blueprint"],
    )


def _sample_repo_b() -> RepositoryDNA:
    return RepositoryDNA(
        repo_id="repo-b",
        name="envior-billing",
        url="https://github.com/envior/billing",
        stack=StackProfile(
            languages=["python", "typescript"],
            frameworks=["fastapi", "react"],
            runtime="python3.11",
            container_blueprints=["resend-python-container-blueprint"],
        ),
        architecture_style="microservices",
        capabilities=[
            CapabilitySummary(
                capability_id="instructor-data-models",
                name="Instructor Data Models",
                category="data-models",
                maturity_level="L3",
                quality_score=92.0,
                verified=True,
            ),
            CapabilitySummary(
                capability_id="stripe-python-api-subsystem",
                name="Stripe Python API Subsystem",
                category="billing",
                maturity_level="L3",
                quality_score=95.0,
                verified=True,
            ),
        ],
        quality=QualityMetrics(
            test_coverage=91.0,
            lint_clean=True,
            security_scan_passed=True,
            maintainability_score=89.0,
        ),
        maturity_level="L4",
        reused_capabilities=["resend-python-container-blueprint"],
    )


def test_register_and_list_repositories() -> None:
    explorer = SoftwareDNAExplorer()
    repo_a = explorer.register_repository(_sample_repo_a())
    repo_b = explorer.register_repository(_sample_repo_b())

    assert explorer.get_repository("repo-a") == repo_a
    assert explorer.get_repository("missing") is None
    assert len(explorer.list_repositories()) == 2
    assert explorer.list_repositories(maturity_level="L4") == [repo_b]
    assert explorer.list_repositories(architecture_style="modular-monolith") == [repo_a]


def test_inspect_capabilities_with_maturity_filter() -> None:
    explorer = SoftwareDNAExplorer()
    explorer.register_repository(_sample_repo_a())

    all_caps = explorer.inspect_capabilities("repo-a")
    assert len(all_caps) == 2

    l3_caps = explorer.inspect_capabilities("repo-a", min_maturity="L3")
    assert len(l3_caps) == 1
    assert l3_caps[0].capability_id == "instructor-data-models"

    with pytest.raises(KeyError):
        explorer.inspect_capabilities("unknown")


def test_compare_repositories() -> None:
    explorer = SoftwareDNAExplorer()
    explorer.register_repository(_sample_repo_a())
    explorer.register_repository(_sample_repo_b())

    comparison = explorer.compare_repositories("repo-a", "repo-b")
    assert comparison.shared_capabilities == ["instructor-data-models"]
    assert "custom-router" in comparison.unique_left
    assert "stripe-python-api-subsystem" in comparison.unique_right
    assert comparison.stack_overlap_score == 0.4
    assert comparison.maturity_delta == -1
    assert any("stripe-python-api-subsystem" in rec for rec in comparison.recommendations)


def test_verified_capability_catalog() -> None:
    catalog = SoftwareDNAExplorer.get_verified_capability_catalog()
    for cap in L3_VERIFIED_CAPABILITIES:
        assert cap in catalog
    assert "stripe-python-api-subsystem" in catalog
    assert "qdrant-client-data-models" in catalog
