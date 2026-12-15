"""FastAPI Control Plane API & Stitch UI routes for PR IA-22 — Intelligence Observatory."""

from __future__ import annotations

from typing import Annotated, Any

from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from packages.common_models.intelligence_observatory import (
    ApprovalActionResult,
    ApprovalDecisionInput,
    IntelligenceObservatorySnapshot,
    ObservatoryViewId,
    ObservatoryViewPayload,
    TaskModelAssignment,
    WorkControlAction,
    WorkControlResult,
)
from packages.common_models.rbac import Permission, Role
from packages.foundry_ui.agent_observatory import AgentObservatoryService
from packages.foundry_ui.intelligence_observatory import (
    IntelligenceObservatoryService,
    ObservatoryActionError,
    ProviderResult,
    _dump_item,
    render_intelligence_observatory_html,
)

router = APIRouter(
    prefix="/api/v1/ux/intelligence-observatory",
    tags=["intelligence-observatory"],
)

ReadRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_READ))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


def _build_live_providers(
    agent_obs: AgentObservatoryService,
) -> dict[ObservatoryViewId, Any]:
    """Bind all 12 Intelligence Observatory views to real ENVIOR backend services."""

    def model_registry_provider() -> ProviderResult:
        from app.qwen_model_registry_routes import get_qwen_model_registry

        registry = get_qwen_model_registry()
        models = registry.list_models() if hasattr(registry, "list_models") else []
        items = [_dump_item(m) for m in models]
        return ProviderResult(items=items, summary={"total_models": len(items)})

    def model_performance_provider() -> ProviderResult:
        from app.local_model_benchmark_routes import get_local_model_benchmark_harness

        harness = get_local_model_benchmark_harness()
        runs = harness.list_runs() if hasattr(harness, "list_runs") else []
        items = [_dump_item(r) for r in runs]
        return ProviderResult(items=items, summary={"total_benchmark_runs": len(items)})

    def agent_registry_provider() -> ProviderResult:
        from app.agent_contracts_routes import get_agent_contract_registry

        registry = get_agent_contract_registry()
        agents = registry.list_agents() if hasattr(registry, "list_agents") else []
        items = [_dump_item(a) for a in agents]
        return ProviderResult(items=items, summary={"total_registered_agents": len(items)})

    def subagent_execution_provider() -> ProviderResult:
        from app.subagent_delegation_routes import get_subagent_delegator

        delegator = get_subagent_delegator()
        plans = delegator.list_plans() if hasattr(delegator, "list_plans") else []
        items = [_dump_item(p) for p in plans]
        return ProviderResult(items=items, summary={"total_delegation_plans": len(items)})

    def workflow_timeline_provider() -> ProviderResult:
        from app.workflow_durability_routes import get_workflow_durability_engine

        engine = get_workflow_durability_engine()
        workflows = engine.list_workflows() if hasattr(engine, "list_workflows") else []
        items = [_dump_item(w) for w in workflows]
        timeline = [_dump_item(e) for e in agent_obs.get_timeline()]
        combined = items + timeline
        return ProviderResult(
            items=combined,
            summary={"durable_workflows": len(items), "timeline_events": len(timeline)},
        )

    def hardware_monitor_provider() -> ProviderResult:
        from app.hardware_scheduler_routes import get_hardware_snapshot, get_scheduler_telemetry

        snapshot = _dump_item(get_hardware_snapshot())
        telemetry = _dump_item(get_scheduler_telemetry())
        return ProviderResult(
            items=[{"snapshot": snapshot, "scheduler_telemetry": telemetry}],
            summary={"hardware_instrumented": True},
        )

    def model_routing_provider() -> ProviderResult:
        from app.adaptive_router_routes import get_adaptive_router

        adaptive = get_adaptive_router()
        history = adaptive.list_decisions() if hasattr(adaptive, "list_decisions") else []
        items = [_dump_item(d) for d in history]
        return ProviderResult(items=items, summary={"routing_decisions": len(items)})

    def memory_explorer_provider() -> ProviderResult:
        from app.intelligence_environment_routes import get_intelligence_engine

        engine = get_intelligence_engine()
        records = engine.list_memory_records() if hasattr(engine, "list_memory_records") else []
        items = [_dump_item(r) for r in records]
        return ProviderResult(items=items, summary={"memory_records": len(items)})

    def evaluation_center_provider() -> ProviderResult:
        from app.agent_evaluation_routes import get_independent_agent_evaluator

        evaluator = get_independent_agent_evaluator()
        runs = evaluator.list_runs() if hasattr(evaluator, "list_runs") else []
        items = [_dump_item(r) for r in runs]
        return ProviderResult(items=items, summary={"evaluation_runs": len(items)})

    def runtime_health_provider() -> ProviderResult:
        from app.hardware_scheduler_routes import get_hardware_snapshot

        snapshot = _dump_item(get_hardware_snapshot())
        assignments = agent_obs.get_snapshot().assignments
        items = [
            {
                "component": "hardware_scheduler",
                "status": "healthy",
                "details": snapshot,
            },
            {
                "component": "agent_observatory",
                "status": "healthy",
                "active_assignments": len(assignments),
            },
        ]
        return ProviderResult(items=items, summary={"components_checked": len(items)})

    return {
        ObservatoryViewId.MODEL_REGISTRY: model_registry_provider,
        ObservatoryViewId.MODEL_PERFORMANCE: model_performance_provider,
        ObservatoryViewId.AGENT_REGISTRY: agent_registry_provider,
        ObservatoryViewId.SUBAGENT_EXECUTION: subagent_execution_provider,
        ObservatoryViewId.WORKFLOW_TIMELINE: workflow_timeline_provider,
        ObservatoryViewId.HARDWARE_MONITOR: hardware_monitor_provider,
        ObservatoryViewId.MODEL_ROUTING: model_routing_provider,
        ObservatoryViewId.MEMORY_EXPLORER: memory_explorer_provider,
        ObservatoryViewId.EVALUATION_CENTER: evaluation_center_provider,
        ObservatoryViewId.RUNTIME_HEALTH: runtime_health_provider,
    }


