"""LM-12 — Evidence-Based Routing and Learning FastAPI routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from packages.common_models.evidence_routing_learning import (
    BenchmarkSnapshot,
    ModelProfilePerformance,
    RoutingChangeType,
    RoutingLearningExperiment,
    RoutingPolicyVersion,
    RoutingRecommendation,
    TaskEvaluationRecord,
)
from workers.intelligence.evidence_routing_learning import EvidenceRoutingLearningService

router = APIRouter(
    prefix="/api/v1/routing-learning",
    tags=["evidence-routing-learning"],
)

_service: EvidenceRoutingLearningService | None = None


def get_routing_learning_service() -> EvidenceRoutingLearningService:
    global _service
    if _service is None:
        _service = EvidenceRoutingLearningService()
    return _service


def set_routing_learning_service(service: EvidenceRoutingLearningService | None) -> None:
    global _service
    _service = service


class ProposeExperimentRequest(BaseModel):
    change_type: RoutingChangeType
    profile_id: str
    task_category: str
    description: str
    candidate_patch: dict[str, Any] = Field(default_factory=dict)
    canary_traffic_fraction: float = Field(default=0.10, gt=0.0, le=0.50)


class CanaryEvaluationRequest(BaseModel):
    baseline: BenchmarkSnapshot
    canary: BenchmarkSnapshot


class RollbackRequest(BaseModel):
    reason: str = "Operator or regression rollback"


class PolicyActionResponse(BaseModel):
    experiment: RoutingLearningExperiment
    active_policy: RoutingPolicyVersion


@router.post("/evaluations", response_model=TaskEvaluationRecord)
def record_task_evaluation(record: TaskEvaluationRecord) -> TaskEvaluationRecord:
    return get_routing_learning_service().record_evaluation(record)


@router.get("/performance", response_model=list[ModelProfilePerformance])
def get_performance_summary(
    profile_id: str | None = Query(default=None),
    task_category: str | None = Query(default=None),
) -> list[ModelProfilePerformance]:
    return get_routing_learning_service().summarize_performance(
        profile_id=profile_id,
        task_category=task_category,
    )


@router.get("/recommendations", response_model=list[RoutingRecommendation])
def get_routing_recommendations() -> list[RoutingRecommendation]:
    return get_routing_learning_service().generate_recommendations()


@router.get("/policy/active", response_model=RoutingPolicyVersion)
def get_active_routing_policy() -> RoutingPolicyVersion:
    return get_routing_learning_service().active_policy


@router.get("/policy/history", response_model=list[RoutingPolicyVersion])
def get_routing_policy_history() -> list[RoutingPolicyVersion]:
    return get_routing_learning_service().list_policy_versions()


@router.post("/experiments", response_model=RoutingLearningExperiment)
def propose_routing_experiment(
    request: ProposeExperimentRequest,
) -> RoutingLearningExperiment:
    try:
        return get_routing_learning_service().propose_experiment(
            change_type=request.change_type,
            profile_id=request.profile_id,
            task_category=request.task_category,
            description=request.description,
            candidate_patch=request.candidate_patch,
            canary_traffic_fraction=request.canary_traffic_fraction,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/experiments", response_model=list[RoutingLearningExperiment])
def list_routing_experiments() -> list[RoutingLearningExperiment]:
    return get_routing_learning_service().list_experiments()


@router.post(
    "/experiments/{experiment_id}/canary",
    response_model=RoutingLearningExperiment,
)
def evaluate_routing_canary(
    experiment_id: str,
    request: CanaryEvaluationRequest,
) -> RoutingLearningExperiment:
    try:
        return get_routing_learning_service().evaluate_canary(
            experiment_id=experiment_id,
            baseline=request.baseline,
            canary=request.canary,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/experiments/{experiment_id}/promote",
    response_model=PolicyActionResponse,
)
def promote_routing_experiment(experiment_id: str) -> PolicyActionResponse:
    try:
        exp, policy = get_routing_learning_service().promote_experiment(experiment_id)
        return PolicyActionResponse(experiment=exp, active_policy=policy)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/experiments/{experiment_id}/rollback",
    response_model=PolicyActionResponse,
)
def rollback_routing_experiment(
    experiment_id: str,
    request: RollbackRequest | None = None,
) -> PolicyActionResponse:
    reason = request.reason if request else "Operator or regression rollback"
    try:
        exp, policy = get_routing_learning_service().rollback_experiment(
            experiment_id=experiment_id,
            reason=reason,
        )
        return PolicyActionResponse(experiment=exp, active_policy=policy)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
