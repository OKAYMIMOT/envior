"""FastAPI Control Plane API & Stitch UI routes for UI-22 — Evolution / Engineering Control Plane."""

from __future__ import annotations

from typing import Annotated, Any

from app.auth import require_permission
from app.engineering_benchmark_routes import get_engineering_benchmark_registry
from app.self_dev_workspace_routes import get_workspace_manager
from app.self_improvement_proposal_routes import get_proposal_engine_registry
from app.self_improvement_release_gate_routes import get_release_gate_registry
from app.self_improvement_signal_routes import get_signal_detector_registry
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from packages.common_models.evolution_control_plane import (
    L3_VERIFIED_CAPABILITIES,
    BenchmarkKind,
    EvolutionTab,
    ImprovementStage,
    MonitoredDomainId,
)
from packages.common_models.rbac import Permission, Role
from packages.foundry_ui.evolution_control_plane import (
    EvolutionAuthorizationError,
    EvolutionControlPlaneEngine,
    EvolutionGuardrailError,
    EvolutionNotFoundError,
    render_evolution_control_plane_html,
)

router = APIRouter(
    prefix="/api/v1/ux/evolution",
    tags=["ux-evolution"],
)

_ENGINE = EvolutionControlPlaneEngine(
    signal_registry=get_signal_detector_registry(),
    proposal_registry=get_proposal_engine_registry(),
    workspace_manager=get_workspace_manager(),
    release_gate_registry=get_release_gate_registry(),
    benchmark_registry=get_engineering_benchmark_registry(),
)

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def get_evolution_control_plane_engine() -> EvolutionControlPlaneEngine:
    """Return the active UI-22 EvolutionControlPlaneEngine."""
    return _ENGINE


def reset_evolution_control_plane_engine(
    engine: EvolutionControlPlaneEngine | None = None,
) -> EvolutionControlPlaneEngine:
    """Reset the in-process EvolutionControlPlaneEngine (used in tests)."""
    global _ENGINE
    _ENGINE = engine or EvolutionControlPlaneEngine(
        signal_registry=get_signal_detector_registry(),
        proposal_registry=get_proposal_engine_registry(),
        workspace_manager=get_workspace_manager(),
        release_gate_registry=get_release_gate_registry(),
        benchmark_registry=get_engineering_benchmark_registry(),
    )
    return _ENGINE


class DomainTelemetryRequest(BaseModel):
    score: float = Field(ge=0.0, le=100.0)
    sample_count: int = Field(ge=1)
    telemetry_source: str = Field(min_length=1, max_length=255)
    metrics: dict[str, Any] = Field(default_factory=dict)


class ProposalCreateRequest(BaseModel):
    proposal_id: str | None = Field(default=None, max_length=128)
    title: str = Field(min_length=1, max_length=255)
    problem_statement: str = Field(min_length=1, max_length=2000)
    evidence_refs: list[str] = Field(default_factory=list)
    affected_subsystem: str = Field(min_length=1, max_length=255)
    owners: list[str] = Field(default_factory=list)
    root_cause_hypothesis: str = Field(min_length=1, max_length=2000)
    proposed_change: str = Field(min_length=1, max_length=2000)
    expected_benefit: str = Field(min_length=1, max_length=1000)
    success_criteria: list[str] = Field(default_factory=list)
    risks_and_regressions: list[str] = Field(default_factory=list)
    scope_files_and_services: list[str] = Field(default_factory=list)
    required_tests: list[str] = Field(default_factory=list)
    evaluation_dataset: str = Field(min_length=1, max_length=255)
    rollback_plan: str = Field(min_length=1, max_length=2000)
    resource_cost_estimate: str | None = Field(default=None, max_length=255)
    created_by: str = Field(default="engineer", min_length=1, max_length=128)
    touches_production_config: bool = False
    touches_production_data: bool = False
    stage: ImprovementStage = ImprovementStage.PROPOSE


class ExperimentStartRequest(BaseModel):
    isolated_branch: str = Field(min_length=1, max_length=255)
    isolated_environment: bool = True
    linked_workspace_id: str | None = Field(default=None, max_length=128)
    actor: str = Field(default="engineer", min_length=1, max_length=128)


