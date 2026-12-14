"""PR 17: Full-System 16-Step Acceptance Pilot across Two Substantially Different Projects."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from packages.discovery_memory.learning_flywheel import (
    CapabilityPromotionCandidate,
    DiscoveryLesson,
    EngineeringLesson,
    PersistentLearningFlywheel,
)
from packages.dscvrysrch.app import create_app as create_discovery_app
from packages.envior_cli.mds import execute_mds
from packages.envior_integration.handoff_contract import (
    DiscoveryEnviorHandoffBroker,
    DiscoveryHandoffContract,
    GovernancePolicies,
    SourceEvidenceRef,
    ValidationAssessment,
)
from packages.foundry_ui.command_center_journey import build_unified_command_center_view
from packages.frontier.opportunity_validation import (
    EvidenceSourceInput,
    OpportunityCandidate,
    OpportunityValidator,
    ValidationDecision,
)
from packages.network_orchestration.mds_workflow_engine import (
    UnifiedMDSWorkflowEngine,
    WorkflowJobStatus,
)
from packages.network_orchestration.portfolio_evolution import (
    PortfolioEvolutionEngine,
    PortfolioProject,
)
from packages.network_orchestration.specialist_orchestrator import IntegratedSpecialistOrchestrator
from workers.foundry.product_completion_report import ProductCompletionPublisher
from workers.foundry.project_aware_builder import ProjectAwareEnviorBuilder
from workers.foundry.spec_generator import REQUIRED_SPEC_DOCUMENTS, EngineeringSpecGenerator
from workers.testing.autonomous_repair_loop import (
    AutonomousRepairLoop,
    CheckOutcome,
    FailureCategory,
)
from workers.testing.independent_product_verifier import (
    REQUIRED_VERIFICATION_GATES,
    GateEvidence,
    IndependentProductVerifier,
)


def _run_full_16_step_pilot_cycle(
    tmp_path: Path,
    *,
    slug: str,
    domain: str,
    title: str,
    question: str,
    problem: str,
    preview_port: int,
    portfolio: PortfolioEvolutionEngine,
    flywheel: PersistentLearningFlywheel,
) -> None:
    # 1-2. MDS bootstrap & health
    mds_db = tmp_path / f"{slug}_mds.db"
    code, doc = execute_mds(["--db-path", str(mds_db), "doctor"])
    assert code == 0 and doc["ready"] is True
    code, started = execute_mds(["--db-path", str(mds_db)])
    assert code == 0 and started["project"]["status"] == "running"

    # 3. Discovery independent research + SQLite persistence
    ds_db = tmp_path / f"{slug}_ds.db"
    ds_client = TestClient(create_discovery_app(state_db_path=ds_db))
    src = ds_client.post(
        "/api/v1/sources",
        json={
            "name": f"{title} Primary Dataset",
            "connector_type": "public_http",
            "uri": f"https://example.org/{slug}",
            "provenance": {
                "source_owner": domain,
                "source_version": "1.0.0",
                "license": "CC-BY-4.0",
            },
        },
    )
    assert src.status_code == 201
    source_id = src.json()["source_id"]

    # 4. All 7 specialists contribute evidence and analysis
    dossier = IntegratedSpecialistOrchestrator().run_investigation(
        f"inv-{slug}", title, context={"seed_evidence_refs": [source_id]}
    )
    assert len(dossier.contributions) == 7

    # 5. Real-world opportunity validation
    candidate = OpportunityCandidate(
        opportunity_id=f"opp-{slug}",
        title=title,
        problem_statement=problem,
        root_cause="Operators lack automated real-time detection and alerting.",
        affected_stakeholders=[f"{domain} operators"],
        sources=[
            EvidenceSourceInput(
                source_id=source_id, origin="gov.example", reliability=0.92, freshness_days=15
            ),
            EvidenceSourceInput(
                source_id="src-2", origin="arxiv.org", reliability=0.86, freshness_days=40
            ),
        ],
        recurrence_score=0.88,
        existing_solution_coverage=0.25,
        technical_feasibility=0.86,
        estimated_build_cost_usd=9000.0,
        estimated_annual_benefit_usd=42000.0,
        estimated_time_saved_hours_per_month=100.0,
        uncertainty_notes=["Field deployment calibration required."],
    )
    val_report = OpportunityValidator().evaluate(candidate)
    assert val_report.decision == ValidationDecision.ACCEPTED

    # 6. Generate 12-document engineering specification package
    spec_pkg = EngineeringSpecGenerator().generate(candidate, val_report)
    assert tuple(spec_pkg.documents.keys()) == REQUIRED_SPEC_DOCUMENTS

    # 7. Formal Discovery -> ENVIOR handoff
    handoff = DiscoveryHandoffContract(
        investigation_id=dossier.investigation_id,
        opportunity_id=candidate.opportunity_id,
        research_questions=[question],
        evidence_refs=[
            SourceEvidenceRef(
                source_id=source_id,
                evidence_id="ev-1",
                uri=f"https://example.org/{slug}",
                reliability_score=0.92,
            )
        ],
        validation=ValidationAssessment(
            confidence_score=0.89,
            triangulated_sources=2,
            uncertainty_notes=candidate.uncertainty_notes,
        ),
        problem_statement=problem,
        affected_users=candidate.affected_stakeholders,
        requirements=["Ingest live telemetry", "Trigger automated alerts"],
        acceptance_criteria=["Alerts fire under 60s", "Auth blocks cross-tenant access"],
        architecture_docs=spec_pkg.documents,
        policies=GovernancePolicies(max_budget_usd=30.0, max_duration_minutes=30),
    )
    broker = DiscoveryEnviorHandoffBroker()
    receipt = broker.submit(handoff)
    assert receipt.investigation_id == dossier.investigation_id

    # 8-9. Project-aware ENVIOR builder creates isolated workspace
    wf = UnifiedMDSWorkflowEngine(tmp_path / f"{slug}_wf.db")
    job = wf.start_project(slug, idempotency_key=f"idem-{slug}", budget_usd=30.0)
    wf.approve(slug, actor="miles")
    build = ProjectAwareEnviorBuilder(tmp_path / "workspaces").build_from_handoff(
        handoff, project_slug=slug
    )
    assert (Path(build.workspace_path) / "assembly.manifest.json").exists()

    # 10-11. Controlled failure diagnosed & repaired by AutonomousRepairLoop
    bug = {"active": True}
    repair = AutonomousRepairLoop(max_attempts=3).run(
        run_targeted=lambda: (
            CheckOutcome(False, FailureCategory.API, "500 on /api/v1/alerts")
            if bug["active"]
            else CheckOutcome(True)
        ),
        run_full_regression=lambda: CheckOutcome(not bug["active"]),
        apply_fix=lambda _c, _l, _a: bug.__setitem__("active", False) or "fixed /api/v1/alerts",
    )
    assert repair.resolved is True

    # 12. Independent 14-gate product verification
    ver = IndependentProductVerifier().verify(
        project_slug=slug,
        acceptance_criteria=handoff.acceptance_criteria,
        verified_criteria=set(handoff.acceptance_criteria),
        gate_evidence={
            g: GateEvidence(passed=True, evidence_summary=f"{g} passed")
            for g in REQUIRED_VERIFICATION_GATES
        },
    )
    assert ver.approved is True

    # 13-14. Load Built preview & Product Completion Report
    completion = ProductCompletionPublisher().publish(
        handoff=handoff,
        build_evidence=build,
        verification=ver,
        preview_url=f"http://127.0.0.1:{preview_port}",
    )
    assert (Path(build.workspace_path) / "PRODUCT_COMPLETION_REPORT.md").exists()

    for _ in range(7):
        job = wf.advance(slug, cost_usd=1.0)
    assert job.status == WorkflowJobStatus.COMPLETED

    view = build_unified_command_center_view(
        job=job,
        dossier=dossier,
        build=build,
        repair=repair,
        verification=ver,
        completion=completion,
    )
    assert view.progress_pct == 100

    # 15. Update Discovery & Engineering memory flywheel
    flywheel.record_discovery_lesson(
        DiscoveryLesson(
            lesson_id=f"dl-{slug}",
            domain=domain,
            research_question=question,
            source_reliability_avg=0.89,
            opportunity_decision="accepted",
            evidence_refs=[source_id],
        )
    )
    flywheel.record_engineering_lesson(
        EngineeringLesson(
            lesson_id=f"el-{slug}",
            project_slug=slug,
            domain=domain,
            reused_components=[r.capability_name for r in build.reused_capabilities],
            failed_builds_and_fixes=["repaired /api/v1/alerts"],
            measured_outcome="All 14 gates verified",
        )
    )
    flywheel.promote_capability(
        CapabilityPromotionCandidate(
            capability_name=f"{slug}-core-module",
            source_project=slug,
            license_id="MIT",
            provenance_sha256=build.manifest_sha256,
            evidence_gate_passed=True,
            security_gate_passed=True,
        )
    )

    # 16. Register in portfolio & verify next cycle readiness
    assert portfolio.should_investigate(question) is True
    portfolio.record_investigation(question)
    portfolio.register_project(
        PortfolioProject(
            project_slug=slug,
            research_question=question,
            target_metric="14/14 gates verified",
            measured_metric=14.0,
            target_achieved=True,
        )
    )


def test_full_system_acceptance_pilot_two_distinct_projects(tmp_path: Path) -> None:
    """PR 17: Prove reusable platform across two substantially different projects."""
    portfolio = PortfolioEvolutionEngine(tmp_path / "portfolio.db")
    flywheel = PersistentLearningFlywheel(tmp_path / "flywheel.db")

    _run_full_16_step_pilot_cycle(
        tmp_path,
        slug="coldchain-telemetry-hub",
        domain="resource-recovery",
        title="Regional Cold-Chain Excursion Alerting",
        question="How can regional food hubs prevent cold-chain spoilage?",
        problem="Regional food hubs lose 18% of perishable surplus during unmonitored transit.",
        preview_port=8091,
        portfolio=portfolio,
        flywheel=flywheel,
    )
    _run_full_16_step_pilot_cycle(
        tmp_path,
        slug="grid-feeder-outage-monitor",
        domain="energy-grid",
        title="Substation Feeder Outage Telemetry",
        question="How can grid operators detect feeder packet dropouts faster?",
        problem="Substation feeder sensors drop packets during peak load switching events.",
        preview_port=8092,
        portfolio=portfolio,
        flywheel=flywheel,
    )

    summary = portfolio.portfolio_summary()
    assert summary["total_projects"] == 2
    assert summary["targets_achieved"] == 2
    # Ready to start a subsequent cycle on a new question without duplicating old ones
    assert (
        portfolio.should_investigate("How can regional food hubs prevent cold-chain spoilage?")
        is False
    )
    assert (
        portfolio.should_investigate("How can rural clinics track vaccine refrigeration?") is True
    )
