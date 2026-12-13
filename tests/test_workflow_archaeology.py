"""Unit tests for Workflow Archaeology (PR 19.7)."""

import pytest

from packages.foundry_ui.workflow_archaeology import (
    BottleneckFinding,
    EvidenceStatus,
    WorkflowArchaeologyService,
    WorkflowGraph,
    WorkflowHandoff,
    WorkflowNode,
)


def _sample_workflow(workflow_id: str = "wf-1", domain: str = "incident-response") -> WorkflowGraph:
    return WorkflowGraph(
        workflow_id=workflow_id,
        name="Triage Pipeline",
        domain=domain,
        nodes=[
            WorkflowNode(
                node_id="n1",
                name="Intake",
                role_or_system="webhook",
                avg_duration_ms=120.0,
                evidence_status=EvidenceStatus.OBSERVED,
                evidence_refs=["trace-001"],
            ),
            WorkflowNode(
                node_id="n2",
                name="Manual Review",
                role_or_system="oncall",
                avg_duration_ms=2500.0,
                evidence_status=EvidenceStatus.OBSERVED,
                evidence_refs=["trace-002"],
            ),
        ],
        handoffs=[
            WorkflowHandoff(
                handoff_id="h1",
                source_node_id="n1",
                target_node_id="n2",
                artifact_type="ticket",
                failure_rate=0.15,
                latency_ms=400.0,
                evidence_status=EvidenceStatus.OBSERVED,
                evidence_refs=["trace-003"],
            )
        ],
    )


def test_register_and_list_workflows() -> None:
    svc = WorkflowArchaeologyService()
    wf1 = _sample_workflow("wf-1", "incident-response")
    wf2 = _sample_workflow("wf-2", "onboarding")
    svc.register_workflow(wf1)
    svc.register_workflow(wf2)

    assert svc.get_workflow("wf-1") is not None
    assert svc.get_workflow("missing") is None
    assert len(svc.list_workflows()) == 2
    assert [w.workflow_id for w in svc.list_workflows(domain="onboarding")] == ["wf-2"]


def test_add_and_detect_bottlenecks() -> None:
    svc = WorkflowArchaeologyService()
    svc.register_workflow(_sample_workflow("wf-1"))

    manual_bn = BottleneckFinding(
        bottleneck_id="bn-manual",
        target_id="n2",
        target_type="node",
        severity="critical",
        description="Escalation queue backs up during peak hours.",
        evidence_status=EvidenceStatus.OBSERVED,
        evidence_refs=["postmortem-12"],
    )
    svc.add_bottleneck("wf-1", manual_bn)
    assert len(svc.get_workflow("wf-1").bottlenecks) == 1

    detected = svc.detect_bottlenecks("wf-1", latency_threshold_ms=1000.0, failure_threshold=0.1)
    assert len(detected) == 2
    assert all(b.evidence_status == EvidenceStatus.INFERRED for b in detected)
    assert all("trace evidence" in b.uncertainty_note for b in detected)

    with pytest.raises(KeyError):
        svc.detect_bottlenecks("missing")


def test_compare_workflows() -> None:
    svc = WorkflowArchaeologyService()
    baseline = _sample_workflow("wf-base")
    candidate = WorkflowGraph(
        workflow_id="wf-cand",
        name="Automated Triage Pipeline",
        domain="incident-response",
        nodes=[
            WorkflowNode(node_id="n1", name="Intake", avg_duration_ms=100.0),
            WorkflowNode(node_id="n3", name="Auto Classifier", avg_duration_ms=80.0),
            WorkflowNode(node_id="n4", name="Resolution", avg_duration_ms=200.0),
        ],
        handoffs=[
            WorkflowHandoff(
                handoff_id="h1",
                source_node_id="n1",
                target_node_id="n3",
                latency_ms=100.0,
            ),
            WorkflowHandoff(
                handoff_id="h2",
                source_node_id="n3",
                target_node_id="n4",
                latency_ms=100.0,
            ),
        ],
    )
    svc.register_workflow(baseline)
    svc.register_workflow(candidate)

    cmp = svc.compare_workflows("wf-base", "wf-cand")
    assert cmp.node_count_delta == 1
    assert cmp.handoff_count_delta == 1
    assert cmp.avg_latency_delta_ms == pytest.approx(-300.0)
    assert cmp.shared_node_names == ["Intake"]
    assert "unverified" in cmp.uncertainty_note.lower()

    with pytest.raises(KeyError):
        svc.compare_workflows("wf-base", "missing")