class EvaluationRunCreateRequest(BaseModel):
    run_id: str | None = Field(default=None, max_length=128)
    benchmark_kind: BenchmarkKind
    dataset_id: str = Field(min_length=1, max_length=255)
    dataset_version: str = Field(min_length=1, max_length=64)
    task_definition: str = Field(min_length=1, max_length=1000)
    baseline_label: str = Field(min_length=1, max_length=255)
    candidate_label: str = Field(min_length=1, max_length=255)
    evaluation_method: str = Field(min_length=1, max_length=255)
    baseline_pass_rate: float = Field(ge=0.0, le=1.0)
    candidate_pass_rate: float = Field(ge=0.0, le=1.0)
    failure_categories: dict[str, int] = Field(default_factory=dict)
    human_review_required: bool = False
    human_review_status: str = Field(default="not_required", max_length=64)
    human_reviewer: str | None = Field(default=None, max_length=128)
    cost_usd: float | None = Field(default=None, ge=0.0)
    latency_ms: float | None = Field(default=None, ge=0.0)
    statistical_limitations: str = Field(
        default="Small sample size; interpret delta cautiously.",
        max_length=1000,
    )
    decision: str = Field(default="pending", max_length=64)
    release_status: str = Field(default="not_released", max_length=64)
    proposal_id: str | None = Field(default=None, max_length=128)
    tests_passed: bool = True
    independent_verification_passed: bool = True
    rollback_tested: bool = False
    actor: str = Field(default="verifier", min_length=1, max_length=128)


class ProposalApprovalRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=128)
    approved: bool = True
    rationale: str = Field(default="", max_length=1000)


class ProposalReleaseRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=128)
    post_release_observation: str | None = Field(default=None, max_length=1000)


class ProposalRollbackRequest(BaseModel):
    actor: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class LearningClaimRequest(BaseModel):
    evaluation_run_id: str = Field(min_length=1, max_length=128)
    summary: str = Field(min_length=1, max_length=1000)
    verified_by: str = Field(default="verifier", min_length=1, max_length=128)


