"""FastAPI Control Plane API routes for P7-02 Adaptive Model Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.adaptive_router import (
    L3_VERIFIED_CAPABILITIES,
    ABBenchmarkRequest,
    AdaptiveRoutingRequest,
    RiskLevel,
)
from workers.intelligence.adaptive_router import (
    AdaptiveModelRouter,
    run_ab_routing_benchmark,
)

router = APIRouter(
    prefix="/api/v1/routing/adaptive",
    tags=["adaptive-model-router"],
)

_ROUTER = AdaptiveModelRouter()


def get_adaptive_router() -> AdaptiveModelRouter:
    """Return the active in-process AdaptiveModelRouter."""
    return _ROUTER


def reset_adaptive_router(instance: AdaptiveModelRouter | None = None) -> None:
    """Reset the in-process AdaptiveModelRouter (used in tests)."""
    global _ROUTER
    _ROUTER = instance or AdaptiveModelRouter()


@router.get("/profiles")
def list_model_profiles() -> list[dict[str, Any]]:
    """List registered ENVIOR-compliant model capability profiles."""
    return [p.model_dump(mode="json") for p in get_adaptive_router().profiles]


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P7-02."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/route", status_code=status.HTTP_200_OK)
def route_task(payload: AdaptiveRoutingRequest) -> dict[str, Any]:
    """Select the cheapest eligible model meeting the risk-adjusted quality threshold."""
    try:
        decision = get_adaptive_router().select_route(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": "no_eligible_model", "message": str(exc)},
        ) from exc
    return decision.model_dump(mode="json")


@router.get("/decisions")
def list_routing_decisions(
    limit: int = Query(default=50, ge=1, le=200),
    risk_level: RiskLevel | None = Query(default=None),
) -> list[dict[str, Any]]:
    """Return logged, explainable routing decisions."""
    decisions = get_adaptive_router().get_decision_logs(limit=limit, risk_level=risk_level)
    return [d.model_dump(mode="json") for d in decisions]


@router.post("/benchmark/ab", status_code=status.HTTP_200_OK)
def run_ab_benchmark(payload: ABBenchmarkRequest | None = None) -> dict[str, Any]:
    """Run the A/B benchmark comparing static baseline routing vs adaptive routing."""
    req = payload or ABBenchmarkRequest()
    try:
        result = run_ab_routing_benchmark(
            router=get_adaptive_router(),
            cases=req.cases,
            baseline_model=req.baseline_model,
            max_allowed_quality_regression=req.max_allowed_quality_regression,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": "benchmark_invalid", "message": str(exc)},
        ) from exc
    return result.model_dump(mode="json")
