"""FastAPI API routes for Phase 0 — Baseline, discovery, and CI (PR 1.26)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.phase0_discovery import (
    CapabilityState,
    DiscoveryAnswerRequest,
    DiscoveryApprovalRequest,
    DiscoveryQuestion,
    DiscoveryStatus,
    FictionalSeedBundle,
    Phase0BaselineSummary,
    TestLayerSpec,
    WorkflowMapping,
    phase0_discovery_service,
)

router = APIRouter(prefix="/api/v1/phase0", tags=["phase0-discovery"])


@router.get("/summary", response_model=Phase0BaselineSummary)
def get_phase0_summary() -> Phase0BaselineSummary:
    return phase0_discovery_service.baseline_summary()


@router.get("/workflows", response_model=list[WorkflowMapping])
def list_phase0_workflows(
    wf_status: CapabilityState | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
) -> list[WorkflowMapping]:
    return phase0_discovery_service.list_workflows(status=wf_status, q=q)


@router.get("/workflows/{workflow_id}", response_model=WorkflowMapping)
def get_phase0_workflow(workflow_id: str) -> WorkflowMapping:
    wf = phase0_discovery_service.get_workflow(workflow_id)
    if wf is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow '{workflow_id}' not found.",
        )
    return wf


@router.get("/questions", response_model=list[DiscoveryQuestion])
def list_discovery_questions(
    q_status: DiscoveryStatus | None = Query(default=None, alias="status"),
    domain: str | None = Query(default=None),
) -> list[DiscoveryQuestion]:
    return phase0_discovery_service.list_questions(status=q_status, domain=domain)


@router.post("/questions/{question_id}/answer", response_model=DiscoveryQuestion)
def answer_discovery_question(
    question_id: str, payload: DiscoveryAnswerRequest
) -> DiscoveryQuestion:
    try:
        return phase0_discovery_service.record_answer(question_id, payload)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post("/questions/{question_id}/approve", response_model=DiscoveryQuestion)
def approve_discovery_question(
    question_id: str, payload: DiscoveryApprovalRequest
) -> DiscoveryQuestion:
    try:
        return phase0_discovery_service.approve_question(question_id, payload)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get("/test-layers", response_model=list[TestLayerSpec])
def list_test_layers() -> list[TestLayerSpec]:
    return phase0_discovery_service.list_test_layers()


@router.get("/fixtures/fictional-seed", response_model=FictionalSeedBundle)
def get_fictional_seed(
    seed: int = Query(default=42, ge=0, le=10000),
) -> FictionalSeedBundle:
    return phase0_discovery_service.generate_fictional_seed(seed=seed)