@router.get("/capabilities/l3")
def list_l3_capabilities(_role: ReadRole) -> dict[str, dict[str, str]]:
    """List the 8 L3-verified ENVIOR capabilities reused by UI-22."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/snapshot")
def get_evolution_snapshot(
    _role: ReadRole,
    tab: EvolutionTab = Query(default=EvolutionTab.DOMAINS),
) -> dict[str, Any]:
    """Return the complete Evolution Engineering Control Plane read model."""
    snapshot = get_evolution_control_plane_engine().build_snapshot(active_tab=tab)
    return snapshot.model_dump(mode="json")


@router.get("/domains")
def list_monitored_domains(_role: ReadRole) -> list[dict[str, Any]]:
    """List all 11 monitored domains (uninstrumented domains show 'Not instrumented')."""
    return [d.model_dump(mode="json") for d in get_evolution_control_plane_engine().list_domains()]


@router.post("/domains/{domain_id}/telemetry")
def record_domain_telemetry(
    domain_id: MonitoredDomainId,
    request: DomainTelemetryRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Record real telemetry for a monitored domain."""
    try:
        updated = get_evolution_control_plane_engine().record_domain_telemetry(
            domain_id,
            score=request.score,
            sample_count=request.sample_count,
            telemetry_source=request.telemetry_source,
            metrics=request.metrics,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return updated.model_dump(mode="json")


@router.get("/proposals")
def list_proposals(
    _role: ReadRole,
    stage: ImprovementStage | None = Query(default=None),
    subsystem: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List controlled evolution proposals."""
    return [
        p.model_dump(mode="json")
        for p in get_evolution_control_plane_engine().list_proposals(
            stage=stage,
            subsystem=subsystem,
        )
    ]


@router.post("/proposals", status_code=status.HTTP_201_CREATED)
def create_proposal(request: ProposalCreateRequest, role: WriteRole) -> dict[str, Any]:
    """Create a policy-checked, evidence-backed evolution proposal."""
    try:
        proposal = get_evolution_control_plane_engine().create_proposal(
            proposal_id=request.proposal_id,
            title=request.title,
            problem_statement=request.problem_statement,
            evidence_refs=request.evidence_refs,
            affected_subsystem=request.affected_subsystem,
            owners=request.owners,
            root_cause_hypothesis=request.root_cause_hypothesis,
            proposed_change=request.proposed_change,
            expected_benefit=request.expected_benefit,
            success_criteria=request.success_criteria,
            risks_and_regressions=request.risks_and_regressions,
            scope_files_and_services=request.scope_files_and_services,
            required_tests=request.required_tests,
            evaluation_dataset=request.evaluation_dataset,
            rollback_plan=request.rollback_plan,
            resource_cost_estimate=request.resource_cost_estimate,
            created_by=request.created_by,
            actor_role=role,
            touches_production_config=request.touches_production_config,
            touches_production_data=request.touches_production_data,
            stage=request.stage,
        )
    except EvolutionGuardrailError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: str, _role: ReadRole) -> dict[str, Any]:
    """Retrieve a single evolution proposal and its audit trail."""
    try:
        proposal = get_evolution_control_plane_engine().get_proposal(proposal_id)
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.post("/proposals/{proposal_id}/experiment")
def start_experiment(
    proposal_id: str,
    request: ExperimentStartRequest,
    role: WriteRole,
) -> dict[str, Any]:
    """Start an isolated branch/environment experiment for a proposal."""
    try:
        proposal = get_evolution_control_plane_engine().start_experiment(
            proposal_id,
            isolated_branch=request.isolated_branch,
            isolated_environment=request.isolated_environment,
            linked_workspace_id=request.linked_workspace_id,
            actor=request.actor,
            actor_role=role,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvolutionGuardrailError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.post("/proposals/{proposal_id}/approve")
def approve_proposal(
    proposal_id: str,
    request: ProposalApprovalRequest,
    role: ReadRole,
) -> dict[str, Any]:
    """Human approval gate (enforces server-side RBAC 'env:deploy' permission)."""
    try:
        proposal = get_evolution_control_plane_engine().approve_proposal(
            proposal_id,
            actor=request.actor,
            actor_role=role,
            approved=request.approved,
            rationale=request.rationale,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvolutionAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except EvolutionGuardrailError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.post("/proposals/{proposal_id}/release")
def release_proposal(
    proposal_id: str,
    request: ProposalReleaseRequest,
    role: ReadRole,
) -> dict[str, Any]:
    """Promote an approved evolution proposal (requires server-side RBAC + rollback plan)."""
    try:
        proposal = get_evolution_control_plane_engine().release_proposal(
            proposal_id,
            actor=request.actor,
            actor_role=role,
            post_release_observation=request.post_release_observation,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvolutionAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except EvolutionGuardrailError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.post("/proposals/{proposal_id}/rollback")
def rollback_proposal(
    proposal_id: str,
    request: ProposalRollbackRequest,
    role: ReadRole,
) -> dict[str, Any]:
    """Roll back a released or monitored evolution proposal."""
    try:
        proposal = get_evolution_control_plane_engine().rollback_proposal(
            proposal_id,
            actor=request.actor,
            actor_role=role,
            reason=request.reason,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvolutionAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except EvolutionGuardrailError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return proposal.model_dump(mode="json")


@router.post("/proposals/{proposal_id}/learning-claims", status_code=status.HTTP_201_CREATED)
def record_learning_claim(
    proposal_id: str,
    request: LearningClaimRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Record a learning claim only when measurable evaluation proves positive delta."""
    try:
        claim = get_evolution_control_plane_engine().record_learning_claim(
            proposal_id,
            evaluation_run_id=request.evaluation_run_id,
            summary=request.summary,
            verified_by=request.verified_by,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvolutionGuardrailError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return claim.model_dump(mode="json")


@router.get("/evaluations")
def get_evaluation_dashboard(_role: ReadRole) -> dict[str, Any]:
    """Return the Evaluation Dashboard with model vs engineering quality strictly separated."""
    return get_evolution_control_plane_engine().get_evaluation_dashboard().model_dump(mode="json")


@router.post("/evaluations", status_code=status.HTTP_201_CREATED)
def record_evaluation_run(request: EvaluationRunCreateRequest, role: WriteRole) -> dict[str, Any]:
    """Record an actual evaluation benchmark run (and link to proposal if supplied)."""
    try:
        run = get_evolution_control_plane_engine().record_evaluation_run(
            run_id=request.run_id,
            benchmark_kind=request.benchmark_kind,
            dataset_id=request.dataset_id,
            dataset_version=request.dataset_version,
            task_definition=request.task_definition,
            baseline_label=request.baseline_label,
            candidate_label=request.candidate_label,
            evaluation_method=request.evaluation_method,
            baseline_pass_rate=request.baseline_pass_rate,
            candidate_pass_rate=request.candidate_pass_rate,
            failure_categories=request.failure_categories,
            human_review_required=request.human_review_required,
            human_review_status=request.human_review_status,
            human_reviewer=request.human_reviewer,
            cost_usd=request.cost_usd,
            latency_ms=request.latency_ms,
            statistical_limitations=request.statistical_limitations,
            decision=request.decision,
            release_status=request.release_status,
            proposal_id=request.proposal_id,
            tests_passed=request.tests_passed,
            independent_verification_passed=request.independent_verification_passed,
            rollback_tested=request.rollback_tested,
            actor=request.actor,
            actor_role=role,
        )
    except EvolutionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return run.model_dump(mode="json")


@router.get("/ui", response_class=HTMLResponse)
def render_evolution_ui(
    tab: EvolutionTab = Query(default=EvolutionTab.DOMAINS),
    theme: str = Query(default="dark", pattern="^(dark|light)$"),
) -> HTMLResponse:
    """Render the Stitch-ready UI-22 Evolution / Engineering Control Plane page."""
    snapshot = get_evolution_control_plane_engine().build_snapshot(active_tab=tab)
    return HTMLResponse(content=render_evolution_control_plane_html(snapshot, theme=theme))