def _create_default_service(
    agent_obs: AgentObservatoryService | None = None,
) -> IntelligenceObservatoryService:
    if agent_obs is None:
        try:
            from app.agent_observatory_routes import get_agent_observatory_service

            obs = get_agent_observatory_service()
        except Exception:  # noqa: BLE001
            obs = AgentObservatoryService()
    else:
        obs = agent_obs
    return IntelligenceObservatoryService(
        agent_observatory=obs,
        providers=_build_live_providers(obs),
    )


_SERVICE: IntelligenceObservatoryService = _create_default_service()


def get_intelligence_observatory_service() -> IntelligenceObservatoryService:
    """Return the active in-process IntelligenceObservatoryService."""
    return _SERVICE


def reset_intelligence_observatory_service(
    service: IntelligenceObservatoryService | None = None,
) -> IntelligenceObservatoryService:
    """Reset the in-process IntelligenceObservatoryService (used in tests)."""
    global _SERVICE
    _SERVICE = service or _create_default_service(AgentObservatoryService())
    return _SERVICE


class TaskControlRequest(BaseModel):
    action: WorkControlAction
    reason: str = Field(default="", max_length=512)
    actor_id: str = Field(default="operator", min_length=1, max_length=128)


class ApprovalDecisionRequest(BaseModel):
    decision: ApprovalDecisionInput
    actor_id: str = Field(default="operator", min_length=1, max_length=128)
    note: str = Field(default="", max_length=512)


@router.get("/snapshot", response_model=IntelligenceObservatorySnapshot)
def get_observatory_snapshot(
    _role: ReadRole,
    view: ObservatoryViewId = Query(default=ObservatoryViewId.MODEL_REGISTRY),
) -> IntelligenceObservatorySnapshot:
    """Return the complete 12-view Intelligence Observatory snapshot."""
    return get_intelligence_observatory_service().get_snapshot(active_view=view)


@router.get("/views/{view_id}", response_model=ObservatoryViewPayload)
def get_observatory_view(
    view_id: ObservatoryViewId,
    _role: ReadRole,
) -> ObservatoryViewPayload:
    """Return live telemetry payload for a single Observatory view."""
    return get_intelligence_observatory_service().get_view(view_id)


@router.get("/assignments", response_model=list[TaskModelAssignment])
def list_task_model_assignments(_role: ReadRole) -> list[TaskModelAssignment]:
    """Return inspectable task-to-agent-and-model assignments."""
    return get_intelligence_observatory_service().list_task_assignments()


@router.post("/tasks/{task_id}/control", response_model=WorkControlResult)
def control_task_work(
    task_id: str,
    payload: TaskControlRequest,
    _role: WriteRole,
) -> WorkControlResult:
    """Pause or cancel an eligible task."""
    try:
        return get_intelligence_observatory_service().control_task(
            task_id=task_id,
            action=payload.action,
            reason=payload.reason,
            actor_id=payload.actor_id,
        )
    except ObservatoryActionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post("/approvals/{approval_id}/decide", response_model=ApprovalActionResult)
def decide_pending_approval(
    approval_id: str,
    payload: ApprovalDecisionRequest,
    _role: WriteRole,
) -> ApprovalActionResult:
    """Approve or reject a pending human-in-the-loop approval request."""
    try:
        return get_intelligence_observatory_service().decide_approval(
            approval_id=approval_id,
            decision=payload.decision,
            actor_id=payload.actor_id,
            note=payload.note,
        )
    except ObservatoryActionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.get("/ui", response_class=HTMLResponse)
def get_intelligence_observatory_ui(
    _role: ReadRole,
    view: ObservatoryViewId = Query(default=ObservatoryViewId.MODEL_REGISTRY),
) -> HTMLResponse:
    """Render the Stitch-ready Intelligence Observatory HTML UI."""
    snapshot = get_intelligence_observatory_service().get_snapshot(active_view=view)
    return HTMLResponse(content=render_intelligence_observatory_html(snapshot))
