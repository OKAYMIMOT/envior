"""Unified research workspace for Discovery Network orchestration (PR 10.6).

Provides a unified API-first research workspace aggregating investigations,
problems, evidence, hypotheses, experiment status, reviews (conflict
resolutions and human approvals), artifacts, and system activity.

Reuses existing network_orchestration modules (WorkflowEngine, TaskRouter,
ConflictResolver, ApprovalQueue, CapabilityRegistry) without duplicating
business logic. Exposes a thin FastAPI router and API-only dashboard client
so users can trace any finding back to its source evidence and experiment.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol
from uuid import uuid4

from fastapi import APIRouter, HTTPException

from packages.network_orchestration.approval_queue import ApprovalQueue
from packages.network_orchestration.capability_registry import CapabilityRegistry
from packages.network_orchestration.conflict_resolution import (
    ConflictResolver,
    EvidenceItem,
)
from packages.network_orchestration.task_router import TaskRouter
from packages.network_orchestration.workflow_engine import WorkflowEngine


class InvestigationStatus(StrEnum):
    """Lifecycle status of a research investigation."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    UNDER_REVIEW = "under_review"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class ProblemStatus(StrEnum):
    """Status of a tracked research problem."""

    OPEN = "open"
    INVESTIGATING = "investigating"
    RESOLVED = "resolved"


class HypothesisStatus(StrEnum):
    """Status of a scientific or engineering hypothesis."""

    PROPOSED = "proposed"
    TESTING = "testing"
    SUPPORTED = "supported"
    REFUTED = "refuted"
    INCONCLUSIVE = "inconclusive"


class ExperimentStatus(StrEnum):
    """Execution status of an experiment."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkspaceNotFoundError(KeyError):
    """Raised when a workspace entity cannot be found."""


@dataclass
class InvestigationRecord:
    """Top-level research investigation tracked in the unified workspace."""

    investigation_id: str
    title: str
    problem_statement: str
    status: InvestigationStatus = InvestigationStatus.OPEN
    workflow_id: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProblemRecord:
    """A concrete problem statement linked to an investigation."""

    problem_id: str
    investigation_id: str
    description: str
    severity: str = "medium"
    status: ProblemStatus = ProblemStatus.OPEN
    source_ref: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class HypothesisRecord:
    """A testable hypothesis within an investigation."""

    hypothesis_id: str
    investigation_id: str
    statement: str
    status: HypothesisStatus = HypothesisStatus.PROPOSED
    supporting_evidence_ids: list[str] = field(default_factory=list)
    experiment_ids: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class ExperimentRecord:
    """An experiment linked to a hypothesis and optionally a routed task."""

    experiment_id: str
    investigation_id: str
    hypothesis_id: str
    title: str
    status: ExperimentStatus = ExperimentStatus.QUEUED
    task_id: str | None = None
    artifact_ids: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class ArtifactRecord:
    """A reproducible artifact produced by an experiment or investigation."""

    artifact_id: str
    investigation_id: str
    name: str
    artifact_type: str
    uri: str
    experiment_id: str | None = None
    checksum: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class FindingRecord:
    """A research finding with explicit provenance links to sources and experiments."""

    finding_id: str
    investigation_id: str
    summary: str
    confidence: float
    source_evidence_ids: list[str] = field(default_factory=list)
    experiment_ids: list[str] = field(default_factory=list)
    artifact_ids: list[str] = field(default_factory=list)
    conflict_ids: list[str] = field(default_factory=list)
    approval_ids: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class SystemActivityEntry:
    """An observable system activity event associated with an investigation."""

    activity_id: str
    investigation_id: str
    system_id: str
    action: str
    status: str
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class FindingTrace:
    """End-to-end provenance trace from a finding back to sources and experiments."""

    finding: FindingRecord
    investigation: InvestigationRecord
    sources: list[EvidenceItem]
    experiments: list[ExperimentRecord]
    experiment_tasks: list[dict[str, Any]]
    artifacts: list[ArtifactRecord]
    reviews: dict[str, list[dict[str, Any]]]

    def to_dict(self) -> dict[str, Any]:
        """Serialize the trace to a JSON-compatible dictionary."""
        return {
            "finding": asdict(self.finding),
            "investigation": asdict(self.investigation),
            "sources": [asdict(item) for item in self.sources],
            "experiments": [asdict(exp) for exp in self.experiments],
            "experiment_tasks": self.experiment_tasks,
            "artifacts": [asdict(art) for art in self.artifacts],
            "reviews": self.reviews,
        }


@dataclass
class WorkspaceOverview:
    """Unified read model for an investigation in the research workspace."""

    investigation: InvestigationRecord
    problems: list[ProblemRecord]
    evidence: list[EvidenceItem]
    hypotheses: list[HypothesisRecord]
    experiments: list[ExperimentRecord]
    findings: list[FindingRecord]
    reviews: dict[str, list[dict[str, Any]]]
    artifacts: list[ArtifactRecord]
    system_activity: list[SystemActivityEntry]
    workflow: dict[str, Any] | None = None
    registered_systems: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the workspace overview to a JSON-compatible dictionary."""
        return {
            "investigation": asdict(self.investigation),
            "problems": [asdict(p) for p in self.problems],
            "evidence": [asdict(e) for e in self.evidence],
            "hypotheses": [asdict(h) for h in self.hypotheses],
            "experiments": [asdict(exp) for exp in self.experiments],
            "findings": [asdict(f) for f in self.findings],
            "reviews": self.reviews,
            "artifacts": [asdict(a) for a in self.artifacts],
            "system_activity": [asdict(act) for act in self.system_activity],
            "workflow": self.workflow,
            "registered_systems": self.registered_systems,
        }


