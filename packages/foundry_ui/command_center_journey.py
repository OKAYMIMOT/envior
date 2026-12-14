"""Unified ENVIOR & Discovery Command Center Journey View (PR 15).

Keeps the Discovery and ENVIOR logical workspaces distinct while connecting
them through one shared project/workflow journey model with zero fake telemetry.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from packages.network_orchestration.mds_workflow_engine import DurableWorkflowJob
from packages.network_orchestration.specialist_orchestrator import IntegratedResearchDossier
from workers.foundry.product_completion_report import ProductCompletionReport
from workers.foundry.project_aware_builder import ProjectBuildEvidence
from workers.testing.autonomous_repair_loop import RepairLoopReport
from workers.testing.independent_product_verifier import IndependentVerificationReport


class DiscoveryWorkspaceState(BaseModel):
    model_config = ConfigDict(frozen=True)

    investigation_id: str
    topic: str
    specialist_count: int
    evidence_count: int
    disagreement_count: int
    aggregate_confidence: float


class EnviorWorkspaceState(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_slug: str
    reused_capability_count: int
    executed_prs: list[str]
    repair_attempts: int
    repair_resolved: bool
    verification_approved: bool
    passed_gates: int
    preview_url: str | None = None


class UnifiedCommandCenterView(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_id: str
    live_stage: str
    job_status: str
    progress_pct: int = Field(ge=0, le=100)
    spent_usd: float
    budget_usd: float
    approval_required: bool
    discovery_workspace: DiscoveryWorkspaceState
    envior_workspace: EnviorWorkspaceState


def build_unified_command_center_view(
    *,
    job: DurableWorkflowJob,
    dossier: IntegratedResearchDossier,
    build: ProjectBuildEvidence,
    repair: RepairLoopReport,
    verification: IndependentVerificationReport,
    completion: ProductCompletionReport | None = None,
) -> UnifiedCommandCenterView:
    """Assemble truthful, evidence-backed Command Center state from real subsystem outputs."""
    progress_pct = min(100, int((len(job.completed_stages) / 7) * 100))
    return UnifiedCommandCenterView(
        project_id=job.project_id,
        live_stage=job.stage.value,
        job_status=job.status.value,
        progress_pct=progress_pct,
        spent_usd=job.spent_usd,
        budget_usd=job.budget_usd,
        approval_required=not job.approved,
        discovery_workspace=DiscoveryWorkspaceState(
            investigation_id=dossier.investigation_id,
            topic=dossier.topic,
            specialist_count=len(dossier.contributions),
            evidence_count=len(dossier.all_evidence_refs),
            disagreement_count=len(dossier.disagreements),
            aggregate_confidence=dossier.aggregate_confidence,
        ),
        envior_workspace=EnviorWorkspaceState(
            project_slug=build.project_slug,
            reused_capability_count=len(build.reused_capabilities),
            executed_prs=list(build.executed_prs),
            repair_attempts=len(repair.attempts),
            repair_resolved=repair.resolved,
            verification_approved=verification.approved,
            passed_gates=len(verification.passed_gates),
            preview_url=completion.preview.preview_url if completion else None,
        ),
    )
