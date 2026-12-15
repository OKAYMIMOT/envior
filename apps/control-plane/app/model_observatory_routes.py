"""FastAPI Control Plane API routes for LM-14 — Model Observatory UI.

Aggregates real live runtime data from the LM-02..LM-12 subsystems:
- Model Registry (qwen_model_registry_routes)
- Specialist Profiles (agent_specialist_binding_routes + independent_evaluation_routes)
- Model Benchmarks (local_model_benchmark_routes + independent_evaluation_routes)
- Active Sessions (model_session_manager_routes)
- Hardware Monitor (hardware_scheduler_routes)
- Routing Inspector (evidence_routing_learning_routes)
- Agent Assignments (agent_specialist_binding_routes)
- Execution History (binding traces + evaluation runs + session metrics)
- Learning Experiments (evidence_routing_learning_routes)
- Runtime Health (qwen_local_runtime_routes)

Every panel reports an explicit status (`qualified`, `healthy`, `empty`,
`degraded`, `error`, `experimental`) and never fabricates live measurements.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.agent_specialist_binding_routes import get_agent_specialist_binding_engine
from app.evidence_routing_learning_routes import get_routing_learning_service
from app.hardware_scheduler_routes import (
    get_hardware_snapshot,
    get_headroom,
    get_scheduler_telemetry,
    get_thresholds,
    unload_idle_models,
)
from app.independent_evaluation_routes import get_independent_evaluator
from app.local_model_benchmark_routes import get_local_model_benchmark_harness
from app.model_session_manager_routes import get_model_session_manager
from app.qwen_local_runtime_routes import get_qwen_runtime_adapter
from app.qwen_model_registry_routes import get_qwen_model_registry
from fastapi import APIRouter

router = APIRouter(
    prefix="/api/v1/model-observatory",
    tags=["model-observatory"],
)


def _dump(obj: Any) -> Any:
    """Serialize Pydantic models or plain objects to JSON-safe dicts."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    return obj


def _collect_model_registry() -> dict[str, Any]:
    try:
        registry = get_qwen_model_registry()
        profiles = registry.discover()
        items = [
            {
                **_dump(p),
                "capability_summary": p.to_public_capability_summary()
                if hasattr(p, "to_public_capability_summary")
                else {},
            }
            for p in profiles
        ]
        available_count = sum(1 for item in items if item.get("runtime_available"))
        return {
            "status": "empty"
            if not items
            else ("qualified" if available_count > 0 else "degraded"),
            "total": len(items),
            "available_count": available_count,
            "items": items,
            "error": None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "status": "error",
            "total": 0,
            "available_count": 0,
            "items": [],
            "error": str(exc),
        }


