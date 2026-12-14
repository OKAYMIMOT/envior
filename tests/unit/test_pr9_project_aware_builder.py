"""PR 9: Project-Aware ENVIOR Builder tests."""

from __future__ import annotations

from pathlib import Path

from packages.envior_integration.handoff_contract import (
    DiscoveryHandoffContract,
    GovernancePolicies,
    SourceEvidenceRef,
    ValidationAssessment,
)
from workers.foundry.project_aware_builder import ProjectAwareEnviorBuilder


def test_project_aware_builder_produces_provenance_workspace(tmp_path: Path) -> None:
    handoff = DiscoveryHandoffContract(
        investigation_id="inv-pr9-001",
        opportunity_id="opp-pr9-coldchain",
        research_questions=["How to alert on cold-chain excursions?"],
        evidence_refs=[
            SourceEvidenceRef(
                source_id="src-1",
                evidence_id="ev-1",
                uri="https://example.org/coldchain",
                reliability_score=0.9,
            )
        ],
        validation=ValidationAssessment(
            confidence_score=0.88,
            triangulated_sources=2,
            uncertainty_notes=["Field pilot pending."],
        ),
        problem_statement="Regional hubs lack automated cold-chain excursion alerting.",
        affected_users=["food banks"],
        requirements=["Ingest telemetry events", "Alert"],
        acceptance_criteria=["Alerts fire under 60s"],
        architecture_docs={"ARCHITECTURE.md": "# Arch"},
        policies=GovernancePolicies(max_budget_usd=20.0, max_duration_minutes=20),
    )

    builder = ProjectAwareEnviorBuilder(workspaces_root=tmp_path)
    evidence = builder.build_from_handoff(
        handoff,
        project_slug="coldchain-alerts",
        required_tags=["stripe", "custom-coldchain-sensor"],
    )

    assert evidence.investigation_id == "inv-pr9-001"
    assert len(evidence.reused_capabilities) >= 1
    assert "custom-coldchain-sensor" in evidence.missing_capabilities
    assert len(evidence.ambiguities) == 1  # "Alert" is < 3 words
    assert (Path(evidence.workspace_path) / "assembly.manifest.json").exists()
    assert len(evidence.manifest_sha256) == 64
