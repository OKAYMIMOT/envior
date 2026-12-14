"""PR 12: Load Built Product Preview & Product Completion Report tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.envior_integration.handoff_contract import (
    DiscoveryHandoffContract,
    GovernancePolicies,
    SourceEvidenceRef,
    ValidationAssessment,
)
from workers.foundry.product_completion_report import ProductCompletionPublisher
from workers.foundry.project_aware_builder import ProjectAwareEnviorBuilder
from workers.testing.independent_product_verifier import (
    REQUIRED_VERIFICATION_GATES,
    GateEvidence,
    IndependentProductVerifier,
)


def _sample_handoff() -> DiscoveryHandoffContract:
    return DiscoveryHandoffContract(
        investigation_id="inv-pr12-001",
        opportunity_id="opp-pr12-coldchain",
        research_questions=["How to prevent regional cold-chain spoilage?"],
        evidence_refs=[
            SourceEvidenceRef(
                source_id="src-usda",
                evidence_id="ev-1",
                uri="https://example.org/usda",
                reliability_score=0.92,
            )
        ],
        validation=ValidationAssessment(
            confidence_score=0.89,
            triangulated_sources=3,
            uncertainty_notes=["Field sensor calibration pending."],
        ),
        problem_statement="Regional hubs lack automated cold-chain excursion alerting.",
        affected_users=["regional food banks", "smallholder farms"],
        requirements=["Ingest telemetry events", "Send threshold alerts"],
        acceptance_criteria=["Alerts fire under 60s"],
        architecture_docs={"ARCHITECTURE.md": "# Arch"},
        policies=GovernancePolicies(max_budget_usd=25.0, max_duration_minutes=30),
    )


def test_publisher_opens_verified_project_in_load_built_and_writes_report(tmp_path: Path) -> None:
    handoff = _sample_handoff()
    build = ProjectAwareEnviorBuilder(tmp_path).build_from_handoff(
        handoff, project_slug="coldchain-live"
    )
    verification = IndependentProductVerifier().verify(
        project_slug="coldchain-live",
        acceptance_criteria=handoff.acceptance_criteria,
        verified_criteria=set(handoff.acceptance_criteria),
        gate_evidence={
            g: GateEvidence(passed=True, evidence_summary="verified")
            for g in REQUIRED_VERIFICATION_GATES
        },
    )

    report = ProductCompletionPublisher().publish(
        handoff=handoff,
        build_evidence=build,
        verification=verification,
        preview_url="http://127.0.0.1:8091",
    )
    assert report.preview.auto_select_project is True
    assert report.preview.is_live_application is True
    assert report.preview.preview_url == "http://127.0.0.1:8091"
    assert "What did Discovery find?" in report.markdown_report
    assert (Path(build.workspace_path) / "PRODUCT_COMPLETION_REPORT.md").exists()
    assert (Path(build.workspace_path) / "load_built_launch.json").exists()


def test_publisher_refuses_unverified_project(tmp_path: Path) -> None:
    handoff = _sample_handoff()
    build = ProjectAwareEnviorBuilder(tmp_path).build_from_handoff(
        handoff, project_slug="broken-app"
    )
    failed_ver = IndependentProductVerifier().verify(
        project_slug="broken-app",
        acceptance_criteria=handoff.acceptance_criteria,
        verified_criteria=set(),
        gate_evidence={},
    )
    with pytest.raises(ValueError, match="Refusing to publish"):
        ProductCompletionPublisher().publish(
            handoff=handoff,
            build_evidence=build,
            verification=failed_ver,
            preview_url="http://127.0.0.1:8092",
        )