def _collect_specialist_profiles() -> dict[str, Any]:
    try:
        evaluator = get_independent_evaluator()
        suites = [_dump(s) for s in evaluator.list_suites()]
        binding_engine = get_agent_specialist_binding_engine()
        bindings = [_dump(b) for b in binding_engine.list_bindings()]
        profiles_by_id: dict[str, dict[str, Any]] = {}
        for suite in suites:
            pid = str(suite.get("profile_id") or suite.get("suite_id") or "unknown")
            profiles_by_id[pid] = {
                "profile_id": pid,
                "suite_id": suite.get("suite_id"),
                "name": suite.get("name") or pid,
                "task_count": len(suite.get("tasks") or []),
                "thresholds": suite.get("thresholds") or {},
                "bound_agents": [],
                "status": "qualified",
            }
        for binding in bindings:
            pid = str(
                binding.get("default_profile_id")
                or binding.get("specialist_profile")
                or "general_coordinator"
            )
            entry = profiles_by_id.setdefault(
                pid,
                {
                    "profile_id": pid,
                    "suite_id": None,
                    "name": pid.replace("_", " ").title(),
                    "task_count": 0,
                    "thresholds": {},
                    "bound_agents": [],
                    "status": "experimental",
                },
            )
            agent_id = binding.get("agent_id")
            if agent_id and agent_id not in entry["bound_agents"]:
                entry["bound_agents"].append(agent_id)
        items = list(profiles_by_id.values())
        return {
            "status": "empty" if not items else "qualified",
            "total": len(items),
            "items": items,
            "error": None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {"status": "error", "total": 0, "items": [], "error": str(exc)}


def _collect_benchmarks() -> dict[str, Any]:
    try:
        harness = get_local_model_benchmark_harness()
        local_runs = (
            [_dump(r) for r in harness.list_runs()]
            if hasattr(harness, "list_runs")
            else []
        )
        evaluator = get_independent_evaluator()
        eval_runs = [_dump(r) for r in evaluator.list_runs()]
        eval_summary = _dump(evaluator.get_summary())
        total = len(local_runs) + len(eval_runs)
        return {
            "status": "empty" if total == 0 else "qualified",
            "total_runs": total,
            "local_benchmark_runs": local_runs,
            "independent_eval_runs": eval_runs,
            "evaluation_summary": eval_summary,
            "error": None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "status": "error",
            "total_runs": 0,
            "local_benchmark_runs": [],
            "independent_eval_runs": [],
            "evaluation_summary": {},
            "error": str(exc),
        }


def _collect_active_sessions() -> dict[str, Any]:
    try:
        manager = get_model_session_manager()
        sessions = [_dump(s) for s in manager.list_sessions(active_only=False)]
        metrics = _dump(manager.get_metrics())
        policy = _dump(manager.policy)
        active_count = sum(
            1 for s in sessions if str(s.get("state", "")).lower() in {"ready", "loaded", "busy", "active"}
        )
        return {
            "status": "empty" if not sessions else "healthy",
            "total_sessions": len(sessions),
            "active_sessions": active_count,
            "sessions": sessions,
            "metrics": metrics,
            "policy": policy,
            "error": None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "status": "error",
            "total_sessions": 0,
            "active_sessions": 0,
            "sessions": [],
            "metrics": {},
            "policy": {},
            "error": str(exc),
        }


def _collect_hardware_monitor() -> dict[str, Any]:
    try:
        snapshot = _dump(get_hardware_snapshot())
        telemetry = _dump(get_scheduler_telemetry())
        headroom = _dump(get_headroom())
        thresholds = _dump(get_thresholds())
        pressure = str(snapshot.get("memory_pressure") or "normal").lower()
        panel_status = "degraded" if pressure in {"high", "critical"} else "healthy"
        return {
            "status": panel_status,
            "snapshot": snapshot,
            "telemetry": telemetry,
            "headroom": headroom,
            "thresholds": thresholds,
            "error": None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "status": "error",
            "snapshot": {},
            "telemetry": {},
            "headroom": {},
            "thresholds": {},
            "error": str(exc),
        }


def _collect_routing_inspector() -> dict[str, Any]:
    try:
        svc = get_routing_learning_service()
        active_policy = _dump(svc.get_active_policy())
        policy_history = [_dump(p) for p in svc.get_policy_history()]
        recommendations = [_dump(r) for r in svc.get_recommendations()]
        return {
            "status": "healthy" if active_policy else "empty",
            "active_policy": active_policy,
            "policy_history": policy_history,
            "recommendations": recommendations,
            "error": None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "status": "error",
            "active_policy": None,
            "policy_history": [],
            "recommendations": [],
            "error": str(exc),
        }


def _collect_agent_assignments() -> dict[str, Any]:
    try:
        engine = get_agent_specialist_binding_engine()
        bindings = [_dump(b) for b in engine.list_bindings()]
        summary = _dump(engine.get_summary())
        return {
            "status": "empty" if not bindings else "qualified",
            "total": len(bindings),
            "summary": summary,
            "bindings": bindings,
            "error": None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "status": "error",
            "total": 0,
            "summary": {},
            "bindings": [],
            "error": str(exc),
        }


def _collect_execution_history() -> dict[str, Any]:
    try:
        engine = get_agent_specialist_binding_engine()
        traces = [_dump(t) for t in engine.list_traces()]
        evaluator = get_independent_evaluator()
        eval_runs = [_dump(r) for r in evaluator.list_runs()]
        items: list[dict[str, Any]] = []
        for trace in traces[-25:]:
            items.append(
                {
                    "kind": "binding_resolution",
                    "id": trace.get("trace_id") or trace.get("agent_id"),
                    "agent_id": trace.get("agent_id"),
                    "profile_id": trace.get("resolved_profile_id")
                    or trace.get("profile_id"),
                    "model_id": trace.get("selected_model_id") or trace.get("model_id"),
                    "reason": trace.get("reason") or trace.get("routing_reason") or "",
                    "fallback_used": bool(trace.get("fallback_used", False)),
                    "status": trace.get("status") or "completed",
                    "timestamp": trace.get("timestamp") or trace.get("created_at"),
                }
            )
        for run in eval_runs[-25:]:
            items.append(
                {
                    "kind": "independent_eval",
                    "id": run.get("run_id"),
                    "agent_id": None,
                    "profile_id": run.get("profile_id"),
                    "model_id": run.get("model_id"),
                    "reason": f"suite={run.get('suite_id')} pass_rate={run.get('pass_rate')}",
                    "fallback_used": False,
                    "status": "passed" if run.get("passed") else "failed",
                    "timestamp": run.get("completed_at") or run.get("started_at"),
                }
            )
        return {
            "status": "empty" if not items else "healthy",
            "total": len(items),
            "items": items,
            "error": None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {"status": "error", "total": 0, "items": [], "error": str(exc)}


def _collect_learning_experiments() -> dict[str, Any]:
    try:
        svc = get_routing_learning_service()
        experiments = [_dump(e) for e in svc.list_experiments()]
        performance = [_dump(p) for p in svc.get_performance_summary()]
        return {
            "status": "empty" if not experiments and not performance else "experimental",
            "total_experiments": len(experiments),
            "experiments": experiments,
            "performance": performance,
            "error": None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "status": "error",
            "total_experiments": 0,
            "experiments": [],
            "performance": [],
            "error": str(exc),
        }


def _collect_runtime_health() -> dict[str, Any]:
    try:
        adapter = get_qwen_runtime_adapter()
        config = _dump(adapter.config) if hasattr(adapter, "config") else {}
        health = _dump(adapter.health_check()) if hasattr(adapter, "health_check") else {}
        is_healthy = bool(health.get("healthy", False))
        return {
            "status": "healthy" if is_healthy else "degraded",
            "healthy": is_healthy,
            "health": health,
            "config": config,
            "error": health.get("error") if isinstance(health, dict) else None,
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "status": "degraded",
            "healthy": False,
            "health": {},
            "config": {},
            "error": str(exc),
        }


@router.get("/snapshot")
def get_model_observatory_snapshot() -> dict[str, Any]:
    """Return a unified, real-time Model Observatory snapshot across all 10 panels."""
    panels = {
        "model_registry": _collect_model_registry(),
        "specialist_profiles": _collect_specialist_profiles(),
        "benchmarks": _collect_benchmarks(),
        "active_sessions": _collect_active_sessions(),
        "hardware_monitor": _collect_hardware_monitor(),
        "routing_inspector": _collect_routing_inspector(),
        "agent_assignments": _collect_agent_assignments(),
        "execution_history": _collect_execution_history(),
        "learning_experiments": _collect_learning_experiments(),
        "runtime_health": _collect_runtime_health(),
    }
    statuses = [p.get("status", "empty") for p in panels.values()]
    if any(s == "error" for s in statuses) or any(s == "degraded" for s in statuses):
        overall_status = "degraded"
    elif all(s == "empty" for s in statuses):
        overall_status = "empty"
    else:
        overall_status = "healthy"

    return {
        "fetched_at": datetime.now(UTC).isoformat(),
        "overall_status": overall_status,
        "panel_count": len(panels),
        "panels": panels,
    }


@router.post("/sessions/unload-idle")
def trigger_unload_idle_models() -> dict[str, Any]:
    """Unload idle local models via the live hardware scheduler."""
    result = _dump(unload_idle_models())
    return {
        "status": "ok",
        "result": result,
        "executed_at": datetime.now(UTC).isoformat(),
    }
