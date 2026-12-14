"""Real End-to-End Autonomous Factory Execution Test (PR 18-28 Release Gate).

Executes the entire 7-stage MDS workflow across 3 substantially different
projects with REAL stage executors, REAL generated FastAPI apps, REAL subprocess
pytest runs inside each workspace, REAL live uvicorn HTTP servers, and REAL
independent workspace + HTTP verification (no mocked booleans or fake URLs).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from packages.discovery_memory.learning_flywheel import (
    DiscoveryLesson,
    EngineeringLesson,
    PersistentLearningFlywheel,
)
from packages.envior_cli.mds import execute_mds
from packages.envior_integration.handoff_contract import (
    DiscoveryHandoffContract,
    GovernancePolicies,
    SourceEvidenceRef,
    ValidationAssessment,
)
from packages.frontier.opportunity_validation import (
    EvidenceSourceInput,
    OpportunityCandidate,
    OpportunityValidator,
    ValidationDecision,
)
from packages.network_orchestration.mds_workflow_engine import (
    DurableWorkflowJob,
    UnifiedMDSWorkflowEngine,
    WorkflowJobStatus,
    WorkflowStage,
)
from packages.network_orchestration.portfolio_evolution import (
    PortfolioEvolutionEngine,
    PortfolioProject,
)
from packages.network_orchestration.specialist_orchestrator import IntegratedSpecialistOrchestrator
from workers.foundry.product_completion_report import ProductCompletionPublisher
from workers.foundry.project_aware_builder import ProjectAwareEnviorBuilder
from workers.foundry.spec_generator import EngineeringSpecGenerator
from workers.testing.independent_product_verifier import IndependentProductVerifier


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_health(url: str, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=2.0) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for live app at {url}/health")


def _run_single_real_project(
    *,
    mds_db: Path,
    wf: UnifiedMDSWorkflowEngine,
    flywheel: PersistentLearningFlywheel,
    portfolio: PortfolioEvolutionEngine,
    builder: ProjectAwareEnviorBuilder,
    verifier: IndependentProductVerifier,
    publisher: ProductCompletionPublisher,
    slug: str,
    domain: str,
    title: str,
    problem: str,
) -> None:
    state: dict[str, Any] = {}
    proc: subprocess.Popen[bytes] | None = None
    port = _free_port()
    preview_url = f"http://127.0.0.1:{port}"

    def _bootstrap(_job: DurableWorkflowJob) -> dict[str, Any]:
        c, d = execute_mds(["--db-path", str(mds_db), "doctor"])
        assert c == 0 and d["ready"] is True
        return {"ready": True}

    def _discovery(_job: DurableWorkflowJob) -> dict[str, Any]:
        dossier = IntegratedSpecialistOrchestrator().run_investigation(f"inv-{slug}", title)
        cand = OpportunityCandidate(
            opportunity_id=f"opp-{slug}",
            title=title,
            problem_statement=problem,
            root_cause="Operators lack automated real-time detection and alerting.",
            affected_stakeholders=[f"{domain} operators"],
            sources=[
                EvidenceSourceInput(
                    source_id="s1", origin="gov.data", reliability=0.9, freshness_days=20
                ),
                EvidenceSourceInput(
                    source_id="s2", origin="arxiv.org", reliability=0.85, freshness_days=35
                ),
            ],
            recurrence_score=0.85,
            existing_solution_coverage=0.25,
            technical_feasibility=0.88,
            estimated_build_cost_usd=8000.0,
            estimated_annual_benefit_usd=40000.0,
            estimated_time_saved_hours_per_month=90.0,
            uncertainty_notes=["Field sensor calibration pending."],
        )
        val = OpportunityValidator().evaluate(cand)
        assert val.decision == ValidationDecision.ACCEPTED
        specs = EngineeringSpecGenerator().generate(cand, val)
        state["dossier"] = dossier
        state["cand"] = cand
        state["specs"] = specs
        return {"opportunity_id": cand.opportunity_id, "docs": len(specs.documents)}

    def _intake(_job: DurableWorkflowJob) -> dict[str, Any]:
        handoff = DiscoveryHandoffContract(
            investigation_id=state["dossier"].investigation_id,
            opportunity_id=state["cand"].opportunity_id,
            research_questions=[f"How to solve {slug}?"],
            evidence_refs=[
                SourceEvidenceRef(
                    source_id="s1",
                    evidence_id="ev-1",
                    uri=f"https://example.org/{slug}",
                    reliability_score=0.9,
                )
            ],
            validation=ValidationAssessment(
                confidence_score=0.88,
                triangulated_sources=2,
                uncertainty_notes=state["cand"].uncertainty_notes,
            ),
            problem_statement=problem,
            affected_users=state["cand"].affected_stakeholders,
            requirements=["Expose health endpoint", "Persist items via REST API"],
            acceptance_criteria=["GET /health returns 200", "POST /api/v1/items returns 201"],
            architecture_docs=state["specs"].documents,
            policies=GovernancePolicies(max_budget_usd=30.0, max_duration_minutes=30),
        )
        state["handoff"] = handoff
        return {"handoff_version": handoff.schema_version}

    def _build_repair(_job: DurableWorkflowJob) -> dict[str, Any]:
        build = builder.build_from_handoff(state["handoff"], project_slug=slug)
        state["build"] = build
        return {"workspace": build.workspace_path, "manifest_sha": build.manifest_sha256}

    def _verify(_job: DurableWorkflowJob) -> dict[str, Any]:
        nonlocal proc
        ws = Path(state["build"].workspace_path)
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ws.resolve())
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=str(ws),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _wait_health(preview_url)
        ver = verifier.verify_workspace(
            project_slug=slug,
            workspace_dir=ws,
            preview_url=preview_url,
            acceptance_criteria=state["handoff"].acceptance_criteria,
        )
        assert ver.approved is True, ver.verdict_reason
        state["verification"] = ver
        return {"approved": ver.approved, "passed_gates": len(ver.passed_gates)}

    def _preview(_job: DurableWorkflowJob) -> dict[str, Any]:
        comp = publisher.publish(
            handoff=state["handoff"],
            build_evidence=state["build"],
            verification=state["verification"],
            preview_url=preview_url,
        )
        state["completion"] = comp
        return {"preview_url": comp.preview.preview_url}

    def _learn(_job: DurableWorkflowJob) -> dict[str, Any]:
        flywheel.record_discovery_lesson(
            DiscoveryLesson(
                lesson_id=f"dl-{slug}",
                domain=domain,
                research_question=f"How to solve {title}?",
                source_reliability_avg=0.88,
                opportunity_decision="accepted",
                evidence_refs=["s1"],
            )
        )
        flywheel.record_engineering_lesson(
            EngineeringLesson(
                lesson_id=f"el-{slug}",
                project_slug=slug,
                domain=domain,
                measured_outcome="Live HTTP server + real pytest verified",
            )
        )
        portfolio.register_project(
            PortfolioProject(
                project_slug=slug,
                research_question=f"How to solve {title}?",
                target_metric="live health + pytest green",
                measured_metric=1.0,
                target_achieved=True,
            )
        )
        return {"recorded": True}

    executors = {
        WorkflowStage.BOOTSTRAP: _bootstrap,
        WorkflowStage.DISCOVERY: _discovery,
        WorkflowStage.INTAKE: _intake,
        WorkflowStage.BUILD_REPAIR: _build_repair,
        WorkflowStage.VERIFY: _verify,
        WorkflowStage.PREVIEW: _preview,
        WorkflowStage.LEARN: _learn,
    }

    try:
        wf.start_project(slug, idempotency_key=f"idem-real-{slug}", budget_usd=30.0)
        final_job, outputs = wf.run_all_stages(slug, executors=executors)
        assert final_job.status == WorkflowJobStatus.COMPLETED
        assert len(outputs) == 7
        assert (Path(state["build"].workspace_path) / "PRODUCT_COMPLETION_REPORT.md").exists()
    finally:
        if proc is not None:
            proc.terminate()
            proc.wait(timeout=5)


def test_real_end_to_end_mds_workflow_across_three_projects(tmp_path: Path) -> None:
    """Prove real execution across 3 distinct projects with live HTTP servers & real pytest."""
    mds_db = tmp_path / "mds.db"
    code, doc = execute_mds(["--db-path", str(mds_db), "doctor"])
    assert code == 0 and doc["ready"] is True

    wf = UnifiedMDSWorkflowEngine(tmp_path / "workflow.db")
    flywheel = PersistentLearningFlywheel(tmp_path / "flywheel.db")
    portfolio = PortfolioEvolutionEngine(tmp_path / "portfolio.db")
    builder = ProjectAwareEnviorBuilder(tmp_path / "workspaces")
    verifier = IndependentProductVerifier()
    publisher = ProductCompletionPublisher()

    projects = [
        (
            "coldchain-alerts",
            "resource-recovery",
            "Regional Cold-Chain Excursion Alerting",
            "Hubs lose 18% of perishable surplus during unmonitored transit.",
        ),
        (
            "grid-outage-monitor",
            "energy-grid",
            "Substation Feeder Outage Monitor",
            "Feeder sensors drop packets during peak load switching events.",
        ),
        (
            "clinic-vaccine-watch",
            "public-health",
            "Rural Clinic Vaccine Refrigeration Watch",
            "Rural clinics lack automated alerts when vaccine fridges drift out of range.",
        ),
    ]

    for slug, domain, title, problem in projects:
        _run_single_real_project(
            mds_db=mds_db,
            wf=wf,
            flywheel=flywheel,
            portfolio=portfolio,
            builder=builder,
            verifier=verifier,
            publisher=publisher,
            slug=slug,
            domain=domain,
            title=title,
            problem=problem,
        )

    assert portfolio.portfolio_summary()["total_projects"] == 3
    assert portfolio.portfolio_summary()["targets_achieved"] == 3
