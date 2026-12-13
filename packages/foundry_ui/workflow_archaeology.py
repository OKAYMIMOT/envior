"""Workflow Archaeology backend models and service (PR 19.7)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class EvidenceStatus(str, Enum):
    OBSERVED = "observed"
    INFERRED = "inferred"
    UNVERIFIED = "unverified"


class WorkflowNode(BaseModel):
    node_id: str
    name: str
    role_or_system: str = ""
    avg_duration_ms: float = Field(default=0.0, ge=0.0)
    evidence_status: EvidenceStatus = EvidenceStatus.UNVERIFIED
    evidence_refs: list[str] = Field(default_factory=list)


class WorkflowHandoff(BaseModel):
    handoff_id: str
    source_node_id: str
    target_node_id: str
    artifact_type: str = ""
    failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    evidence_status: EvidenceStatus = EvidenceStatus.UNVERIFIED
    evidence_refs: list[str] = Field(default_factory=list)


class BottleneckFinding(BaseModel):
    bottleneck_id: str
    target_id: str
    target_type: Literal["node", "handoff"]
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    description: str
    uncertainty_note: str = "Requires direct trace or telemetry verification."
    evidence_status: EvidenceStatus = EvidenceStatus.UNVERIFIED
    evidence_refs: list[str] = Field(default_factory=list)


class WorkflowGraph(BaseModel):
    workflow_id: str
    name: str
    domain: str = ""
    nodes: list[WorkflowNode] = Field(default_factory=list)
    handoffs: list[WorkflowHandoff] = Field(default_factory=list)
    bottlenecks: list[BottleneckFinding] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class WorkflowComparison(BaseModel):
    baseline_workflow_id: str
    candidate_workflow_id: str
    node_count_delta: int
    handoff_count_delta: int
    avg_latency_delta_ms: float
    bottleneck_count_delta: int
    shared_node_names: list[str] = Field(default_factory=list)
    uncertainty_note: str = (
        "Comparison reflects structural and recorded metrics only; "
        "unverified nodes/handoffs may not represent production behavior."
    )


class WorkflowArchaeologyService:
    """In-memory service for workflow graphs, handoffs, bottlenecks, and comparisons."""

    def __init__(self) -> None:
        self._workflows: dict[str, WorkflowGraph] = {}

    def register_workflow(self, workflow: WorkflowGraph) -> WorkflowGraph:
        self._workflows[workflow.workflow_id] = workflow
        return workflow

    def get_workflow(self, workflow_id: str) -> Optional[WorkflowGraph]:
        return self._workflows.get(workflow_id)

    def list_workflows(self, domain: Optional[str] = None) -> list[WorkflowGraph]:
        workflows = list(self._workflows.values())
        if domain is not None:
            workflows = [w for w in workflows if w.domain == domain]
        return workflows

    def add_bottleneck(
        self, workflow_id: str, bottleneck: BottleneckFinding
    ) -> BottleneckFinding:
        workflow = self._workflows.get(workflow_id)
        if workflow is None:
            raise KeyError(f"Workflow not found: {workflow_id}")
        workflow.bottlenecks.append(bottleneck)
        return bottleneck

    def detect_bottlenecks(
        self,
        workflow_id: str,
        latency_threshold_ms: float = 1000.0,
        failure_threshold: float = 0.1,
    ) -> list[BottleneckFinding]:
        workflow = self._workflows.get(workflow_id)
        if workflow is None:
            raise KeyError(f"Workflow not found: {workflow_id}")

        findings: list[BottleneckFinding] = []
        for node in workflow.nodes:
            if node.avg_duration_ms >= latency_threshold_ms:
                findings.append(
                    BottleneckFinding(
                        bottleneck_id=f"bn-node-{node.node_id}",
                        target_id=node.node_id,
                        target_type="node",
                        severity="high",
                        description=(
                            f"Node '{node.name}' avg duration {node.avg_duration_ms:.1f}ms "
                            f"exceeds threshold {latency_threshold_ms:.1f}ms."
                        ),
                        uncertainty_note="Inferred from threshold rule; confirm with trace evidence.",
                        evidence_status=EvidenceStatus.INFERRED,
                        evidence_refs=list(node.evidence_refs),
                    )
                )

        for handoff in workflow.handoffs:
            if (
                handoff.latency_ms >= latency_threshold_ms
                or handoff.failure_rate >= failure_threshold
            ):
                findings.append(
                    BottleneckFinding(
                        bottleneck_id=f"bn-handoff-{handoff.handoff_id}",
                        target_id=handoff.handoff_id,
                        target_type="handoff",
                        severity="high" if handoff.failure_rate >= failure_threshold else "medium",
                        description=(
                            f"Handoff '{handoff.handoff_id}' has latency {handoff.latency_ms:.1f}ms "
                            f"and failure rate {handoff.failure_rate:.2f}."
                        ),
                        uncertainty_note="Inferred from threshold rule; confirm with trace evidence.",
                        evidence_status=EvidenceStatus.INFERRED,
                        evidence_refs=list(handoff.evidence_refs),
                    )
                )

        return findings

    def compare_workflows(
        self, baseline_id: str, candidate_id: str
    ) -> WorkflowComparison:
        baseline = self._workflows.get(baseline_id)
        candidate = self._workflows.get(candidate_id)
        if baseline is None:
            raise KeyError(f"Baseline workflow not found: {baseline_id}")
        if candidate is None:
            raise KeyError(f"Candidate workflow not found: {candidate_id}")

        def _avg_handoff_latency(wf: WorkflowGraph) -> float:
            if not wf.handoffs:
                return 0.0
            return sum(h.latency_ms for h in wf.handoffs) / len(wf.handoffs)

        baseline_names = {n.name for n in baseline.nodes}
        candidate_names = {n.name for n in candidate.nodes}
        shared = sorted(baseline_names & candidate_names)

        return WorkflowComparison(
            baseline_workflow_id=baseline_id,
            candidate_workflow_id=candidate_id,
            node_count_delta=len(candidate.nodes) - len(baseline.nodes),
            handoff_count_delta=len(candidate.handoffs) - len(baseline.handoffs),
            avg_latency_delta_ms=_avg_handoff_latency(candidate)
            - _avg_handoff_latency(baseline),
            bottleneck_count_delta=len(candidate.bottlenecks)
            - len(baseline.bottlenecks),
            shared_node_names=shared,
        )
