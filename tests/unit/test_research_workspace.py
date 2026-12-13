"""Unit and API tests for PR 10.6 — Unified research workspace."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.network_orchestration import (
    ActionCategory,
    ApprovalQueue,
    CapabilityContract,
    CapabilityRegistry,
    CompetingFinding,
    ConflictResolver,
    CrossSystemTask,
    EvidenceItem,
    ExperimentStatus,
    HypothesisStatus,
    InvestigationStatus,
    ProblemStatus,
    ResearchWorkspaceService,
    SystemRegistration,
    TaskProvenance,
    TaskRouter,
    TaskType,
    WorkflowEngine,
    WorkflowStep,
    WorkspaceDashboardClient,
    WorkspaceNotFoundError,
    create_workspace_router,
)


def _build_integrated_workspace() -> tuple[
    ResearchWorkspaceService,
    dict[str, str],
]:
    """Build a workspace wired to live network_orchestration services."""
    registry = CapabilityRegistry()
    registry.register(
        SystemRegistration(
            system_id="sys-lit",
            name="Literature Miner",
            version="1.0.0",
            capabilities=[
                CapabilityContract(
                    capability="literature_synthesis",
                    input_schema={"query": "string"},
                    output_schema={"citations": "list"},
                    version="1.0.0",
                )
            ],
        )
    )

    workflow_engine = WorkflowEngine()
    wf = workflow_engine.create_workflow(
        workflow_id="wf-001",
        investigation_id="inv-001",
        steps=[
            WorkflowStep(
                step_id="step-1",
                name="Mine literature",
                requirements=["literature_synthesis"],
            )
        ],
    )

    task_router = TaskRouter(registry=registry)
    routed_task = CrossSystemTask(
        task_id="task-001",
        task_type=TaskType.SIMULATION,
        required_capability="literature_synthesis",
        payload={"query": "low-overpotential catalyst"},
        provenance=TaskProvenance(
            correlation_id="corr-001",
            investigation_id="inv-001",
            workflow_id="wf-001",
            step_id="step-1",
        ),
    )
    task_router.dispatch(
        routed_task,
        lambda _sys, _task: {"citations": ["doi:10.1000/catalyst.2026"]},
    )

    conflict_resolver = ConflictResolver()
    ev_primary = EvidenceItem(
        evidence_id="ev-doi-101",
        source="doi:10.1000/catalyst.2026",
        summary="Measured 140mV overpotential at 10mA/cm2.",
        confidence=0.94,
    )
    ev_secondary = EvidenceItem(
        evidence_id="ev-doi-102",
        source="doi:10.1000/catalyst.2025",
        summary="Baseline control measured 260mV overpotential.",
        confidence=0.88,
    )
    conflict = conflict_resolver.register_conflict(
        topic="Overpotential reduction magnitude",
        investigation_id="inv-001",
        findings=[
            CompetingFinding(
                finding_id="cf-1",
                system_id="sys-lit",
                claim="Overpotential drops by 120mV.",
                stance="supports",
                confidence=0.92,
                evidence=(ev_primary,),
            ),
            CompetingFinding(
                finding_id="cf-2",
                system_id="sys-sim",
                claim="Overpotential drops by 40mV.",
                stance="contradicts",
                confidence=0.70,
                evidence=(ev_secondary,),
            ),
        ],
    )

    approval_queue = ApprovalQueue()
    approval_req = approval_queue.submit_request(
        investigation_id="inv-001",
        category=ActionCategory.CONSEQUENTIAL_ACTION,
        action_name="publish_finding",
        action_payload={"finding_id": "find-001"},
        requester_id="agent-researcher",
        justification="Publish verified catalyst finding",
    )

    service = ResearchWorkspaceService(
        workflow_engine=workflow_engine,
        task_router=task_router,
        conflict_resolver=conflict_resolver,
        approval_queue=approval_queue,
        capability_registry=registry,
    )

    inv = service.create_investigation(
        investigation_id="inv-001",
        title="Electrocatalyst Overpotential Investigation",
        problem_statement="Reduce OER overpotential below 160mV using earth-abundant metals.",
        workflow_id=wf.workflow_id,
        status=InvestigationStatus.IN_PROGRESS,
    )
    service.add_problem(
        inv.investigation_id,
        description="High overpotential in Ni-Fe oxide baseline.",
        severity="high",
        status=ProblemStatus.INVESTIGATING,
        source_ref="doi:10.1000/catalyst.2025",
        problem_id="prob-001",
    )
    service.add_evidence(inv.investigation_id, ev_primary)
    service.add_evidence(inv.investigation_id, ev_secondary)

    hyp = service.add_hypothesis(
        inv.investigation_id,
        statement="Co-doping Ni-Fe oxide lowers overpotential below 160mV.",
        status=HypothesisStatus.SUPPORTED,
        supporting_evidence_ids=[ev_primary.evidence_id],
        hypothesis_id="hyp-001",
    )
    exp = service.add_experiment(
        inv.investigation_id,
        hypothesis_id=hyp.hypothesis_id,
        title="DFT + Electrochemical Benchmark Run",
        status=ExperimentStatus.SUCCEEDED,
        task_id=routed_task.task_id,
        metrics={"overpotential_mv": 140},
        experiment_id="exp-001",
    )
    art = service.add_artifact(
        inv.investigation_id,
        name="benchmark_results.parquet",
        artifact_type="dataset",
        uri="s3://envior-artifacts/inv-001/benchmark_results.parquet",
        experiment_id=exp.experiment_id,
        checksum="sha256:abc123",
        artifact_id="art-001",
    )
    finding = service.add_finding(
        inv.investigation_id,
        summary="Co-doped Ni-Fe oxide achieves 140mV overpotential at 10mA/cm2.",
        confidence=0.93,
        source_evidence_ids=[ev_primary.evidence_id],
        experiment_ids=[exp.experiment_id],
        artifact_ids=[art.artifact_id],
        conflict_ids=[conflict.conflict_id],
        approval_ids=[approval_req.request_id],
        finding_id="find-001",
    )
    service.record_activity(
        inv.investigation_id,
        system_id="sys-lit",
        action="experiment_completed",
        status="succeeded",
        details={"experiment_id": exp.experiment_id},
    )

    return service, {
        "investigation_id": inv.investigation_id,
        "finding_id": finding.finding_id,
        "evidence_id": ev_primary.evidence_id,
        "experiment_id": exp.experiment_id,
        "artifact_id": art.artifact_id,
        "task_id": routed_task.task_id,
        "conflict_id": conflict.conflict_id,
        "approval_id": approval_req.request_id,
        "workflow_id": wf.workflow_id,
    }


def test_workspace_overview_aggregates_all_required_dimensions() -> None:
    service, ids = _build_integrated_workspace()

    overview = service.get_workspace_overview(ids["investigation_id"])
    data = overview.to_dict()

    assert data["investigation"]["investigation_id"] == ids["investigation_id"]
    assert len(data["problems"]) == 1
    assert len(data["evidence"]) == 2
    assert len(data["hypotheses"]) == 1
    assert len(data["experiments"]) == 1
    assert data["experiments"][0]["status"] == "succeeded"
    assert len(data["findings"]) == 1
    assert len(data["artifacts"]) == 1
    assert len(data["system_activity"]) == 1
    assert len(data["reviews"]["conflicts"]) == 1
    assert len(data["reviews"]["approvals"]) == 1
    assert data["workflow"]["workflow_id"] == ids["workflow_id"]
    assert len(data["registered_systems"]) == 1


def test_finding_trace_links_back_to_source_and_experiment() -> None:
    service, ids = _build_integrated_workspace()

    trace = service.trace_finding(ids["finding_id"]).to_dict()

    assert trace["finding"]["finding_id"] == ids["finding_id"]
    assert trace["investigation"]["investigation_id"] == ids["investigation_id"]
    assert [s["evidence_id"] for s in trace["sources"]] == [ids["evidence_id"]]
    assert trace["sources"][0]["source"] == "doi:10.1000/catalyst.2026"
    assert [e["experiment_id"] for e in trace["experiments"]] == [ids["experiment_id"]]
    assert len(trace["experiment_tasks"]) == 1
    assert trace["experiment_tasks"][0]["task_id"] == ids["task_id"]
    assert [a["artifact_id"] for a in trace["artifacts"]] == [ids["artifact_id"]]
    assert trace["reviews"]["conflicts"][0]["conflict_id"] == ids["conflict_id"]
    assert trace["reviews"]["approvals"][0]["request_id"] == ids["approval_id"]


def test_dashboard_client_consumes_apis_only_and_traces_finding() -> None:
    service, ids = _build_integrated_workspace()
    app = FastAPI()
    app.include_router(create_workspace_router(service))
    http_client = TestClient(app)

    dashboard = WorkspaceDashboardClient(http_client)

    investigations = dashboard.list_investigations()
    assert len(investigations) == 1
    assert investigations[0]["investigation_id"] == ids["investigation_id"]
    assert investigations[0]["finding_count"] == 1

    overview = dashboard.get_overview(ids["investigation_id"])
    assert overview["investigation"]["title"] == "Electrocatalyst Overpotential Investigation"
    assert len(overview["experiments"]) == 1

    trace = dashboard.trace_finding(ids["finding_id"])
    assert trace["sources"][0]["evidence_id"] == ids["evidence_id"]
    assert trace["experiments"][0]["experiment_id"] == ids["experiment_id"]
    assert trace["artifacts"][0]["artifact_id"] == ids["artifact_id"]


def test_not_found_errors_and_404_responses() -> None:
    service = ResearchWorkspaceService()
    app = FastAPI()
    app.include_router(create_workspace_router(service))
    http_client = TestClient(app)

    with pytest.raises(WorkspaceNotFoundError):
        service.get_workspace_overview("inv-missing")

    with pytest.raises(WorkspaceNotFoundError):
        service.trace_finding("find-missing")

    assert http_client.get("/api/v1/workspace/investigations/inv-missing").status_code == 404
    assert http_client.get("/api/v1/workspace/findings/find-missing/trace").status_code == 404