class ResearchWorkspaceService:
    """Authoritative backend service for the Unified Research Workspace.

    Aggregates investigation data with live state from existing ENVIOR
    network_orchestration services without duplicating their business logic.
    """

    def __init__(
        self,
        *,
        workflow_engine: WorkflowEngine | None = None,
        task_router: TaskRouter | None = None,
        conflict_resolver: ConflictResolver | None = None,
        approval_queue: ApprovalQueue | None = None,
        capability_registry: CapabilityRegistry | None = None,
    ) -> None:
        self._workflow_engine = workflow_engine
        self._task_router = task_router
        self._conflict_resolver = conflict_resolver
        self._approval_queue = approval_queue
        self._capability_registry = capability_registry

        self._investigations: dict[str, InvestigationRecord] = {}
        self._problems: dict[str, ProblemRecord] = {}
        self._evidence: dict[str, EvidenceItem] = {}
        self._evidence_by_investigation: dict[str, list[str]] = {}
        self._hypotheses: dict[str, HypothesisRecord] = {}
        self._experiments: dict[str, ExperimentRecord] = {}
        self._artifacts: dict[str, ArtifactRecord] = {}
        self._findings: dict[str, FindingRecord] = {}
        self._activities: list[SystemActivityEntry] = []

    def create_investigation(
        self,
        title: str,
        problem_statement: str,
        *,
        investigation_id: str | None = None,
        workflow_id: str | None = None,
        status: InvestigationStatus = InvestigationStatus.OPEN,
        metadata: dict[str, Any] | None = None,
    ) -> InvestigationRecord:
        """Create and register a new research investigation."""
        inv_id = investigation_id or f"inv-{uuid4().hex[:10]}"
        record = InvestigationRecord(
            investigation_id=inv_id,
            title=title,
            problem_statement=problem_statement,
            status=status,
            workflow_id=workflow_id,
            metadata=dict(metadata or {}),
        )
        self._investigations[inv_id] = record
        self._evidence_by_investigation.setdefault(inv_id, [])
        return record

    def _require_investigation(self, investigation_id: str) -> InvestigationRecord:
        if investigation_id not in self._investigations:
            raise WorkspaceNotFoundError(f"Investigation not found: {investigation_id}")
        return self._investigations[investigation_id]

    def add_problem(
        self,
        investigation_id: str,
        description: str,
        *,
        severity: str = "medium",
        status: ProblemStatus = ProblemStatus.OPEN,
        source_ref: str = "",
        problem_id: str | None = None,
    ) -> ProblemRecord:
        """Add a problem statement to an investigation."""
        self._require_investigation(investigation_id)
        prob_id = problem_id or f"prob-{uuid4().hex[:10]}"
        record = ProblemRecord(
            problem_id=prob_id,
            investigation_id=investigation_id,
            description=description,
            severity=severity,
            status=status,
            source_ref=source_ref,
        )
        self._problems[prob_id] = record
        return record

    def add_evidence(
        self,
        investigation_id: str,
        evidence: EvidenceItem,
    ) -> EvidenceItem:
        """Attach an EvidenceItem (reused from conflict_resolution) to an investigation."""
        self._require_investigation(investigation_id)
        self._evidence[evidence.evidence_id] = evidence
        ids = self._evidence_by_investigation.setdefault(investigation_id, [])
        if evidence.evidence_id not in ids:
            ids.append(evidence.evidence_id)
        return evidence

    def add_hypothesis(
        self,
        investigation_id: str,
        statement: str,
        *,
        status: HypothesisStatus = HypothesisStatus.PROPOSED,
        supporting_evidence_ids: list[str] | None = None,
        hypothesis_id: str | None = None,
    ) -> HypothesisRecord:
        """Register a hypothesis within an investigation."""
        self._require_investigation(investigation_id)
        hyp_id = hypothesis_id or f"hyp-{uuid4().hex[:10]}"
        record = HypothesisRecord(
            hypothesis_id=hyp_id,
            investigation_id=investigation_id,
            statement=statement,
            status=status,
            supporting_evidence_ids=list(supporting_evidence_ids or []),
        )
        self._hypotheses[hyp_id] = record
        return record

    def add_experiment(
        self,
        investigation_id: str,
        hypothesis_id: str,
        title: str,
        *,
        status: ExperimentStatus = ExperimentStatus.QUEUED,
        task_id: str | None = None,
        metrics: dict[str, Any] | None = None,
        experiment_id: str | None = None,
    ) -> ExperimentRecord:
        """Register an experiment linked to a hypothesis and optional routed task."""
        self._require_investigation(investigation_id)
        if hypothesis_id not in self._hypotheses:
            raise WorkspaceNotFoundError(f"Hypothesis not found: {hypothesis_id}")
        exp_id = experiment_id or f"exp-{uuid4().hex[:10]}"
        record = ExperimentRecord(
            experiment_id=exp_id,
            investigation_id=investigation_id,
            hypothesis_id=hypothesis_id,
            title=title,
            status=status,
            task_id=task_id,
            metrics=dict(metrics or {}),
        )
        self._experiments[exp_id] = record
        self._hypotheses[hypothesis_id].experiment_ids.append(exp_id)
        return record

    def add_artifact(
        self,
        investigation_id: str,
        name: str,
        artifact_type: str,
        uri: str,
        *,
        experiment_id: str | None = None,
        checksum: str = "",
        artifact_id: str | None = None,
    ) -> ArtifactRecord:
        """Register a reproducible artifact."""
        self._require_investigation(investigation_id)
        if experiment_id is not None and experiment_id not in self._experiments:
            raise WorkspaceNotFoundError(f"Experiment not found: {experiment_id}")
        art_id = artifact_id or f"art-{uuid4().hex[:10]}"
        record = ArtifactRecord(
            artifact_id=art_id,
            investigation_id=investigation_id,
            name=name,
            artifact_type=artifact_type,
            uri=uri,
            experiment_id=experiment_id,
            checksum=checksum,
        )
        self._artifacts[art_id] = record
        if experiment_id is not None:
            self._experiments[experiment_id].artifact_ids.append(art_id)
        return record

    def add_finding(
        self,
        investigation_id: str,
        summary: str,
        confidence: float,
        *,
        source_evidence_ids: list[str] | None = None,
        experiment_ids: list[str] | None = None,
        artifact_ids: list[str] | None = None,
        conflict_ids: list[str] | None = None,
        approval_ids: list[str] | None = None,
        finding_id: str | None = None,
    ) -> FindingRecord:
        """Record a research finding with explicit source and experiment links."""
        self._require_investigation(investigation_id)
        for ev_id in source_evidence_ids or []:
            if ev_id not in self._evidence:
                raise WorkspaceNotFoundError(f"Evidence not found: {ev_id}")
        for exp_id in experiment_ids or []:
            if exp_id not in self._experiments:
                raise WorkspaceNotFoundError(f"Experiment not found: {exp_id}")
        for art_id in artifact_ids or []:
            if art_id not in self._artifacts:
                raise WorkspaceNotFoundError(f"Artifact not found: {art_id}")

        f_id = finding_id or f"find-{uuid4().hex[:10]}"
        record = FindingRecord(
            finding_id=f_id,
            investigation_id=investigation_id,
            summary=summary,
            confidence=confidence,
            source_evidence_ids=list(source_evidence_ids or []),
            experiment_ids=list(experiment_ids or []),
            artifact_ids=list(artifact_ids or []),
            conflict_ids=list(conflict_ids or []),
            approval_ids=list(approval_ids or []),
        )
        self._findings[f_id] = record
        return record

    def record_activity(
        self,
        investigation_id: str,
        system_id: str,
        action: str,
        status: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> SystemActivityEntry:
        """Record a system activity event for an investigation."""
        self._require_investigation(investigation_id)
        entry = SystemActivityEntry(
            activity_id=f"act-{uuid4().hex[:10]}",
            investigation_id=investigation_id,
            system_id=system_id,
            action=action,
            status=status,
            details=dict(details or {}),
        )
        self._activities.append(entry)
        return entry

    def list_investigations(self) -> list[dict[str, Any]]:
        """List all investigations with summary counts."""
        summaries: list[dict[str, Any]] = []
        for inv_id, inv in self._investigations.items():
            summaries.append(
                {
                    **asdict(inv),
                    "problem_count": sum(
                        1 for p in self._problems.values() if p.investigation_id == inv_id
                    ),
                    "hypothesis_count": sum(
                        1 for h in self._hypotheses.values() if h.investigation_id == inv_id
                    ),
                    "experiment_count": sum(
                        1 for e in self._experiments.values() if e.investigation_id == inv_id
                    ),
                    "finding_count": sum(
                        1 for f in self._findings.values() if f.investigation_id == inv_id
                    ),
                }
            )
        return summaries

    def _collect_reviews(
        self,
        *,
        investigation_id: str | None = None,
        conflict_ids: list[str] | None = None,
        approval_ids: list[str] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        conflicts: list[dict[str, Any]] = []
        if self._conflict_resolver is not None:
            all_conflicts = self._conflict_resolver.list_conflicts(
                investigation_id=investigation_id
            )
            for record in all_conflicts:
                if conflict_ids is None or record.conflict_id in conflict_ids:
                    conflicts.append(
                        {
                            "conflict_id": record.conflict_id,
                            "topic": record.topic,
                            "status": str(record.status),
                            "resolution_method": (
                                str(record.resolution_method)
                                if record.resolution_method
                                else None
                            ),
                            "resolution_summary": record.resolution_summary,
                        }
                    )

        approvals: list[dict[str, Any]] = []
        if self._approval_queue is not None:
            all_approvals = self._approval_queue.list_queue(
                investigation_id=investigation_id
            )
            for req in all_approvals:
                if approval_ids is None or req.request_id in approval_ids:
                    approvals.append(
                        {
                            "request_id": req.request_id,
                            "category": str(req.category),
                            "action_name": req.action_name,
                            "status": str(req.status),
                            "requester_id": req.requester_id,
                            "decided_by": req.decided_by,
                        }
                    )

        return {"conflicts": conflicts, "approvals": approvals}

    def get_workspace_overview(self, investigation_id: str) -> WorkspaceOverview:
        """Return the unified workspace view for an investigation."""
        inv = self._require_investigation(investigation_id)
        problems = [p for p in self._problems.values() if p.investigation_id == investigation_id]
        ev_ids = self._evidence_by_investigation.get(investigation_id, [])
        evidence = [self._evidence[eid] for eid in ev_ids if eid in self._evidence]
        hypotheses = [
            h for h in self._hypotheses.values() if h.investigation_id == investigation_id
        ]
        experiments = [
            e for e in self._experiments.values() if e.investigation_id == investigation_id
        ]
        findings = [f for f in self._findings.values() if f.investigation_id == investigation_id]
        artifacts = [a for a in self._artifacts.values() if a.investigation_id == investigation_id]
        activities = [a for a in self._activities if a.investigation_id == investigation_id]

        workflow_data: dict[str, Any] | None = None
        if self._workflow_engine is not None and inv.workflow_id is not None:
            wf_state = self._workflow_engine.store.get(inv.workflow_id)
            workflow_data = {
                "workflow_id": wf_state.workflow_id,
                "status": str(wf_state.status),
                "step_count": len(wf_state.steps),
            }

        registered_systems: list[dict[str, Any]] = []
        if self._capability_registry is not None:
            for sys_reg in self._capability_registry.list_systems():
                registered_systems.append(
                    {
                        "system_id": sys_reg.system_id,
                        "name": sys_reg.name,
                        "version": sys_reg.version,
                        "capabilities": [c.capability for c in sys_reg.capabilities],
                    }
                )

        return WorkspaceOverview(
            investigation=inv,
            problems=problems,
            evidence=evidence,
            hypotheses=hypotheses,
            experiments=experiments,
            findings=findings,
            reviews=self._collect_reviews(investigation_id=investigation_id),
            artifacts=artifacts,
            system_activity=activities,
            workflow=workflow_data,
            registered_systems=registered_systems,
        )

    def trace_finding(self, finding_id: str) -> FindingTrace:
        """Trace a finding back to its source evidence, experiments, artifacts, and reviews."""
        if finding_id not in self._findings:
            raise WorkspaceNotFoundError(f"Finding not found: {finding_id}")
        finding = self._findings[finding_id]
        inv = self._require_investigation(finding.investigation_id)

        sources = [
            self._evidence[eid]
            for eid in finding.source_evidence_ids
            if eid in self._evidence
        ]
        experiments = [
            self._experiments[exp_id]
            for exp_id in finding.experiment_ids
            if exp_id in self._experiments
        ]

        experiment_tasks: list[dict[str, Any]] = []
        if self._task_router is not None:
            for exp in experiments:
                if exp.task_id is not None:
                    task = self._task_router.get_task(exp.task_id)
                    experiment_tasks.append(
                        {
                            "experiment_id": exp.experiment_id,
                            "task_id": task.task_id,
                            "task_type": str(task.task_type),
                            "status": str(task.status),
                            "required_capability": task.required_capability,
                            "provenance": asdict(task.provenance),
                        }
                    )

        artifact_id_set: list[str] = list(finding.artifact_ids)
        for exp in experiments:
            for art_id in exp.artifact_ids:
                if art_id not in artifact_id_set:
                    artifact_id_set.append(art_id)
        artifacts = [
            self._artifacts[aid] for aid in artifact_id_set if aid in self._artifacts
        ]

        reviews = self._collect_reviews(
            conflict_ids=finding.conflict_ids,
            approval_ids=finding.approval_ids,
        )

        return FindingTrace(
            finding=finding,
            investigation=inv,
            sources=sources,
            experiments=experiments,
            experiment_tasks=experiment_tasks,
            artifacts=artifacts,
            reviews=reviews,
        )


def create_workspace_router(service: ResearchWorkspaceService) -> APIRouter:
    """Create a thin FastAPI router exposing the unified research workspace API."""
    router = APIRouter(prefix="/api/v1/workspace", tags=["research-workspace"])

    @router.get("/investigations")
    def list_investigations() -> dict[str, Any]:
        return {"investigations": service.list_investigations()}

    @router.get("/investigations/{investigation_id}")
    def get_investigation_overview(investigation_id: str) -> dict[str, Any]:
        try:
            return service.get_workspace_overview(investigation_id).to_dict()
        except WorkspaceNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/findings/{finding_id}/trace")
    def trace_finding(finding_id: str) -> dict[str, Any]:
        try:
            return service.trace_finding(finding_id).to_dict()
        except WorkspaceNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return router


class _HttpGetClient(Protocol):
    """Minimal HTTP GET client protocol (satisfied by httpx / FastAPI TestClient)."""

    def get(self, url: str) -> Any: ...


class WorkspaceDashboardClient:
    """Thin API-only dashboard client for the Unified Research Workspace.

    Consumes the FastAPI workspace endpoints exclusively; contains zero
    duplicated business logic.
    """

    def __init__(self, http_client: _HttpGetClient, base_path: str = "/api/v1/workspace") -> None:
        self._client = http_client
        self._base_path = base_path.rstrip("/")

    def list_investigations(self) -> list[dict[str, Any]]:
        """Fetch all investigations from the workspace API."""
        resp = self._client.get(f"{self._base_path}/investigations")
        resp.raise_for_status()
        return list(resp.json()["investigations"])

    def get_overview(self, investigation_id: str) -> dict[str, Any]:
        """Fetch the full workspace overview for an investigation via API."""
        resp = self._client.get(f"{self._base_path}/investigations/{investigation_id}")
        resp.raise_for_status()
        return dict(resp.json())

    def trace_finding(self, finding_id: str) -> dict[str, Any]:
        """Trace a finding back to its source evidence and experiment via API."""
        resp = self._client.get(f"{self._base_path}/findings/{finding_id}/trace")
        resp.raise_for_status()
        return dict(resp.json())
