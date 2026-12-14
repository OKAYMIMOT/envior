"""PR 15: Unified ENVIOR & Discovery Command Center Journey tests."""

from __future__ import annotations

from pathlib import Path

from packages.envior_integration.handoff_contract import (
    DiscoveryHandoffContract,
    GovernancePolicies,
    SourceEvidenceRef,
    ValidationAssessment,
)
from packages.foundry_ui.command_center_journey import build_unified_command_center_view
from packages.network_orchestration.mds_workflow_engine import UnifiedMDSWorkflowEngine
from packages.network_orchestration.specialist_orchestrator import IntegratedSpecialistOrchestrator
from workers.foundry.product_completion_report import ProductCompletionPublisher
from workers.foundry.project_aware_builder import ProjectAwareEnviorBuilder
from workers.testing.autonomous_repair_loop import AutonomousRepairLoop, CheckOutcome
from workers.testing.independent_product_verifier import (
    REQUIRED_VERIFICATION_GATES,
    GateEvidence,
    IndependentProductVerifier,
)


def test_unified_command_center_connects_distinct_discovery_and_envior_workspaces(
    tmp_path: Path,
) -> None:
    engine = UnifiedMDSWorkflowEngine(tmp_path / "wf.db")
    job = engine.start_project("proj-cc-1", idempotency_key="idem-cc-1", budget_usd=30.0)
    engine.approve("proj-cc-1", actor="miles")
    for _ in range(7):
        job = engine.advance("proj-cc-1", cost_usd=1.0)

    dossier = IntegratedSpecialistOrchestrator().run_investigation("inv-cc-1", "Cold-Chain Alerts")
    handoff = DiscoveryHandoffContract(
        investigation_id="inv-cc-1",
        opportunity_id="opp-cc-1",
        research_questions=["How to alert on excursions?"],
        evidence_refs=[
            SourceEvidenceRef(
                source_id="s1",
                evidence_id="ev-1",
                uri="https://example.org/1",
                reliability_score=0.9,
            )
        ],
        validation=ValidationAssessment(
            confidence_score=0.88, triangulated_sources=2, uncertainty_notes=["Pilot pending."]
        ),
        problem_statement="Hubs lack automated cold-chain excursion alerts.",
        affected_users=["food banks"],
        requirements=["Ingest telemetry events"],
        acceptance_criteria=["Alerts fire under 60s"],
        architecture_docs={"ARCHITECTURE.md": "# Arch"},
        policies=GovernancePolicies(max_budget_usd=30.0, max_duration_minutes=30),
    )
    build = ProjectAwareEnviorBuilder(tmp_path / "ws").build_from_handoff(
        handoff, project_slug="coldchain-cc"
    )
    repair = AutonomousRepairLoop().run(
        run_targeted=lambda: CheckOutcome(True),
        run_full_regression=lambda: CheckOutcome(True),
        apply_fix=lambda _c, _l, _a: "none",
    )
    ver = IndependentProductVerifier().verify(
        project_slug="coldchain-cc",
        acceptance_criteria=handoff.acceptance_criteria,
        verified_criteria=set(handoff.acceptance_criteria),
        gate_evidence={
            g: GateEvidence(passed=True, evidence_summary="verified")
            for g in REQUIRED_VERIFICATION_GATES
        },
    )
    comp = ProductCompletionPublisher().publish(
        handoff=handoff, build_evidence=build, verification=ver, preview_url="http://127.0.0.1:8095"
    )

    view = build_unified_command_center_view(
        job=job, dossier=dossier, build=build, repair=repair, verification=ver, completion=comp
    )
    assert view.progress_pct == 100
    assert view.discovery_workspace.specialist_count == 7
    assert view.envior_workspace.verification_approved is True
    assert view.envior_workspace.preview_url == "http://127.0.0.1:8095"
